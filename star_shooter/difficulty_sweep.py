#!/usr/bin/env python3
"""Difficulty calibration harness.

Drives the real NumpyBackend through the same tick sequence as Game._tick,
with a scripted bot in the pilot's seat, and reports how far it gets. Use it
to check that a tuning change is (a) survivable and (b) still geometry-neutral.

    python3 tools/difficulty_sweep.py
    python3 tools/difficulty_sweep.py --seeds 20 --secs 400

The bot is deliberately mediocre: it chases whichever invader is lowest, fires
only when roughly aligned, and never leads a target. Treat its final wave as a
floor for a competent human, not a ceiling.
"""
import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import star_shooter as ss  # noqa: E402

GEOMETRIES = [(60, 20), (80, 24), (100, 30), (120, 36),
              (160, 44), (200, 50), (240, 64)]


def play(seed: int, w: int, h: int, max_secs: float):
    """One bot-piloted game. Mirrors Game._tick exactly."""
    b = ss.NumpyBackend(w, h, ss.MAX_BULLETS, ss.MAX_ENEMIES, 200, seed=seed)
    ph = h - 3
    px, py = w / 2.0, float(ph - 1)
    pspeed, bspeed = ss.player_speed(w), ss.bullet_speed(ph)
    lives, wave, shots = ss.START_LIVES, 1, 0
    fire_timer = spawn_acc = t = 0.0

    while t < max_secs and lives > 0:
        act = np.flatnonzero(b.eact)
        move, aimed = 0, False
        if act.size:
            target = act[np.argmax(b.ey[act])]      # lowest = most urgent
            dx = float(b.ex[target] - px)
            move = int(dx > 0.35) - int(dx < -0.35)
            aimed = abs(dx) < 0.7

        if move:
            px = min(max(1.0, px + move * pspeed * ss.DT), w - 2.0)
        fire_timer -= ss.DT
        if aimed and fire_timer <= 0.0:
            b.fire(px, py - 1, shots % ss.MAX_BULLETS)
            shots += 1
            fire_timer = ss.FIRE_COOLDOWN

        b.step(ss.DT, bspeed, ss.enemy_speed(ph, wave), float(ph))
        b.player_hit(px, py)

        spawn_acc += ss.spawn_rate(wave) * ss.DT
        n = int(spawn_acc)
        if n:
            spawn_acc -= n
            b.spawn(n, 0)

        s = b.read_stats()
        wave = int(s[ss.S_KILLS]) // ss.KILLS_PER_WAVE + 1
        lives = max(0, ss.START_LIVES - int(s[ss.S_LEAK]) - int(s[ss.S_HIT]))
        t += ss.DT

    s = b.read_stats()
    return dict(wave=wave, secs=t, kills=int(s[ss.S_KILLS]), shots=shots,
                leak=int(s[ss.S_LEAK]), hit=int(s[ss.S_HIT]))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--secs", type=float, default=300.0)
    ap.add_argument("--tolerance", type=float, default=0.20,
                    help="max allowed spread in mean wave across geometries")
    args = ap.parse_args()

    print(f"bot seeds {args.seeds} | cap {args.secs:.0f}s | "
          f"traverse {ss.TRAVERSE_SECS}s  fall {ss.FALL_SECS_BASE}s  "
          f"rate {ss.SPAWN_RATE_BASE}/s\n")
    print(f"{'geometry':<11}{'wave':>6}{'range':>9}{'secs':>8}"
          f"{'acc%':>7}{'leak':>6}{'hit':>5}")
    print("-" * 52)

    means = []
    for w, h in GEOMETRIES:
        rs = [play(s, w, h, args.secs) for s in range(args.seeds)]
        wv = [r["wave"] for r in rs]
        mean = float(np.mean(wv))
        means.append(mean)
        acc = 100 * np.mean([r["kills"] / max(1, r["shots"]) for r in rs])
        print(f"{f'{w}x{h}':<11}{mean:>6.1f}{f'{min(wv)}-{max(wv)}':>9}"
              f"{np.mean([r['secs'] for r in rs]):>8.1f}{acc:>7.1f}"
              f"{np.mean([r['leak'] for r in rs]):>6.1f}"
              f"{np.mean([r['hit'] for r in rs]):>5.1f}")

    spread = (max(means) - min(means)) / max(means)
    print("-" * 52)
    print(f"mean wave {np.mean(means):.1f} | "
          f"geometry spread {100 * spread:.1f}% "
          f"(tolerance {100 * args.tolerance:.0f}%)")
    if spread > args.tolerance:
        print("\nFAIL: difficulty depends on terminal size. Speeds should be "
              "derived from geometry, not fixed in cells/sec.")
        return 1
    print("OK: difficulty is geometry-neutral.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
