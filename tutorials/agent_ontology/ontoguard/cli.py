"""
OntoGuard CLI — run the 6-stage agent loop end-to-end with detailed logging.

The 6 stages execute (and may loop) in this order:

    Perceive  -> Decide  -> Door  -> Ledger  -> Act (commit) | Repair (escalate)
                                                              |
                                                              v
                                                            Explain

The loop runs Decide -> Door -> Ledger -> Repair / Escalate until either
both gates pass (Act) or the action is proven impossible (Explain).

We reimplement the driver here so each stage gets its own snapshot of
state.raw, state.rung, state.errors, state.verdict — the trace-based
replay in earlier versions mixed state across iterations.

Usage:
    python cli.py                          # run all 4 fixtures
    python cli.py F1 OK                    # run specific scenarios
    python cli.py --only F1                # just one
    python cli.py --no-pretty              # plain output (no ANSI)
    python cli.py --show-entailed          # also print every derived triple
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

# --- pretty-printing -------------------------------------------------------

_USE_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _c(code: str, text: str) -> str:
    if not _USE_COLOR:
        return text
    return f"\033[{code}m{text}\033[0m"


def green(t: str) -> str:
    return _c("32", t)


def red(t: str) -> str:
    return _c("31", t)


def yellow(t: str) -> str:
    return _c("33", t)


def cyan(t: str) -> str:
    return _c("36", t)


def bold(t: str) -> str:
    return _c("1", t)


def dim(t: str) -> str:
    return _c("2", t)


def banner(title: str) -> None:
    bar = "=" * 72
    print()
    print(bold(cyan(bar)))
    print(bold(cyan(f"  {title}")))
    print(bold(cyan(bar)))


def stage_header(stage: str, idx: int) -> None:
    print()
    print(bold(cyan(f"  Stage {idx}. {stage}")))


def status(ok: bool | None, label: str) -> str:
    if ok is True:
        return green(f"PASS  {label}")
    if ok is False:
        return red(f"FAIL  {label}")
    return yellow(f"INFO  {label}")


def json_block(obj, indent: int = 4) -> str:
    return "\n".join(
        " " * indent + line for line in json.dumps(obj, indent=2, default=str).splitlines()
    )


# --- per-stage renderers ---------------------------------------------------


def render_perceive(ontology_dir: Path, ms: int, n_triples: int) -> None:
    commerce = (ontology_dir / "commerce.ttl").read_text()
    world = (ontology_dir / "world.ttl").read_text()
    shapes = (ontology_dir / "shapes.ttl").read_text()
    print(dim(f"    ontology dir       : {ontology_dir}"))
    print(dim(f"    commerce.ttl       : {len(commerce):>5} bytes  (TBox — axioms)"))
    print(dim(f"    shapes.ttl         : {len(shapes):>5} bytes  (SHACL constraints)"))
    print(dim(f"    world.ttl          : {len(world):>5} bytes  (ABox — facts)"))
    print(dim(f"    parsed world       : {n_triples} triples"))
    print(f"    {status(True, 'world snapshot loaded')}  {dim(f'{ms} ms')}")


def render_decide(rung: int, model_id: str, raw: dict, ms: int, src: str) -> None:
    print(dim(f"    rung               : L{rung}"))
    print(dim(f"    model              : {model_id}"))
    print(dim(f"    source             : {src}"))
    print(f"    {status(None, 'proposal emitted')}  {dim(f'{ms} ms')}")
    print(dim("    raw bytes handed to the Door:"))
    print(json_block(raw))


def render_door(errors: list[str], proposal, ms: int) -> None:
    if errors:
        print(f"    {status(False, 'REJECT — schema mismatch')}  {dim(f'{ms} ms')}")
        for err in errors:
            print(f"      {red('-')} {err}")
        print(dim("    -> Ledger NOT consulted (Door vetoed before any side effect)"))
    else:
        print(
            f"    {status(True, f'pass — action.kind={proposal.action.kind}')}  {dim(f'{ms} ms')}"
        )
        print(dim("    payload            :"))
        print(json_block(proposal.action.model_dump(), indent=6))
        print(dim("    -> passed to Ledger for semantic check"))


def render_ledger(verdict, ms: int, *, show_entailed: bool) -> None:
    if verdict.conforms:
        print(f"    {status(True, 'pass — action conforms to ontology')}  {dim(f'{ms} ms')}")
        print(dim(f"    entailments        : {len(verdict.entailed)} new triples derived"))
        if show_entailed:
            for s, p, o in verdict.entailed:
                print(f"      {green('+')} {s}  {p}  {o}")
        else:
            for s, p, o in verdict.entailed[:6]:
                print(f"      {green('+')} {s}  {p}  {o}")
            if len(verdict.entailed) > 6:
                print(
                    dim(
                        f"      ... and {len(verdict.entailed) - 6} more "
                        f"(use --show-entailed for all)"
                    )
                )
    else:
        print(f"    {status(False, 'REJECT — ontology vetoed this action')}  {dim(f'{ms} ms')}")
        print(dim(f"    violations         : {len(verdict.violations)}"))
        for vi in verdict.violations:
            print(f"      {red('-')} {vi}")
        if verdict.inconsistent:
            print(dim("    inconsistent       : True (ontological contradiction)"))
        print(dim(f"    signature          : {verdict.signature()}"))


def render_act(proposal) -> None:
    print(f"    {status(True, 'COMMITTED — side effect fired')}")
    print(dim(f"    action kind        : {proposal.action.kind}"))
    print(dim("    -> the only place state.committed = True (verified by test T6)"))


def render_repair(info: str, new_rung: int | None, ok: bool | None, ms: int) -> None:
    print(f"    {status(ok, info)}  {dim(f'{ms} ms')}")
    if new_rung is not None and ok is None:
        print(dim(f"    rung now           : L{new_rung}"))


def render_explain(committed: bool, terminal_reason: str | None) -> None:
    if committed:
        print(f"    {status(True, 'Action executed.')}")
    else:
        print(f"    {status(False, terminal_reason or 'aborted')}")


# --- the CLI driver loop ---------------------------------------------------


def run_cli(scenario, *, repo: Path, show_entailed: bool) -> dict:
    """
    Drive the 6 stages sequentially with per-stage snapshots.

    Returns a summary dict usable for printing.
    """
    from app import llm
    from app.graph import (
        ONTOLOGY_DIR,
        Impossible,
        SchemaFailure,
        next_rung,
    )
    from app.ledger import LedgerVerdict, load_world, pass_ledger
    from app.schemas import pass_door

    # --- Stage 1. Perceive ---------------------------------------------
    iteration = 1
    stage_header("Perceive", 1)
    print(bold(yellow(f"  ── iteration {iteration} ──")))
    t0 = time.time()
    world = load_world()
    ms = int((time.time() - t0) * 1000)
    render_perceive(ONTOLOGY_DIR, ms, len(world))

    calls = 0
    cost = 0.0
    tokens_in = tokens_out = 0
    committed = False
    terminal_reason = None
    prev_signature = None
    rung = 0
    state: dict = {}

    while True:
        # --- Stage 2. Decide -------------------------------------------
        stage_header("Decide", 2)
        t0 = time.time()
        model_id, _ = llm.LADDER[rung]
        from app.scenarios import BY_KEY

        sc = BY_KEY[scenario.key]
        raw = sc.canned[min(rung, len(sc.canned) - 1)]
        calls += 1
        ms = int((time.time() - t0) * 1000)
        render_decide(rung, model_id, raw, ms, src="pinned fixture")

        # --- Stage 3. Door --------------------------------------------
        stage_header("Door", 3)
        t0 = time.time()
        proposal, errors = pass_door(raw)
        state["proposal"] = proposal
        state["errors"] = errors
        ms = int((time.time() - t0) * 1000)
        render_door(errors, proposal, ms)

        verdict: LedgerVerdict | None = None
        if not errors and proposal is not None:
            # --- Stage 4. Ledger --------------------------------------
            stage_header("Ledger", 4)
            t0 = time.time()
            verdict = pass_ledger(proposal, world)
            ms = int((time.time() - t0) * 1000)
            render_ledger(verdict, ms, show_entailed=show_entailed)

            if verdict.conforms:
                # --- Stage 5a. Act ------------------------------------
                stage_header("Act", 5)
                render_act(proposal)
                committed = True
                # --- Stage 6. Explain --------------------------------
                stage_header("Explain", 6)
                render_explain(committed, None)
                break

        # --- Stage 5b. Repair / escalate ------------------------------
        stage_header("Repair", 5)
        # build the same state-shape that next_rung() expects
        from app.graph import GuardState

        gs = GuardState(request=scenario.request, live=False, scenario_key=scenario.key)
        gs.proposal = proposal
        gs.door_errors = errors
        gs.verdict = verdict
        gs.prev_signature = prev_signature
        gs.rung = rung
        t0 = time.time()
        try:
            new_rung = next_rung(gs)
        except Impossible as e:
            ms = int((time.time() - t0) * 1000)
            terminal_reason = (
                f"Impossible: {e}. The same violation recurred — this action "
                f"cannot satisfy the ontology. Escalating further would only "
                f"buy a more expensive rejection."
            )
            render_repair("IMPOSSIBLE — aborting", None, ok=False, ms=ms)
            # --- Stage 6. Explain -------------------------------------
            stage_header("Explain", 6)
            render_explain(committed, terminal_reason)
            break
        except SchemaFailure as e:
            ms = int((time.time() - t0) * 1000)
            terminal_reason = f"Schema failure at top rung: {e}"
            render_repair("SCHEMA FAILURE — aborting", None, ok=False, ms=ms)
            stage_header("Explain", 6)
            render_explain(committed, terminal_reason)
            break

        ms = int((time.time() - t0) * 1000)
        render_repair(f"escalate L{rung} -> L{new_rung}", new_rung, ok=None, ms=ms)

        # persist signature for the next iteration
        if verdict and not verdict.conforms:
            prev_signature = verdict.signature()
        rung = new_rung
        iteration += 1
        print()
        print(bold(yellow(f"  ── iteration {iteration} ──")))

    return {
        "calls": calls,
        "committed": committed,
        "rung": rung,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd": cost,
        "terminal_reason": terminal_reason,
        "iterations": iteration,
    }


# --- main ------------------------------------------------------------------


def run_scenario(scenario, *, show_entailed: bool, repo: Path) -> None:
    banner(f"Scenario {scenario.key} — {scenario.title}")
    print(dim(f"   failure_class : {scenario.failure_class}"))
    print(dim(f"   request       : {scenario.request}"))
    print(dim(f"   expected      : {scenario.expected}"))

    summary = run_cli(scenario, repo=repo, show_entailed=show_entailed)

    print()
    print(bold(cyan("  Summary")))
    print(f"    iterations         : {summary['iterations']}")
    print(f"    calls              : {summary['calls']}")
    print(f"    committed          : {green('YES') if summary['committed'] else red('NO')}")
    print(f"    rung reached       : L{summary['rung']}")
    print(f"    tokens (in/out)    : {summary['tokens_in']}/{summary['tokens_out']}")
    print(f"    cost (USD)         : ${summary['cost_usd']:.6f}")
    if summary["terminal_reason"]:
        print(f"    terminal reason    : {summary['terminal_reason']}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="OntoGuard CLI — 6-stage agent loop")
    p.add_argument("scenarios", nargs="*", help="Scenario keys to run (default: all)")
    p.add_argument("--only", help="Run a single scenario by key")
    p.add_argument("--no-pretty", action="store_true", help="Plain output (no ANSI)")
    p.add_argument(
        "--show-entailed", action="store_true", help="Print every derived triple from the Ledger"
    )
    args = p.parse_args(argv)

    if args.no_pretty:
        global _USE_COLOR
        _USE_COLOR = False

    repo = Path(__file__).resolve().parent
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))

    from app.scenarios import BY_KEY, SCENARIOS

    if args.only:
        keys = [args.only]
    elif args.scenarios:
        bad = [k for k in args.scenarios if k not in BY_KEY]
        if bad:
            print(f"unknown scenario(s): {bad}. valid: {list(BY_KEY)}", file=sys.stderr)
            return 2
        keys = args.scenarios
    else:
        keys = [s.key for s in SCENARIOS]

    for k in keys:
        run_scenario(BY_KEY[k], show_entailed=args.show_entailed, repo=repo)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
