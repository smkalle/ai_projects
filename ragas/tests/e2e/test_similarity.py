"""Similarity Finder: neighbor count tracks the top_n slider."""
from playwright.sync_api import Page

from conftest import tab_locator, set_slider


def _open_similar(page: Page) -> None:
    tab_locator(page, "🎯 Similarity Finder").click()
    page.get_by_text("Similarity Finder", exact=False).first.wait_for(state="visible")


def _neighbor_count(page: Page) -> int:
    """Count neighbor cards via the 'distance = X.XXX' marker.

    Each neighbor renders "**name** · distance = d.ddd" in one st.markdown.
    The old container-border testid does not exist in this Streamlit version,
    but the 'distance =' text is unique to the neighbor cards in this tab.
    """
    panel = page.get_by_role("tabpanel").filter(visible=True)
    return panel.get_by_text("distance =", exact=False).count()


def test_neighbor_count_matches_slider(page: Page):
    _open_similar(page)
    page.get_by_text("Nearest neighbors", exact=True).wait_for(state="visible")
    # Default top_n=6.
    assert _neighbor_count(page) == 6
    # Bump top_n slider to 10 (min=3, so Home→3 + 7 ArrowRight).
    set_slider(page, "How many neighbors?", 10)
    # Poll until the neighbor list grows to 10 (re-run latency).
    import time as _t
    t0 = _t.time()
    while _t.time() - t0 < 15:
        if _neighbor_count(page) == 10:
            break
        page.wait_for_timeout(500)
    assert _neighbor_count(page) == 10, "neighbor count did not follow slider to 10"