#!/usr/bin/env python3
"""
FUNKY STAR SHOOTER v2 - a terminal shooter whose simulation *and* rasterizer
run on the GPU.

Every frame the GPU advances the starfield, bullets, invaders, collisions and
spawns, then rasterizes the entire scene into an (h x w) cell grid of packed
glyph+colour integers. The CPU does exactly one thing with that grid: blit it
to the terminal. Input handling and the HUD are the only other host work.

Two interchangeable backends implement identical physics:
  * CudaBackend  - CuPy RawModule, one CUDA kernel per pass.
  * NumpyBackend - vectorized NumPy, no GPU required.

Usage:
    python3 star_shooter.py                  # auto-detect backend
    python3 star_shooter.py --backend numpy  # force CPU
    python3 star_shooter.py --bench          # headless throughput benchmark

Controls:
    left/right or a/d   move
    space / up / w      fire
    p                   pause
    r                   restart (on game over)
    q / esc             quit
"""
from __future__ import annotations

import argparse
import ctypes
import sys
import time

import numpy as np

# --------------------------------------------------------------------------
# Cell encoding.  Each terminal cell is one int32:
#
#     bits 24..31 : layer   (z-order; atomicMax on the GPU resolves overlap)
#     bits  8..15 : curses colour pair index
#     bits  0.. 7 : ASCII glyph
#
# Because atomicMax picks the largest value, a higher layer always wins and no
# ordering between draw kernels is required.
# --------------------------------------------------------------------------
LAYER_BLANK, LAYER_STAR, LAYER_BULLET, LAYER_ENEMY, LAYER_PLAYER = 0, 1, 2, 3, 4

PAIR_DEFAULT, PAIR_BULLET, PAIR_ENEMY, PAIR_PLAYER = 0, 1, 2, 3


def cell(layer: int, pair: int, ch: str) -> int:
    return (layer << 24) | (pair << 8) | ord(ch)


CELL_BLANK = cell(LAYER_BLANK, PAIR_DEFAULT, " ")
CELL_STAR = cell(LAYER_STAR, PAIR_DEFAULT, ".")
CELL_BULLET = cell(LAYER_BULLET, PAIR_BULLET, "|")
CELL_ENEMY_TOP = cell(LAYER_ENEMY, PAIR_ENEMY, "V")
CELL_ENEMY_BOT = cell(LAYER_ENEMY, PAIR_ENEMY, "v")
CELL_PLAYER = cell(LAYER_PLAYER, PAIR_PLAYER, "A")

# stats[] slots shared by both backends
S_SCORE, S_KILLS, S_LEAK, S_HIT, S_N = 0, 1, 2, 3, 4

# --------------------------------------------------------------------------
# Tunables.
#
# Speeds are expressed as *traversal times*, not cells per second, and the
# per-frame cell rate is derived from the live terminal geometry. This matters:
# with absolute cell rates the game was roughly twice as hard on a maximized
# 200x50 terminal as on 80x24, because the player needed longer to cross the
# screen while invaders kept arriving at the same wall-clock rate. Normalising
# to time makes a wide terminal a nicer view of the same game rather than a
# harder one.
#
# Calibrated with tools/difficulty_sweep.py: a scripted target-priority bot
# reaches wave 6.8-7.2 in ~85s at every geometry from 60x20 to 240x64 (spread
# 5-10 over 8 seeds). Re-run the sweep after touching any of these.
# --------------------------------------------------------------------------
DT = 1.0 / 120.0          # fixed physics tick
MAX_STEPS_PER_FRAME = 8   # spiral-of-death guard

TRAVERSE_SECS = 2.0       # player: seconds to cross the full width
BULLET_SECS = 0.55        # bullet: seconds to cross the full playfield
FALL_SECS_BASE = 5.2      # invader: seconds to fall the playfield at wave 1
FALL_SECS_PER_WAVE = 0.28 # ...shaved per wave
FALL_SECS_MIN = 1.9       # ...floor, so late waves stay winnable
FIRE_COOLDOWN = 0.09
SPAWN_RATE_BASE = 0.62    # enemies per second (wave 1)
SPAWN_RATE_PER_WAVE = 0.17
KILLS_PER_WAVE = 12
START_LIVES = 5
MAX_BULLETS = 512
MAX_ENEMIES = 512
STAR_DENSITY = 0.10       # stars per terminal cell


def player_speed(w: float) -> float:
    """Cells/sec such that crossing the screen always takes TRAVERSE_SECS."""
    return max(1.0, (w - 3.0)) / TRAVERSE_SECS


def bullet_speed(play_h: float) -> float:
    return max(1.0, play_h) / BULLET_SECS


def enemy_speed(play_h: float, wave: int) -> float:
    fall = max(FALL_SECS_MIN,
               FALL_SECS_BASE - FALL_SECS_PER_WAVE * (wave - 1))
    return max(1.0, play_h) / fall


def spawn_rate(wave: int) -> float:
    return SPAWN_RATE_BASE + SPAWN_RATE_PER_WAVE * (wave - 1)


# ==========================================================================
# CUDA source - one module, compiled once at startup.
# ==========================================================================
CUDA_SRC = r"""
#define S_SCORE 0
#define S_KILLS 1
#define S_LEAK  2
#define S_HIT   3

__device__ __forceinline__ unsigned int hash32(unsigned int x) {
    x ^= x >> 16; x *= 0x7feb352du;
    x ^= x >> 15; x *= 0x846ca68bu;
    x ^= x >> 16; return x;
}

extern "C" __global__
void k_stars(float* sy, const float* ssp, float dt, int n, float h) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= n) return;
    float y = sy[i] + ssp[i] * dt;
    if (y >= h) y -= h;
    sy[i] = y;
}

extern "C" __global__
void k_bullets(float* by, float* bpy, int* bact, float d, int n) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= n || !bact[i]) return;
    bpy[i] = by[i];
    float y = by[i] - d;
    by[i] = y;
    if (y < 0.f) bact[i] = 0;
}

extern "C" __global__
void k_enemies(float* ey, int* eact, float d, int n, float h, int* stats) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= n || !eact[i]) return;
    float y = ey[i] + d;
    ey[i] = y;
    if (y >= h) {
        if (atomicExch(&eact[i], 0) == 1) atomicAdd(&stats[S_LEAK], 1);
    }
}

/* Swept collision: the bullet occupied the span [by, bpy] during this tick,
   so fast bullets can no longer tunnel through invaders. atomicExch claims
   the target, guaranteeing one kill is scored per enemy even when several
   bullets overlap it in the same tick. */
extern "C" __global__
void k_collide(const float* bx, const float* by, const float* bpy, int* bact,
               const float* ex, const float* ey, int* eact,
               int* stats, int nb, int ne) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= nb || !bact[i]) return;
    float x = bx[i], y0 = by[i], y1 = bpy[i];
    for (int j = 0; j < ne; ++j) {
        if (!eact[j]) continue;
        if (fabsf(x - ex[j]) >= 0.9f) continue;
        float yy = ey[j];
        if (yy < y0 - 0.5f || yy > y1 + 0.5f) continue;
        if (atomicExch(&eact[j], 0) == 1) {
            bact[i] = 0;
            atomicAdd(&stats[S_SCORE], 10);
            atomicAdd(&stats[S_KILLS], 1);
            return;
        }
    }
}

extern "C" __global__
void k_fire(float* bx, float* by, float* bpy, int* bact,
            float px, float py, int slot, int n) {
    if (blockIdx.x * blockDim.x + threadIdx.x != 0) return;
    if (slot < 0 || slot >= n) return;
    bx[slot] = px; by[slot] = py; bpy[slot] = py; bact[slot] = 1;
}

extern "C" __global__
void k_spawn(float* ex, float* ey, int* eact,
             unsigned int seed, int n, int* budget, float w) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= n || eact[i]) return;
    unsigned int s = hash32(seed ^ hash32((unsigned int)i));
    if ((s & 0xFFu) >= 48u) return;              /* thin the candidate set */
    if (atomicSub(budget, 1) > 0) {
        eact[i] = 1;
        ex[i] = 1.0f + (float)(hash32(s) % 100000u) / 100000.0f * (w - 2.0f);
        ey[i] = 0.f;
    } else {
        atomicAdd(budget, 1);
    }
}

extern "C" __global__
void k_player_hit(const float* ex, const float* ey, int* eact,
                  float px, float py, int ne, int* stats) {
    int j = blockIdx.x * blockDim.x + threadIdx.x;
    if (j >= ne || !eact[j]) return;
    if (fabsf(ey[j] - py) < 1.0f && fabsf(ex[j] - px) < 1.2f) {
        if (atomicExch(&eact[j], 0) == 1) atomicAdd(&stats[S_HIT], 1);
    }
}

/* ---------------- rasterizer ---------------- */

extern "C" __global__
void k_clear(int* grid, int n, int blank) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i < n) grid[i] = blank;
}

extern "C" __global__
void k_draw_stars(int* grid, const float* sx, const float* sy,
                  int n, int w, int h, int val) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= n) return;
    int x = (int)sx[i], y = (int)sy[i];
    if (x < 0 || x >= w || y < 1 || y >= h) return;
    atomicMax(&grid[y * w + x], val);
}

extern "C" __global__
void k_draw_sprites(int* grid, const float* xs, const float* ys,
                    const int* act, int n, int w, int h,
                    int val0, int val1) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= n || !act[i]) return;
    int x = (int)(xs[i] + 0.5f), y = (int)ys[i];
    if (x < 0 || x >= w) return;
    if (y >= 1 && y < h) atomicMax(&grid[y * w + x], val0);
    if (val1 != 0 && y + 1 >= 1 && y + 1 < h)
        atomicMax(&grid[(y + 1) * w + x], val1);
}

extern "C" __global__
void k_draw_player(int* grid, int px, int py, int w, int h, int val) {
    if (blockIdx.x * blockDim.x + threadIdx.x != 0) return;
    if (px < 0 || px >= w || py < 1 || py >= h) return;
    atomicMax(&grid[py * w + px], val);
}
"""


# ==========================================================================
# Backends
# ==========================================================================
class NumpyBackend:
    """Reference implementation. No GPU, identical semantics."""

    name = "numpy"

    def __init__(self, w: int, h: int, nb: int, ne: int, ns: int, seed: int = 0):
        self.rng = np.random.default_rng(seed)
        self.nb, self.ne = nb, ne
        self.bx = np.zeros(nb, np.float32)
        self.by = np.zeros(nb, np.float32)
        self.bpy = np.zeros(nb, np.float32)
        self.bact = np.zeros(nb, np.int32)
        self.ex = np.zeros(ne, np.float32)
        self.ey = np.zeros(ne, np.float32)
        self.eact = np.zeros(ne, np.int32)
        self.stats = np.zeros(S_N, np.int32)
        self.ns = ns
        self.resize(w, h)

    # -- lifecycle ------------------------------------------------------
    def resize(self, w: int, h: int) -> None:
        self.w, self.h = w, h
        self.sx = self.rng.uniform(0, w, self.ns).astype(np.float32)
        self.sy = self.rng.uniform(0, h, self.ns).astype(np.float32)
        self.ssp = self.rng.uniform(3.0, 14.0, self.ns).astype(np.float32)
        self.grid = np.full((h, w), CELL_BLANK, np.int32)

    def reset(self) -> None:
        self.bact[:] = 0
        self.eact[:] = 0
        self.stats[:] = 0

    # -- simulation -----------------------------------------------------
    def step(self, dt: float, bullet_speed: float, enemy_speed: float,
             play_h: float) -> None:
        self.sy += self.ssp * dt
        np.subtract(self.sy, self.h, out=self.sy, where=self.sy >= self.h)

        m = self.bact != 0
        self.bpy[m] = self.by[m]
        self.by[m] -= bullet_speed * dt
        self.bact[m & (self.by < 0.0)] = 0

        m = self.eact != 0
        self.ey[m] += enemy_speed * dt
        leaked = m & (self.ey >= play_h)
        n_leak = int(leaked.sum())
        if n_leak:
            self.eact[leaked] = 0
            self.stats[S_LEAK] += n_leak

        self._collide()

    def _collide(self) -> None:
        ba = np.flatnonzero(self.bact)
        ea = np.flatnonzero(self.eact)
        if ba.size == 0 or ea.size == 0:
            return
        dx = np.abs(self.bx[ba][:, None] - self.ex[ea][None, :])
        yy = self.ey[ea][None, :]
        hit = (dx < 0.9) & (yy >= self.by[ba][:, None] - 0.5) \
                         & (yy <= self.bpy[ba][:, None] + 0.5)
        bi, ej = np.nonzero(hit)
        if bi.size == 0:
            return
        # one bullet per enemy, then one enemy per bullet
        _, keep = np.unique(ej, return_index=True)
        bi, ej = bi[keep], ej[keep]
        _, keep = np.unique(bi, return_index=True)
        bi, ej = bi[keep], ej[keep]
        self.bact[ba[bi]] = 0
        self.eact[ea[ej]] = 0
        self.stats[S_SCORE] += 10 * bi.size
        self.stats[S_KILLS] += bi.size

    def fire(self, px: float, py: float, slot: int) -> None:
        self.bx[slot] = px
        self.by[slot] = py
        self.bpy[slot] = py
        self.bact[slot] = 1

    def spawn(self, budget: int, seed: int) -> None:
        if budget <= 0:
            return
        free = np.flatnonzero(self.eact == 0)
        if free.size == 0:
            return
        pick = self.rng.choice(free, size=min(budget, free.size), replace=False)
        self.eact[pick] = 1
        self.ex[pick] = self.rng.uniform(1.0, self.w - 1.0, pick.size)
        self.ey[pick] = 0.0

    def player_hit(self, px: float, py: float) -> None:
        m = (self.eact != 0) & (np.abs(self.ey - py) < 1.0) \
                             & (np.abs(self.ex - px) < 1.2)
        n = int(m.sum())
        if n:
            self.eact[m] = 0
            self.stats[S_HIT] += n

    # -- rasterizer -----------------------------------------------------
    def raster(self, px: int, py: int) -> np.ndarray:
        g = self.grid
        g.fill(CELL_BLANK)
        w, h = self.w, self.h

        x = self.sx.astype(np.int32)
        y = self.sy.astype(np.int32)
        m = (x >= 0) & (x < w) & (y >= 1) & (y < h)
        g[y[m], x[m]] = CELL_STAR

        m = self.bact != 0
        x = (self.bx[m] + 0.5).astype(np.int32)
        y = self.by[m].astype(np.int32)
        k = (x >= 0) & (x < w) & (y >= 1) & (y < h)
        g[y[k], x[k]] = CELL_BULLET

        m = self.eact != 0
        x = (self.ex[m] + 0.5).astype(np.int32)
        y = self.ey[m].astype(np.int32)
        k = (x >= 0) & (x < w) & (y >= 1) & (y < h)
        g[y[k], x[k]] = CELL_ENEMY_TOP
        y2 = y + 1
        k = (x >= 0) & (x < w) & (y2 >= 1) & (y2 < h)
        g[y2[k], x[k]] = CELL_ENEMY_BOT

        if 0 <= px < w and 1 <= py < h:
            g[py, px] = CELL_PLAYER
        return g

    def read_stats(self) -> np.ndarray:
        return self.stats

    def active_enemies(self) -> int:
        return int((self.eact != 0).sum())

    def sync(self) -> None:
        pass

    def describe(self) -> str:
        return f"CPU numpy {np.__version__} | no CUDA"


class CudaBackend:
    """CuPy RawModule backend. Physics and rasterization both on device."""

    name = "cuda"

    def __init__(self, w: int, h: int, nb: int, ne: int, ns: int, seed: int = 0):
        import cupy as cp  # noqa: F401  (lazy: keeps CPU path import-clean)
        self.cp = cp
        self.mod = cp.RawModule(code=CUDA_SRC, options=("--use_fast_math",))
        self.k = {n: self.mod.get_function(n) for n in (
            "k_stars", "k_bullets", "k_enemies", "k_collide", "k_fire",
            "k_spawn", "k_player_hit", "k_clear", "k_draw_stars",
            "k_draw_sprites", "k_draw_player")}
        self.stream = cp.cuda.Stream(non_blocking=True)
        self.rng = np.random.default_rng(seed)
        self.nb, self.ne, self.ns = nb, ne, ns

        z32 = lambda n: cp.zeros(n, cp.float32)  # noqa: E731
        zi = lambda n: cp.zeros(n, cp.int32)     # noqa: E731
        self.bx, self.by, self.bpy = z32(nb), z32(nb), z32(nb)
        self.bact = zi(nb)
        self.ex, self.ey = z32(ne), z32(ne)
        self.eact = zi(ne)
        self.stats = zi(S_N)
        self.budget = zi(1)
        self.resize(w, h)

    @staticmethod
    def _blk(n: int):
        return ((n + 255) // 256,), (256,)

    def resize(self, w: int, h: int) -> None:
        cp = self.cp
        self.w, self.h = w, h
        self.sx = cp.asarray(self.rng.uniform(0, w, self.ns).astype(np.float32))
        self.sy = cp.asarray(self.rng.uniform(0, h, self.ns).astype(np.float32))
        self.ssp = cp.asarray(
            self.rng.uniform(3.0, 14.0, self.ns).astype(np.float32))
        self.grid = cp.full(h * w, CELL_BLANK, cp.int32)
        # pinned staging buffers: device->host copies skip the pageable bounce
        self.host_grid = cp.cuda.alloc_pinned_memory(h * w * 4)
        self.grid_view = np.frombuffer(
            self.host_grid, np.int32, h * w).reshape(h, w)
        self.host_stats = cp.cuda.alloc_pinned_memory(S_N * 4)
        self.stats_view = np.frombuffer(self.host_stats, np.int32, S_N)
        self._grid_ptr = ctypes.c_void_p(self.host_grid.ptr)
        self._stats_ptr = ctypes.c_void_p(self.host_stats.ptr)
        self._pinned_ok = True

    def reset(self) -> None:
        self.bact[:] = 0
        self.eact[:] = 0
        self.stats[:] = 0

    def step(self, dt: float, bullet_speed: float, enemy_speed: float,
             play_h: float) -> None:
        nb, ne, ns = self.nb, self.ne, self.ns
        f32, i32 = np.float32, np.int32
        with self.stream:
            self.k["k_stars"](*self._blk(ns), (
                self.sy, self.ssp, f32(dt), i32(ns), f32(self.h)))
            self.k["k_bullets"](*self._blk(nb), (
                self.by, self.bpy, self.bact, f32(bullet_speed * dt), i32(nb)))
            self.k["k_enemies"](*self._blk(ne), (
                self.ey, self.eact, f32(enemy_speed * dt), i32(ne),
                f32(play_h), self.stats))
            self.k["k_collide"](*self._blk(nb), (
                self.bx, self.by, self.bpy, self.bact,
                self.ex, self.ey, self.eact, self.stats, i32(nb), i32(ne)))

    def fire(self, px: float, py: float, slot: int) -> None:
        with self.stream:
            self.k["k_fire"]((1,), (1,), (
                self.bx, self.by, self.bpy, self.bact,
                np.float32(px), np.float32(py), np.int32(slot),
                np.int32(self.nb)))

    def spawn(self, budget: int, seed: int) -> None:
        if budget <= 0:
            return
        with self.stream:
            self.budget[0] = budget
            self.k["k_spawn"](*self._blk(self.ne), (
                self.ex, self.ey, self.eact, np.uint32(seed & 0xFFFFFFFF),
                np.int32(self.ne), self.budget, np.float32(self.w)))

    def player_hit(self, px: float, py: float) -> None:
        with self.stream:
            self.k["k_player_hit"](*self._blk(self.ne), (
                self.ex, self.ey, self.eact, np.float32(px), np.float32(py),
                np.int32(self.ne), self.stats))

    def raster(self, px: int, py: int) -> np.ndarray:
        cp = self.cp
        w, h, n = self.w, self.h, self.w * self.h
        i32 = np.int32
        with self.stream:
            self.k["k_clear"](*self._blk(n), (
                self.grid, i32(n), i32(CELL_BLANK)))
            self.k["k_draw_stars"](*self._blk(self.ns), (
                self.grid, self.sx, self.sy, i32(self.ns), i32(w), i32(h),
                i32(CELL_STAR)))
            self.k["k_draw_sprites"](*self._blk(self.nb), (
                self.grid, self.bx, self.by, self.bact, i32(self.nb),
                i32(w), i32(h), i32(CELL_BULLET), i32(0)))
            self.k["k_draw_sprites"](*self._blk(self.ne), (
                self.grid, self.ex, self.ey, self.eact, i32(self.ne),
                i32(w), i32(h), i32(CELL_ENEMY_TOP), i32(CELL_ENEMY_BOT)))
            self.k["k_draw_player"]((1,), (1,), (
                self.grid, i32(px), i32(py), i32(w), i32(h),
                i32(CELL_PLAYER)))

        # One device->host transfer for the entire frame. copy_to_host_async
        # wants a ctypes host pointer; the pinned buffers avoid the pageable
        # staging bounce. Fall back to a plain sync copy if the driver or the
        # CuPy build refuses the async path.
        if self._pinned_ok:
            try:
                self.grid.data.copy_to_host_async(
                    self._grid_ptr, n * 4, self.stream)
                self.stats.data.copy_to_host_async(
                    self._stats_ptr, S_N * 4, self.stream)
                self.stream.synchronize()
                return self.grid_view
            except Exception:                          # noqa: BLE001
                self._pinned_ok = False
        self.stream.synchronize()
        np.copyto(self.grid_view, cp.asnumpy(self.grid).reshape(h, w))
        np.copyto(self.stats_view, cp.asnumpy(self.stats))
        return self.grid_view

    def read_stats(self) -> np.ndarray:
        return self.stats_view

    def active_enemies(self) -> int:
        return int(self.cp.count_nonzero(self.eact))

    def sync(self) -> None:
        self.stream.synchronize()

    def describe(self) -> str:
        cp = self.cp
        p = cp.cuda.runtime.getDeviceProperties(0)
        v = cp.cuda.runtime.runtimeGetVersion()
        return (f"{p['name'].decode()[:22]} | SM {p['major']}.{p['minor']} "
                f"| CUDA {v // 1000}.{v % 1000 // 10} | sim+raster on device")


def make_backend(kind: str, w: int, h: int, nb: int, ne: int, ns: int):
    """Returns (backend, note). Falls back to numpy with an explanation."""
    if kind in ("auto", "cuda"):
        try:
            return CudaBackend(w, h, nb, ne, ns), ""
        except Exception as exc:                       # noqa: BLE001
            if kind == "cuda":
                raise SystemExit(
                    f"--backend cuda requested, but the GPU path is "
                    f"unavailable:\n    {type(exc).__name__}: {exc}\n"
                    f"Install cupy-cuda12x (see README), or use "
                    f"--backend numpy.")
            return NumpyBackend(w, h, nb, ne, ns), f"CUDA unavailable: {exc}"
    return NumpyBackend(w, h, nb, ne, ns), ""


# ==========================================================================
# Game
# ==========================================================================
MIN_W, MIN_H = 40, 12


class Game:
    def __init__(self, stdscr, backend_kind: str, star_scale: float):
        import curses
        self.curses = curses
        self.stdscr = stdscr
        self.star_scale = star_scale
        curses.curs_set(0)
        stdscr.nodelay(True)
        self._init_colors()

        self.h, self.w = stdscr.getmaxyx()
        self._check_size()
        self.backend, self.note = make_backend(
            backend_kind, self.w, self.h, MAX_BULLETS, MAX_ENEMIES,
            self._star_count())
        self.banner = self.backend.describe()
        self.reset()

    # -- setup ----------------------------------------------------------
    def _init_colors(self) -> None:
        c = self.curses
        self.has_color = False
        try:
            c.start_color()
            c.use_default_colors()
            c.init_pair(PAIR_BULLET, c.COLOR_CYAN, -1)
            c.init_pair(PAIR_ENEMY, c.COLOR_RED, -1)
            c.init_pair(PAIR_PLAYER, c.COLOR_YELLOW, -1)
            self.has_color = True
        except Exception:                              # noqa: BLE001
            pass
        self.attrs = [0] * 8
        if self.has_color:
            for p in (PAIR_BULLET, PAIR_ENEMY, PAIR_PLAYER):
                self.attrs[p] = c.color_pair(p)
        self.attrs[PAIR_DEFAULT] = c.A_DIM   # dims the starfield, not the HUD

    def _check_size(self) -> None:
        if self.h < MIN_H or self.w < MIN_W:
            raise SystemExit(
                f"Terminal is {self.w}x{self.h}; need at least "
                f"{MIN_W}x{MIN_H}. Resize and rerun.")

    def _star_count(self) -> int:
        return max(32, int(self.w * self.h * STAR_DENSITY * self.star_scale))

    def reset(self) -> None:
        self.play_h = self.h - 3          # rows h-3..h-1 belong to the HUD
        self.px = self.w / 2.0
        self.py = self.play_h - 1
        self.lives = START_LIVES
        self.wave = 1
        self.shots = 0
        self.kills_seen = 0
        self.spawn_acc = 0.0
        self.accum = 0.0
        self.fire_timer = 0.0
        self.paused = False
        self.over = False
        self.fps = 60.0
        self.backend.reset()

    def _handle_resize(self) -> None:
        self.h, self.w = self.stdscr.getmaxyx()
        self._check_size()
        self.backend.ns = self._star_count()
        self.backend.resize(self.w, self.h)
        self.play_h = self.h - 3
        self.py = self.play_h - 1
        self.px = min(self.px, self.w - 2.0)

    # -- input ----------------------------------------------------------
    def _drain_input(self):
        """Read the whole key queue: move and fire can happen in one frame."""
        c = self.curses
        move, fire, quit_, pause, restart, resize = 0, False, False, False, False, False
        while True:
            k = self.stdscr.getch()
            if k == -1:
                break
            if k in (ord("q"), ord("Q"), 27):
                quit_ = True
            elif k == c.KEY_RESIZE:
                resize = True
            elif k in (c.KEY_LEFT, ord("a"), ord("A")):
                move -= 1
            elif k in (c.KEY_RIGHT, ord("d"), ord("D")):
                move += 1
            elif k in (32, c.KEY_UP, ord("w"), ord("W")):
                fire = True
            elif k in (ord("p"), ord("P")):
                pause = True
            elif k in (ord("r"), ord("R")):
                restart = True
        # clamp: key autorepeat must not scale movement speed
        return max(-1, min(1, move)), fire, quit_, pause, restart, resize

    # -- simulation -----------------------------------------------------
    def _tick(self, move: int, fire: bool) -> None:
        b = self.backend
        ph = float(self.play_h)

        if move:
            self.px = min(
                max(1.0, self.px + move * player_speed(self.w) * DT),
                self.w - 2.0)

        self.fire_timer -= DT
        if fire and self.fire_timer <= 0.0:
            b.fire(self.px, self.py - 1, self.shots % MAX_BULLETS)
            self.shots += 1
            self.fire_timer = FIRE_COOLDOWN

        b.step(DT, bullet_speed(ph), enemy_speed(ph, self.wave), ph)
        b.player_hit(self.px, self.py)

        self.spawn_acc += spawn_rate(self.wave) * DT
        n = int(self.spawn_acc)
        if n:
            self.spawn_acc -= n
            b.spawn(n, int(time.time_ns()) & 0xFFFFFFFF)

    def _apply_stats(self) -> None:
        s = self.backend.read_stats()
        kills = int(s[S_KILLS])
        if kills // KILLS_PER_WAVE + 1 > self.wave:
            self.wave = kills // KILLS_PER_WAVE + 1
        lost = int(s[S_LEAK]) + int(s[S_HIT])
        if START_LIVES - lost != self.lives:
            self.lives = max(0, START_LIVES - lost)
            if self.lives == 0:
                self.over = True

    # -- rendering ------------------------------------------------------
    def _blit(self, grid: np.ndarray) -> None:
        """One addnstr per constant-colour run. Stars share the default pair,
        so a typical row collapses to a handful of spans."""
        stdscr = self.stdscr
        chars = (grid & 0xFF).astype(np.uint8)
        pairs = ((grid >> 8) & 0xFF).astype(np.uint8)
        w = self.w
        for y in range(self.play_h):
            row_p = pairs[y]
            row_txt = chars[y].tobytes().decode("latin-1")
            cuts = np.flatnonzero(row_p[1:] != row_p[:-1]) + 1
            start = 0
            for end in (*cuts.tolist(), w):
                if y == self.h - 1 and end == w:
                    end -= 1
                if end > start:
                    try:
                        stdscr.addnstr(y, start, row_txt[start:end],
                                       end - start,
                                       self.attrs[row_p[start] & 7])
                    except Exception:                  # noqa: BLE001
                        pass
                start = end

    def _hud(self) -> None:
        s = self.backend.read_stats()
        c = self.curses
        left = (f" SCORE {int(s[S_SCORE]):06d}  WAVE {self.wave:02d}  "
                f"LIVES {'#' * self.lives}{'.' * (START_LIVES - self.lives)}  "
                f"SHOTS {self.shots:05d}  FPS {self.fps:5.1f} ")
        right = "a/d or <-/->  move   space fire   p pause   q quit"
        self._safe(0, 0, self.banner[:self.w].ljust(self.w), c.A_REVERSE)
        self._safe(self.h - 2, 0, left[:self.w])
        self._safe(self.h - 1, 0, right[:self.w - 1])
        if self.note:
            self._safe(self.h - 3, 0, self.note[:self.w - 1], c.A_DIM)

    def _safe(self, y: int, x: int, text: str, attr: int = 0) -> None:
        try:
            self.stdscr.addnstr(y, x, text, max(0, self.w - x - 1), attr)
        except Exception:                              # noqa: BLE001
            pass

    def _game_over(self) -> None:
        c = self.curses
        s = self.backend.read_stats()
        lines = ["G A M E   O V E R",
                 f"score {int(s[S_SCORE])}   wave {self.wave}   "
                 f"kills {int(s[S_KILLS])}   shots {self.shots}",
                 f"accuracy {100.0 * int(s[S_KILLS]) / max(1, self.shots):.1f}%",
                 "", "r  restart      q  quit"]
        bw = min(self.w - 2, max(len(l) for l in lines) + 6)
        bh = len(lines) + 2
        top = max(1, self.h // 2 - bh // 2)
        left = max(0, (self.w - bw) // 2)
        for r in range(bh):                       # clear the panel first
            self._safe(top + r, left, " " * bw, c.A_REVERSE)
        for i, ln in enumerate(lines):
            self._safe(top + 1 + i, left + (bw - len(ln)) // 2, ln,
                       c.A_REVERSE | (c.A_BOLD if i == 0 else 0))

    # -- main loop ------------------------------------------------------
    def run(self) -> None:
        last = time.perf_counter()
        target = 1.0 / 60.0
        while True:
            now = time.perf_counter()
            frame_dt = min(now - last, 0.25)
            last = now
            self.fps = self.fps * 0.92 + 0.08 / max(frame_dt, 1e-4)

            move, fire, quit_, pause, restart, resize = self._drain_input()
            if quit_:
                return
            if resize:
                self._handle_resize()
            if pause:
                self.paused = not self.paused
            if restart and self.over:
                self.reset()

            if not self.paused and not self.over:
                self.accum += frame_dt
                steps = 0
                while self.accum >= DT and steps < MAX_STEPS_PER_FRAME:
                    self._tick(move, fire)
                    self.accum -= DT
                    steps += 1
                    fire = False        # one shot per keypress, not per tick
                if steps == MAX_STEPS_PER_FRAME:
                    self.accum = 0.0
                self._apply_stats()

            grid = self.backend.raster(int(self.px + 0.5), int(self.py))
            self.stdscr.erase()
            self._blit(grid)
            self._hud()
            if self.over:
                self._game_over()
            elif self.paused:
                self._safe(self.h // 2, max(0, self.w // 2 - 4),
                           " PAUSED ", self.curses.A_REVERSE)
            self.stdscr.refresh()

            slack = target - (time.perf_counter() - now)
            if slack > 0:
                time.sleep(slack)


# ==========================================================================
# Benchmark (headless)
# ==========================================================================
def bench(kind: str, frames: int, w: int, h: int,
          nb: int, ne: int, ns: int) -> int:
    b, note = make_backend(kind, w, h, nb, ne, ns)
    if note:
        print(note)
    print(f"backend : {b.name}")
    print(f"device  : {b.describe()}")
    print(f"scene   : {w}x{h} grid | {nb} bullets | {ne} enemies | {ns} stars")

    px, py = w / 2.0, float(h - 4)
    for i in range(min(nb, 256)):
        b.fire(px, py, i)
    b.spawn(min(ne, 256), 12345)
    b.sync()

    # warmup (JIT + allocator)
    for _ in range(20):
        b.step(DT, bullet_speed(h - 3), enemy_speed(h - 3, 1), float(h - 3))
        b.raster(int(px), int(py))
    b.sync()

    t_sim = t_ras = 0.0
    t0 = time.perf_counter()
    for f in range(frames):
        a = time.perf_counter()
        b.step(DT, bullet_speed(h - 3), enemy_speed(h - 3, 1), float(h - 3))
        b.player_hit(px, py)
        if f % 8 == 0:
            b.spawn(4, f * 2654435761)
        b.sync()
        mid = time.perf_counter()
        b.raster(int(px), int(py))
        end = time.perf_counter()
        t_sim += mid - a
        t_ras += end - mid
    wall = time.perf_counter() - t0

    print(f"frames  : {frames}")
    print(f"sim     : {1e6 * t_sim / frames:9.1f} us/frame")
    print(f"raster  : {1e6 * t_ras / frames:9.1f} us/frame")
    print(f"total   : {1e6 * wall / frames:9.1f} us/frame "
          f"({frames / wall:.0f} fps ceiling)")
    print(f"score   : {int(b.read_stats()[S_SCORE])}  "
          f"active enemies {b.active_enemies()}")
    return 0


# ==========================================================================
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="CUDA terminal shooter")
    ap.add_argument("--backend", choices=("auto", "cuda", "numpy"),
                    default="auto")
    ap.add_argument("--bench", action="store_true",
                    help="headless throughput benchmark, no terminal needed")
    ap.add_argument("--frames", type=int, default=600)
    ap.add_argument("--bullets", type=int, default=MAX_BULLETS)
    ap.add_argument("--enemies", type=int, default=MAX_ENEMIES)
    ap.add_argument("--stars", type=int, default=0,
                    help="star count for --bench (0 = derive from grid)")
    ap.add_argument("--grid", default="200x60",
                    help="WxH raster size for --bench")
    ap.add_argument("--star-scale", type=float, default=1.0,
                    help="multiply the in-game starfield density")
    args = ap.parse_args(argv)

    if args.bench:
        w, h = (int(v) for v in args.grid.lower().split("x"))
        ns = args.stars or max(64, int(w * h * STAR_DENSITY))
        return bench(args.backend, args.frames, w, h,
                     args.bullets, args.enemies, ns)

    import curses
    if not sys.stdout.isatty():
        print("No TTY. Run in a real terminal, or use --bench.", file=sys.stderr)
        return 2
    try:
        curses.wrapper(lambda s: Game(s, args.backend, args.star_scale).run())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
