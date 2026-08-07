"""Smoke: app boots, sidebar metrics render, all six tabs are clickable."""
from playwright.sync_api import Page

from conftest import tab_locator

TABS = ["🔍 Explore", "🌳 Dendrogram", "🎛️ Cluster Lab",
        "🎯 Similarity Finder", "⚖️ Compare", "📚 Learn"]


def test_sidebar_shows_raga_counts(page: Page):
    # 889 is the pinned row count after the <3-swaras filter (see AGENTS.md).
    # st.metric renders the value as a large number element separate from label.
    page.get_by_text("Ragas with usable note data", exact=True).wait_for(state="visible")
    # The 889 value lives next to that label; assert the digits appear.
    assert page.get_by_text("889", exact=True).first.is_visible()


def test_all_tabs_present_and_clickable(page: Page):
    for label in TABS:
        tab = tab_locator(page, label)
        tab.wait_for(state="visible")
        assert tab.is_visible()


def test_no_exception_on_load(page: Page):
    # Streamlit wraps uncaught app errors in [data-testid="stException"].
    # A clean load has none.
    assert page.locator('[data-testid="stException"]').count() == 0


def test_each_tab_renders_without_error(page: Page):
    # Clicking each tab forces a re-run; assert no error container surfaces.
    for label in TABS:
        tab_locator(page, label).click()
        # Each tab has a header (st.header) with a distinctive word.
        # Give the re-run a moment, then check for exceptions.
        page.wait_for_timeout(500)
        assert page.locator('[data-testid="stException"]').count() == 0, (
            f"tab {label!r} raised an exception"
        )
