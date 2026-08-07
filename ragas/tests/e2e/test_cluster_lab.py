"""Cluster Lab: parameter changes recompute metrics; Ward warning fires."""
import re

from playwright.sync_api import Page

from conftest import tab_locator, select_in_tab, set_slider, metric_value


def _open_lab(page: Page) -> None:
    tab_locator(page, "🎛️ Cluster Lab").click()
    page.get_by_text("Cluster Lab — experiment", exact=False).wait_for(state="visible")


def test_ward_with_jaccard_triggers_warning(page: Page):
    _open_lab(page)
    # Default metric is jaccard; switching linkage to ward must auto-switch
    # the metric to euclidean and surface an st.warning.
    select_in_tab(page, "Linkage method", "ward")
    page.get_by_text(
        re.compile(r"auto-switched metric to 'euclidean'"), exact=False
    ).wait_for(state="visible", timeout=20_000)


def test_lowering_k_increases_largest_cluster(page: Page):
    _open_lab(page)
    # Defaults are average linkage + jaccard + k=20 (app.py index=0 for both).
    # NOTE: do NOT touch the selectboxes here — a preceding option-click traps
    # focus and prevents the following slider's keyboard from registering.
    page.get_by_text("Largest cluster", exact=True).wait_for(state="visible")
    big_at_20 = int(metric_value(page, "Largest cluster"))
    # Move the k slider to 5. Fewer clusters ⇒ the largest cluster grows.
    set_slider(page, "Number of clusters (k)", 5)
    # Poll the metric until it differs from the k=20 baseline (re-run latency).
    import time as _t
    t0 = _t.time()
    while _t.time() - t0 < 15:
        big_at_5 = int(metric_value(page, "Largest cluster"))
        if big_at_5 > big_at_20:
            break
        page.wait_for_timeout(500)
    big_at_5 = int(metric_value(page, "Largest cluster"))
    assert big_at_5 > big_at_20, (
        f"largest cluster at k=5 ({big_at_5}) should exceed k=20 ({big_at_20})"
    )