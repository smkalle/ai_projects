# Funky Star Shooter v2 — a terminal shooter that renders on the GPU

The simulation *and* the rasterizer run on the GPU. Every frame CUDA advances
the starfield, bullets, invaders, collisions and spawns, then rasterizes the
whole scene into an `(h × w)` grid of packed glyph+colour integers. The CPU
does exactly one thing with that grid: blit it to the terminal.

```
NVIDIA GeForce MX250 | SM 6.1 | CUDA 12.9 | sim+raster on device
 SCORE 000420  WAVE 04  LIVES ###..  SHOTS 00317  FPS  60.0
a/d or <-/->  move   space fire   p pause   q quit
```

---

## Play it

```bash
python3 -m venv ~/.star-venv
~/.star-venv/bin/pip install -r requirements.txt
~/.star-venv/bin/python star_shooter.py
```

No GPU? It still runs — the NumPy backend is a complete, tested implementation
of the same physics:

```bash
python3 star_shooter.py --backend numpy
```

| Key | Action |
|---|---|
| `←` `→` or `a` `d` | move |
| `space`, `↑`, or `w` | fire |
| `p` | pause |
| `r` | restart (on game over) |
| `q` / `Esc` | quit |

Shoot the `V` invaders. Every hit scores 10. An invader that reaches the
bottom — or reaches *you* — costs a life. You get five. Every 12 kills raises
the wave, which increases spawn rate and fall speed.

Minimum terminal is 40×12; the game says so and exits rather than silently
corrupting its own layout. Resizing mid-game is handled.

`--backend auto` (the default) uses CUDA when it imports and otherwise falls
back to NumPy, noting why on the HUD. `--backend cuda` refuses to fall back and
prints the real error.

> **CUDA 12.x, not 13.x, for Pascal.** The `cupy-cuda12x` wheels bundle a
> runtime that still compiles `compute_61`. CUDA 13's `libnvvm` dropped compute
> capability < 7.0 and will reject these kernels on an MX250. On SM 7.0+ either
> wheel works.

---

## Design

### Cell encoding

Each terminal cell is one `int32`:

```
bits 24..31   layer   (z-order)
bits  8..15   curses colour pair
bits  0.. 7   ASCII glyph
```

Because the draw kernels resolve overlap with `atomicMax`, a higher layer
always wins and the draw passes need no ordering or synchronisation between
them. Stars deliberately share the default colour pair with the background, so
a typical row collapses to a handful of constant-colour runs and blits in a few
`addnstr` calls instead of ~800 `addch` calls.

### Per-frame flow

```
input (curses) ──► host scalars ──► GPU kernels ──┐
                                                  │  sim: stars, bullets,
   ┌──────────────────────────────────────────────┤       enemies, collide,
   │                                              │       spawn, player_hit
   │        ┌── raster: clear, stars, sprites, player
   │        ▼
   │   int32 grid ──► 1 pinned async D2H copy ──► CPU
   └── run-length blit + HUD ──► terminal
```

Exactly **two** device→host transfers per frame (the grid and a 4-int stats
block), both into pinned buffers on a non-blocking stream. All game state lives
on the device permanently; nothing is uploaded per frame.

### Kernels

| Kernel | Threads | Work |
|---|---|---|
| `k_stars` | 1/star | scroll and wrap the starfield |
| `k_bullets` | 1/bullet | move up, record previous y, expire off-screen |
| `k_enemies` | 1/enemy | fall, count leaks via `atomicAdd` |
| `k_collide` | 1/bullet | swept overlap test, `atomicExch` claims the target |
| `k_fire` | 1 | activate one bullet slot |
| `k_spawn` | 1/enemy | hash32 PRNG, `atomicSub` claims spawn budget |
| `k_player_hit` | 1/enemy | proximity test against the ship |
| `k_clear` | 1/cell | fill the grid with the blank cell |
| `k_draw_stars` | 1/star | `atomicMax` into the grid |
| `k_draw_sprites` | 1/entity | one or two glyphs, `atomicMax` |
| `k_draw_player` | 1 | `atomicMax` the ship |

Two places would double-count under parallelism if written naively. `k_collide`
must survive several bullets overlapping one invader in the same tick, so
`atomicExch(&eact[j], 0) == 1` lets exactly one bullet claim the kill.
`k_spawn` has every idle slot racing for a limited budget, so `atomicSub`
claims a token and a compensating `atomicAdd` returns it when the budget is
spent. The NumPy backend reproduces both semantics, which is what makes it
usable as a test oracle.

### Fixed timestep

Physics runs at a fixed 1/120 s tick with an accumulator and a
`MAX_STEPS_PER_FRAME` guard, so the game behaves identically at 15 fps over a
laggy SSH link and at 240 fps locally. Rendering runs at whatever rate the
terminal sustains.

### Balance

Speeds are expressed as **traversal times**, and the per-frame cell rate is
derived from the live terminal geometry:

| Constant | Meaning |
|---|---|
| `TRAVERSE_SECS = 2.0` | player crosses the full width in 2 s, at any width |
| `BULLET_SECS = 0.55` | bullet crosses the full playfield in 0.55 s |
| `FALL_SECS_BASE = 5.2` | invader falls the playfield in 5.2 s at wave 1 |
| `FALL_SECS_PER_WAVE = 0.28` | shaved per wave, floored at `FALL_SECS_MIN = 1.9` |
| `SPAWN_RATE_BASE = 0.62` | invaders/s at wave 1, `+0.17` per wave |
| `KILLS_PER_WAVE = 12`, `START_LIVES = 5` | progression |

This matters more than it looks. With absolute cells/sec the game was roughly
twice as hard on a maximized 200×50 terminal as on 80×24, because the player
needed longer to cross the screen while invaders kept arriving at the same
wall-clock rate. Normalising to time makes a wide terminal a nicer view of the
same game rather than a harder one.

`tools/difficulty_sweep.py` verifies this by putting a scripted bot in the
pilot's seat and driving the real backend through the same tick sequence as
`Game._tick`:

```
geometry     wave    range    secs   acc%  leak  hit
60x20         7.4     5-10    87.4   31.6   2.0  3.0
80x24         6.9      5-9    85.0   30.3   2.2  2.8
100x30        7.1      6-9    87.0   30.3   2.8  2.2
120x36        7.1      5-9    86.3   29.9   3.1  1.9
160x44        7.3      5-9    87.7   29.7   3.4  1.6
200x50        7.3      5-9    87.9   29.7   3.7  1.3
240x64        7.5      6-9    89.6   29.5   3.8  1.2
mean wave 7.2 | geometry spread 8.0% (tolerance 20%)
```

The sweep exits non-zero if mean wave varies more than 20% across geometries.
The bot is deliberately mediocre — it chases whichever invader is lowest, fires
only when roughly aligned, and never leads a target — so treat wave 7 as a
floor for a competent human, not a ceiling. Re-run it after changing any
movement or spawn constant.

---

## Tooling

```bash
pytest -q                              # 37 tests, no GPU and no TTY needed
python3 tools/check_kernel_abi.py      # static CUDA launch-signature check
python3 tools/difficulty_sweep.py      # bot-piloted difficulty calibration
python3 star_shooter.py --bench --grid 400x200 --bullets 65536 --enemies 16384
```

**`check_kernel_abi.py`** parses `CUDA_SRC`, extracts each kernel's parameter
list, and compares it against every call site's argument tuple — arity *and*
dtype. CuPy only resolves `RawKernel` arguments at launch time, so without this
a mismatch is invisible until you are on a real GPU, where it surfaces as an
opaque `CUDA_ERROR_INVALID_VALUE`. It also flags kernels that are compiled but
never launched. Run it after touching any kernel signature.

**`--bench`** is headless and reports sim and raster microseconds per frame
separately. At the default scene size the GPU is *not* the bottleneck and never
will be — ~1500 entities is far below launch-overhead break-even. Crank
`--grid` and the entity counts to see where the device pulls ahead of NumPy;
that is the honest way to read this demo.

**Tests.** The NumPy backend is the executable specification: it implements the
same semantics as the CUDA kernels, so the suite pins behaviour the GPU path is
expected to match. `TestRegressions` locks down each v1 bug;
`TestGeometryNormalisation` locks down the v2.0 one.

---

## What changed from v1

v1 ran, but most of it did not work — and every failure was swallowed by a bare
`except: pass`, so none of it was visible.

| # | Bug | Effect |
|---|---|---|
| 1 | `k_fire` compared `threadIdx` to the slot under a 1-thread launch | only slot 0 ever fired — 1 usable shot in 300 |
| 2 | point collision test (r≈0.77) vs. 1.8-cells/frame bullets | bullets tunnelled through invaders; "misses" were physics, not aim |
| 3 | spawn x was `(s>>16)%1000/100`, never scaled by width | every invader spawned in columns 0–10 |
| 4 | `score_d` initialised to `5` | score started at 5 |
| 5 | `max(height, 24)` inflated the geometry | out-of-bounds writes; traceback on quit in small terminals |
| 6 | only the starfield used `dt` | physics sped up or crawled with frame rate |
| 7 | one `getch()` per frame | couldn't move and fire in the same frame |
| 8 | leaked invaders were free | no lives, no stakes, no game over |
| 9 | eight bare `except: pass` | every one of the above failed silently |
| 10 | non-atomic kill claim | two bullets could double-score one invader |
| 11 | 6 kernels over ~1400 elements; ~800 `addch`/frame; `deviceSynchronize()` + 7 `.get()` | CPU did ~100× the GPU's work in a "GPU-powered" demo, fully serialised |

**Bug 12, found during v2 review:** absolute cells/sec speeds against an
absolute enemies/sec spawn rate made difficulty scale with terminal size. Fixed
by deriving all speeds from geometry; pinned by `TestGeometryNormalisation` and
by the sweep's spread check.

Beyond the fixes: GPU rasterizer, run-length blit, fixed timestep, lives and
waves, pause/restart, resize handling, WASD alternates (arrow escape sequences
get mangled by some mobile SSH clients), a NumPy fallback backend, `--bench`,
a kernel ABI checker, a difficulty harness, and a test suite.

---

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `--backend cuda requested, but the GPU path is unavailable` | CuPy missing or driver too old. Run `--backend numpy`, or install `cupy-cuda12x`. |
| Silently running on CPU | The banner shows the active backend; a dim note above the HUD explains why CUDA was skipped. |
| `Terminal is NxM; need at least 40x12` | Resize the terminal. |
| Pascal GPU rejected | You installed `cupy-cuda13x`. CUDA 13's `libnvvm` dropped compute capability < 7.0. Use `cupy-cuda12x`. |
| Arrow keys do nothing over SSH | Use `a`/`d` and `w`. Some mobile clients mangle escape sequences. |
| `No TTY` | Run in a real terminal, or use `--bench`. |
| `nvrtc` or `CUDA_ERROR_INVALID_VALUE` after editing a kernel | Run `tools/check_kernel_abi.py`. |

## Layout

```
star_shooter/
├── star_shooter.py           # kernels, both backends, game loop
├── test_star_shooter.py      # 37 tests, GPU-free
├── tools/
│   ├── check_kernel_abi.py   # static kernel launch verification
│   └── difficulty_sweep.py   # bot-piloted difficulty calibration
├── requirements.txt
└── README.md
```

## License

MIT.
