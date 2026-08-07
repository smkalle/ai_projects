"""E2E fixtures: boot the Streamlit app headless and drive it with Playwright.

Run with:  python3 -m pytest tests/e2e

This suite is excluded from the default `pytest` run via pytest.ini so the
fast unit suite stays ~5s. E2E needs Chromium installed (`python3 -m
playwright install chromium`, one-time ~150 MB) and a working `streamlit`.

Why a spawned subprocess (not streamlit-app-testing framework): the ragas
app imports `streamlit` at module top and uses `@st.cache_data` at import
time, which is the exact path the existing unit tests stub out. Running the
real app as a subprocess is the only way to exercise the full render path
including Plotly charts, audio components, and widget re-runs.
"""
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import Page, sync_playwright

# Repo root (tests/e2e/ -> ../../)
ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app.py"

# Use the same python3 that this pytest runs under so deps resolve.
PYTHON = sys.executable


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _wait_for_http(url: str, timeout: float = 60.0) -> None:
    """Poll until the app responds 200 (i.e. load_data() finished)."""
    deadline = time.time() + timeout
    last_err = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return
        except Exception as e:  # noqa: BLE001 — early-boot connection refused
            last_err = e
        time.sleep(0.5)
    raise RuntimeError(f"app did not come up at {url} within {timeout}s: {last_err}")


@pytest.fixture(scope="session")
def streamlit_url() -> str:
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    # Keep the spawned streamlit off our venv-discovery headaches: it must
    # use the same python3 that has the app deps installed.
    proc = subprocess.Popen(
        [
            PYTHON, "-m", "streamlit", "run", str(APP),
            "--server.headless", "true",
            "--server.port", str(port),
            "--server.address", "127.0.0.1",
            "--browser.gatherUsageStats", "false",
        ],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        _wait_for_http(url)
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture(scope="session")
def browser_context(streamlit_url):
    """One browser for the whole session; each test gets a fresh page."""
    with sync_playwright() as p:
        # Ensure chromium is installed (idempotent).
        subprocess.run(
            [PYTHON, "-m", "playwright", "install", "chromium"],
            check=False,  # already installed → exit 0; offline → ignore
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        browser = p.chromium.launch(headless=True)
        context = browser.new_context()
        try:
            yield context
        finally:
            context.close()
            browser.close()


@pytest.fixture
def page(browser_context, streamlit_url) -> Page:
    """Fresh page per test → fresh Streamlit session cache → test isolation.

    Streamlit re-runs the whole app script on every widget interaction, so
    after navigating we wait for the top-level status/spinner to clear and
    the main content to be present before yielding.
    """
    pg = browser_context.new_page()
    pg.goto(streamlit_url, wait_until="domcontentloaded")
    # The sidebar metric "Ragas with usable note data" renders after the
    # cached load_data() resolves — wait for it as a readiness signal.
    pg.get_by_text("Ragas with usable note data", exact=True).wait_for(
        state="visible", timeout=60_000
    )
    try:
        yield pg
    finally:
        pg.close()


def tab_locator(pg: Page, label: str):
    """A Streamlit tab button by its visible text (emoji + name).

    Streamlit tabs render as <button role="tab"> whose visible text is the
    full label string e.g. "🔍 Explore". Matching exact text is brittle if
    the emoji changes, so match on the trailing word.
    """
    return pg.get_by_role("tab", name=label, exact=True)


def active_tab_panel(pg: Page):
    """The currently-visible Streamlit tab panel (role=tabpanel, not hidden).

    Streamlit keeps every tab's widgets in the DOM (inactive ones hidden),
    so scoping to the visible tabpanel disambiguates labels like "Distance
    metric" that appear in 3 tabs.
    """
    return pg.get_by_role("tabpanel").filter(visible=True)


def select_in_tab(pg: Page, widget_label: str, option: str) -> None:
    """Open a selectbox (visible tab only) and pick an option by name."""
    pg.get_by_label(widget_label).filter(visible=True).click()
    pg.get_by_role("option", name=option, exact=True).click()


def set_text_input(pg: Page, label: str, value: str, commit_key: str = "Tab") -> None:
    """Type into a text_input and commit the value.

    Streamlit text_input does NOT re-run on keystrokes or Enter; it re-runs
    on blur. So type with real keystrokes (React ignores Playwright's
    synthetic `fill` because the events are not `isTrusted`), then blur
    via Tab. Value is replaced in-place via Ctrl+A + Backspace first.
    """
    inp = pg.get_by_label(label)
    inp.click()
    inp.press("Control+a")
    inp.press("Backspace")
    if value:
        inp.press_sequentially(value, delay=40)
    inp.press(commit_key)
    pg.wait_for_timeout(2000)


def set_number_input(pg: Page, label: str, value: int) -> None:
    """Type into a number_input and commit with Enter.

    Like text_input, `fill` is ignored by React (untrusted events), so we
    type real keystrokes. Number_input DOES re-run on Enter.
    """
    inp = pg.get_by_label(label)
    inp.click()
    inp.press("Control+a")
    inp.press("Backspace")
    inp.press_sequentially(str(value), delay=40)
    inp.press("Enter")
    pg.wait_for_timeout(2000)


def set_slider(pg: Page, aria_label: str, value: int) -> None:
    """Move a Streamlit slider to an exact value via keyboard.

    Streamlit sliders are NOT native <input type="range">; they are custom
    Base Web widgets exposing a div[role="slider"] with aria-valuenow/min/max.
    Scope to the VISIBLE tab panel first (hidden tabs' handles stay in the
    DOM and intercept focus if addressed globally).

    Caveats learned the hard way:
      - `Home` is a no-op on these handles (does not jump to aria-valuemin),
        so we read the current aria-valuenow and press exactly the delta.
      - A preceding selectbox interaction can trap focus on the selectbox,
        so callers must avoid an option-click immediately before this.
    Each ArrowRight/ArrowLeft press is a real keyboard event (React-trusted)
    and increments by 1. A short settle lets the debounced re-run finish.
    """
    panel = active_tab_panel(pg)
    h = panel.locator(f'[role="slider"][aria-label="{aria_label}"]').first
    h.scroll_into_view_if_needed()
    h.focus()
    pg.wait_for_timeout(200)
    cur = int(h.get_attribute("aria-valuenow") or "0")
    if value > cur:
        for _ in range(value - cur):
            h.press("ArrowRight")
    elif value < cur:
        for _ in range(cur - value):
            h.press("ArrowLeft")
    pg.wait_for_timeout(2500)


def metric_value(pg: Page, label: str) -> str:
    """Read an st.metric's value text, scoped to the visible tab panel.

    st.metric renders: <div><div data-testid="stMetricLabel">Label</div>
                       <div data-testid="stMetricValue">VALUE</div></div>
    """
    panel = active_tab_panel(pg)
    row = panel.locator('[data-testid="stMetricLabel"]', has_text=label).locator("..")
    return row.locator('[data-testid="stMetricValue"]').inner_text().strip()
