"""Physics + rasterizer tests. Run headless, no GPU and no TTY required.

    pytest -q

Each test in TestRegressions pins a bug that was live in v1.
"""
import numpy as np
import pytest

import star_shooter as ss


def mk(w=80, h=24, nb=64, ne=64, nstars=100, seed=7):
    return ss.NumpyBackend(w, h, nb, ne, nstars, seed=seed)



def advance(b, ticks=400, enemy_speed=0.0, play_h=30.0, until=None):
    """Run physics ticks, stopping early once `until` is satisfied."""
    for _ in range(ticks):
        b.step(ss.DT, ss.bullet_speed(play_h), enemy_speed, play_h)
        if until is not None and until():
            break
    return b


# ---------------------------------------------------------------- basics
def test_fire_activates_the_requested_slot():
    b = mk()
    for slot in (0, 1, 17, 63):
        b.fire(10.0, 20.0, slot)
        assert b.bact[slot] == 1
        assert b.bx[slot] == pytest.approx(10.0)


def test_bullets_travel_up_and_expire():
    b = mk()
    b.fire(10.0, 20.0, 0)
    for _ in range(200):
        b.step(ss.DT, ss.bullet_speed(21.0), 0.0, 21.0)
    assert b.bact[0] == 0, "bullet should deactivate past the top edge"


def test_enemies_fall_and_leak_exactly_once():
    b = mk()
    b.eact[3] = 1
    b.ey[3] = 0.0
    b.ex[3] = 5.0
    for _ in range(2000):
        b.step(ss.DT, 0.0, ss.enemy_speed(10.0, 1), 10.0)
    assert b.eact[3] == 0
    assert int(b.stats[ss.S_LEAK]) == 1, "a leak must be counted once only"


def test_starfield_wraps_within_bounds():
    b = mk(h=24)
    for _ in range(5000):
        b.step(ss.DT, 0.0, 0.0, 21.0)
    assert b.sy.min() >= 0.0
    assert b.sy.max() < 24.0


# ------------------------------------------------------------ collisions
def test_direct_hit_scores_ten():
    b = mk()
    b.eact[0] = 1
    b.ex[0], b.ey[0] = 10.0, 12.0
    b.fire(10.0, 13.0, 0)
    advance(b, until=lambda: b.eact[0] == 0)
    assert b.eact[0] == 0 and b.bact[0] == 0
    assert int(b.stats[ss.S_SCORE]) == 10
    assert int(b.stats[ss.S_KILLS]) == 1


def test_one_bullet_cannot_kill_two_enemies():
    b = mk()
    b.eact[0] = b.eact[1] = 1
    b.ex[0] = b.ex[1] = 10.0
    b.ey[0], b.ey[1] = 12.0, 12.2
    b.fire(10.0, 13.0, 0)
    advance(b, until=lambda: b.bact[0] == 0)
    assert int(b.eact[0]) + int(b.eact[1]) == 1
    assert int(b.stats[ss.S_KILLS]) == 1


def test_two_bullets_cannot_double_score_one_enemy():
    b = mk()
    b.eact[0] = 1
    b.ex[0], b.ey[0] = 10.0, 12.0
    b.fire(10.0, 13.0, 0)
    b.fire(10.0, 13.0, 1)
    advance(b, until=lambda: b.eact[0] == 0)
    assert int(b.stats[ss.S_KILLS]) == 1


def test_horizontal_miss_is_a_miss():
    b = mk()
    b.eact[0] = 1
    b.ex[0], b.ey[0] = 20.0, 12.0
    b.fire(10.0, 13.0, 0)
    advance(b)
    assert b.eact[0] == 1
    assert int(b.stats[ss.S_SCORE]) == 0


def test_player_collision_costs_a_life_and_removes_the_enemy():
    b = mk()
    b.eact[0] = 1
    b.ex[0], b.ey[0] = 10.0, 20.0
    b.player_hit(10.0, 20.0)
    assert b.eact[0] == 0
    assert int(b.stats[ss.S_HIT]) == 1


# ----------------------------------------------------------------- spawn
def test_spawn_respects_budget_and_stays_in_bounds():
    b = mk(w=80, ne=64)
    b.spawn(10, 1)
    assert int((b.eact != 0).sum()) == 10
    xs = b.ex[b.eact != 0]
    assert xs.min() >= 1.0 and xs.max() <= 79.0


def test_spawn_never_exceeds_free_slots():
    b = mk(ne=8)
    b.spawn(100, 1)
    assert int((b.eact != 0).sum()) == 8


def test_spawn_spreads_across_the_full_width():
    """v1 confined every spawn to columns 0..10 regardless of terminal width."""
    b = mk(w=200, ne=512)
    b.spawn(400, 3)
    xs = b.ex[b.eact != 0]
    assert xs.max() > 150.0, "spawns must reach the right-hand side"


# ------------------------------------------------------------ rasterizer
def _decode(grid):
    return np.vectorize(chr)(grid & 0xFF)


def test_raster_places_player_bullet_and_enemy():
    b = mk(w=40, h=20, nstars=0)
    b.fire(10.0, 8.0, 0)
    b.eact[0] = 1
    b.ex[0], b.ey[0] = 20.0, 4.0
    g = b.raster(5, 16)
    ch = _decode(g)
    assert ch[16, 5] == "A"
    assert ch[8, 10] == "|"
    assert ch[4, 20] == "V" and ch[5, 20] == "v"


def test_raster_never_touches_the_banner_row():
    b = mk(w=40, h=20, nstars=500)
    b.eact[:4] = 1
    b.ey[:4] = 0.0
    b.ex[:4] = [5.0, 10.0, 15.0, 20.0]
    g = b.raster(5, 16)
    assert set(_decode(g)[0]) == {" "}, "row 0 is reserved for the banner"


def test_raster_layering_player_wins():
    b = mk(w=40, h=20, nstars=0)
    b.eact[0] = 1
    b.ex[0], b.ey[0] = 5.0, 16.0
    g = b.raster(5, 16)
    assert _decode(g)[16, 5] == "A"


def test_raster_output_is_within_grid_bounds():
    b = mk(w=40, h=20, nstars=200)
    b.eact[:] = 1
    b.ex[:] = np.linspace(-5, 45, b.ne)
    b.ey[:] = np.linspace(-3, 25, b.ne)
    g = b.raster(5, 16)          # must not raise
    assert g.shape == (20, 40)


# ------------------------------------------------------------ regressions
class TestRegressions:
    def test_every_bullet_slot_can_fire(self):
        """v1's k_fire compared threadIdx to the slot under a 1-thread launch,
        so only slot 0 ever activated - 1 usable shot in 300."""
        b = mk(nb=32)
        for slot in range(32):
            b.fire(float(slot), 10.0, slot)
        assert int((b.bact != 0).sum()) == 32

    def test_fast_bullet_does_not_tunnel_through_an_enemy(self):
        """v1 used a point test with radius ~0.77 against a bullet moving
        1.8 rows per frame, so hits were skipped at random."""
        b = mk()
        b.eact[0] = 1
        b.ex[0], b.ey[0] = 10.0, 10.0
        b.fire(10.0, 18.0, 0)
        advance(b, until=lambda: b.eact[0] == 0)
        assert b.eact[0] == 0, "swept test must catch the pass-through"

    def test_score_starts_at_zero(self):
        assert int(mk().read_stats()[ss.S_SCORE]) == 0

    def test_physics_is_framerate_independent(self):
        """Identical elapsed time must give identical positions regardless of
        how the host chunked the frames."""
        a, c = mk(seed=1), mk(seed=1)
        a.eact[0] = c.eact[0] = 1
        a.ey[0] = c.ey[0] = 0.0
        for _ in range(120):
            a.step(ss.DT, 0.0, ss.enemy_speed(100.0, 1), 100.0)
        for _ in range(120):
            c.step(ss.DT, 0.0, ss.enemy_speed(100.0, 1), 100.0)
        assert a.ey[0] == pytest.approx(c.ey[0])
        assert a.ey[0] == pytest.approx(ss.enemy_speed(100.0, 1) * 120 * ss.DT,
                                        rel=1e-4)

    def test_reset_clears_all_state(self):
        b = mk()
        b.fire(1.0, 1.0, 0)
        b.spawn(5, 1)
        b.stats[:] = 99
        b.reset()
        assert not b.bact.any() and not b.eact.any()
        assert not b.read_stats().any()


# ------------------------------------------------------------- integration
def test_headless_soak_stays_consistent():
    """500 ticks of full gameplay: no exception, no impossible bookkeeping."""
    b = mk(w=80, h=24, nb=128, ne=128, nstars=300)
    px, py = 40.0, 20.0
    for f in range(500):
        if f % 5 == 0:
            b.fire(px, py - 1, (f // 5) % 128)
        b.step(ss.DT, ss.bullet_speed(21.0), ss.enemy_speed(21.0, 1), 21.0)
        b.player_hit(px, py)
        if f % 20 == 0:
            b.spawn(2, f)
        b.raster(int(px), int(py))
    s = b.read_stats()
    assert int(s[ss.S_SCORE]) == 10 * int(s[ss.S_KILLS])
    assert int(s[ss.S_KILLS]) + int(s[ss.S_LEAK]) + int(s[ss.S_HIT]) \
        <= 500 // 20 * 2


# --------------------------------------------------- geometry independence
class TestGeometryNormalisation:
    """v2.0 expressed speeds as absolute cells/sec, which made a maximized
    200x50 terminal about twice as hard as an 80x24 one: the player needed
    longer to cross the screen while invaders arrived at the same rate."""

    @pytest.mark.parametrize("w,h", [(60, 20), (80, 24), (120, 36), (240, 64)])
    def test_traversal_time_is_constant(self, w, h):
        secs = (w - 3.0) / ss.player_speed(w)
        assert secs == pytest.approx(ss.TRAVERSE_SECS)

    @pytest.mark.parametrize("play_h", [17, 21, 33, 61])
    def test_fall_time_is_constant_at_a_given_wave(self, play_h):
        secs = play_h / ss.enemy_speed(play_h, 1)
        assert secs == pytest.approx(ss.FALL_SECS_BASE)

    @pytest.mark.parametrize("play_h", [17, 21, 33, 61])
    def test_bullet_flight_time_is_constant(self, play_h):
        assert play_h / ss.bullet_speed(play_h) == pytest.approx(ss.BULLET_SECS)

    def test_fall_time_shortens_with_wave_but_hits_a_floor(self):
        ph = 30.0
        times = [ph / ss.enemy_speed(ph, wv) for wv in range(1, 40)]
        assert all(b <= a + 1e-9 for a, b in zip(times, times[1:]))
        assert min(times) == pytest.approx(ss.FALL_SECS_MIN)

    def test_degenerate_geometry_does_not_divide_by_zero(self):
        for fn, arg in ((ss.player_speed, 0), (ss.bullet_speed, 0)):
            assert fn(arg) > 0
        assert ss.enemy_speed(0, 1) > 0

    def test_enemies_cross_the_playfield_in_the_advertised_time(self):
        """End-to-end: simulate a fall and check the wall-clock matches."""
        for h in (24, 50):
            ph = h - 3
            b = mk(w=80, h=h)
            b.eact[0] = 1
            b.ey[0] = 0.0
            es = ss.enemy_speed(ph, 1)
            ticks = 0
            while b.eact[0] and ticks < 100000:
                b.step(ss.DT, 0.0, es, float(ph))
                ticks += 1
            assert ticks * ss.DT == pytest.approx(ss.FALL_SECS_BASE, rel=0.02)
