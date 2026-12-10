#!/usr/bin/env bash
#
# Run every evaluator set (see docs/RESILIENCE.md).
#
#   ./scripts/eval.sh            # offline: parsers, handoff, contract, resilience 0-7
#   ./scripts/eval.sh --live     # also hit ANA once (needs creds in env)
#
# No network is used unless --live is passed.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_PY="$ROOT/mcp/.venv/bin/python"
PY="$VENV_PY"
[ -x "$PY" ] || PY="${PYTHON:-python3}"

live=0
for arg in "$@"; do
  [ "$arg" = "--live" ] && live=1
done

echo "==> set 0: parser fixtures (offline)"
"$PY" "$ROOT/tests/test_parsers.py"

echo
echo "==> set 0b: handoff contract (offline, pure functions)"
"$PY" "$ROOT/tests/test_handoff.py"

echo
echo "==> set 0c: docs/code contract (offline, no imports)"
"$PY" "$ROOT/tests/test_contract.py"

echo
echo "==> sets 1-7: resilience evaluators (offline, mock ANA)"
if [ "$live" = "1" ]; then
  ANA_LIVE=1 "$PY" "$ROOT/tests/test_resilience.py"
else
  "$PY" "$ROOT/tests/test_resilience.py"
fi

echo
echo "==> load harness plan (no traffic)"
"$PY" "$ROOT/scripts/loadtest.py" --dry-run

echo
echo "all evaluator sets passed"
