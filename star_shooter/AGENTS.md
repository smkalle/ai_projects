# AGENTS.md

Single-file terminal shooter: `star_shooter.py` holds `CUDA_SRC`, two
interchangeable backends (`NumpyBackend`, `CudaBackend`), and the game loop.
README.md is authoritative and detailed — read it first. This file only covers
non-obvious gotchas.

## Layout

README and every tool docstring say `tools/check_kernel_abi.py` /
`tools/difficulty_sweep.py`, but both scripts live at the **repo root**, not in
`tools/`.

- `check_kernel_abi.py` — static CUDA launch-signature/dtype check
- `difficulty_sweep.py` — bot-piloted difficulty calibration

## Verify after touching star_shooter.py

```bash
python3 -m pytest -q            # 37 tests, numpy backend only, no GPU/TTY
python3 check_kernel_abi.py     # after editing CUDA_SRC or any kernel launch
python3 difficulty_sweep.py     # after changing balance constants
```

## Non-obvious rules

- **NumpyBackend is the executable spec.** Tests exercise only numpy; the CUDA
  path is expected to match its semantics. Mirror every physics/atomics change
  in `CUDA_SRC` AND `NumpyBackend` (e.g. `k_collide`/`k_spawn` atomic semantics
  ↔ `_collide`/`spawn`) or the two backends silently diverge.
- **Kernel launch scalar args must be explicit numpy scalars** (`np.float32`,
  `np.int32`, `np.uint32`, or the `f32`/`i32` aliases). Raw Python ints/floats
  marshal wrong and only fail on a real GPU. `check_kernel_abi.py` enforces this
  and also flags compiled-but-never-launched kernels.
- **Run `check_kernel_abi.py` after touching any kernel signature or call site.**
  CuPy resolves `RawKernel` args only at launch time, so a mismatch is invisible
  until on-device, where it surfaces as an opaque `CUDA_ERROR_INVALID_VALUE`.
- **Balance constants are traversal-time, not cells/sec** (`TRAVERSE_SECS`,
  `BULLET_SECS`, `FALL_SECS_*`, `SPAWN_RATE_*`, `FIRE_COOLDOWN`,
  `KILLS_PER_WAVE`, `START_LIVES`). After changing any of them re-run
  `difficulty_sweep.py`; it fails if mean wave varies >20% across geometries.
- Physics uses a fixed `DT = 1/120` tick with a frame accumulator; never make
  physics depend on frame rate.
- CUDA wheels must be `cupy-cuda12x`. `cupy-cuda13x` drops compute capability
  <7.0 (Pascal/MX250) and rejects these kernels.