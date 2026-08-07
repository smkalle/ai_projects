"""Explore tab: search, mela filter, single-raga inspect + keyboard strip + audio iframe."""
from playwright.sync_api import Page

from conftest import tab_locator, set_text_input, set_number_input


def _open_explore(page: Page) -> None:
    tab_locator(page, "🔍 Explore").click()
    page.get_by_text("Explore the Raga Dataset", exact=True).wait_for(state="visible")


def _expect_caption(page: Page, count: int) -> None:
    """Wait (up to 15s) for the 'Showing N of 889 ragas' caption to render.

    Using wait_for on the exact string is robust against re-run latency — a
    fixed sleep read the stale caption too early in CI. mohan=7 and
    mela=28→108 are verified counts from raga_utils.
    """
    panel = page.get_by_role("tabpanel").filter(visible=True)
    panel.get_by_text(f"Showing {count} of 889 ragas", exact=True).wait_for(
        state="visible", timeout=15_000
    )


def test_search_mohan_filters_table(page: Page):
    _open_explore(page)
    set_text_input(page, "Search by name", "mohan")
    _expect_caption(page, 7)


def test_mela_filter_28_restricts_rows(page: Page):
    _open_explore(page)
    set_text_input(page, "Search by name", "")  # clear any search
    set_number_input(page, "Parent mēla # (0 = any)", 28)
    _expect_caption(page, 108)


def test_filters_reset_to_full_dataset(page: Page):
    _open_explore(page)
    set_text_input(page, "Search by name", "mohan")
    _expect_caption(page, 7)
    # Reset both filters to their no-op values; dataset returns to 889.
    set_text_input(page, "Search by name", "")
    set_number_input(page, "Parent mēla # (0 = any)", 0)
    _expect_caption(page, 889)


def test_single_raga_inspect_renders_keyboard_strip(page: Page):
    _open_explore(page)
    set_text_input(page, "Search by name", "")
    set_number_input(page, "Parent mēla # (0 = any)", 0)
    page.get_by_text("Inspect a single raga", exact=True).wait_for(state="visible")
    panel = page.get_by_role("tabpanel").filter(visible=True)
    panel.locator(".plot-container").first.wait_for(state="visible", timeout=20_000)
    assert panel.locator(".plot-container").count() >= 1


def test_audio_component_embeds_in_iframe(page: Page):
    """render_raga_player injects HTML via st.components.v1.html → an <iframe>.
    The synth math is unit-tested; here we assert the embed renders at all.
    Inspecting a default raga should produce ≥ one audio iframe.
    """
    _open_explore(page)
    set_text_input(page, "Search by name", "")
    set_number_input(page, "Parent mēla # (0 = any)", 0)
    page.get_by_text("Inspect a single raga", exact=True).wait_for(state="visible")
    panel = page.get_by_role("tabpanel").filter(visible=True)
    panel.locator("iframe").first.wait_for(state="visible", timeout=15_000)
    assert panel.locator("iframe").count() >= 1