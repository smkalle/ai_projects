"""Compare tab: pick two ragas, assert shared/only/distance summary renders."""
from playwright.sync_api import Page

from conftest import tab_locator, metric_value


def _open_compare(page: Page) -> None:
    tab_locator(page, "⚖️ Compare").click()
    page.get_by_text("Compare Two Rāgas", exact=True).wait_for(state="visible")


def test_compare_renders_shared_only_metrics(page: Page):
    _open_compare(page)
    # Defaults: Rāga A = AbhEri, Rāga B = AbhOgi (app picks a distinct B).
    page.get_by_text("Shared notes", exact=True).wait_for(state="visible")
    shared = int(metric_value(page, "Shared notes"))
    only_a = int(metric_value(page, "Only in A"))
    only_b = int(metric_value(page, "Only in B"))
    # The three metrics partition the two note-sets, so they must be consistent.
    assert shared >= 0 and only_a >= 0 and only_b >= 0
    # Rāga A and B are different ragas → not all notes are shared.
    assert (only_a + only_b) > 0


def test_compare_distance_line_present(page: Page):
    _open_compare(page)
    # The "Jaccard distance" summary is bold markdown, which splits into two
    # matched nodes (<strong> + <p>); use .first to avoid a strict-mode error.
    page.get_by_text("Jaccard distance", exact=False).first.wait_for(
        state="visible", timeout=20_000
    )