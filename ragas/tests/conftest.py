"""Pytest configuration: make the app directory importable without Streamlit installed.

`app.py` and `audio_component.py` both import Streamlit at module load time,
which would crash collection on a machine without the app's runtime deps. We
don't import those modules from the test suite directly — the raga_utils
tests only need numpy/pandas/scipy, and the audio_component test monkeypatches
a fake `streamlit.iframe` before import.
"""
import sys
import types

# Provide a minimal stub for `streamlit` so `audio_component` can be imported
# in environments where streamlit is not installed. The real tests that need
# streamlit install it; this just keeps collection from hard-failing.
if "streamlit" not in sys.modules:
    st_stub = types.ModuleType("streamlit")
    components_stub = types.ModuleType("streamlit.components")
    v1_stub = types.ModuleType("streamlit.components.v1")

    def _noop(*args, **kwargs):
        return None

    # audio_component uses `st.iframe(html, height=...)` (migrated from the
    # deprecated `streamlit.components.v1.html`). Expose both so the module
    # imports cleanly regardless of which path older branches use.
    v1_stub.html = _noop
    st_stub.iframe = _noop
    components_stub.v1 = v1_stub
    st_stub.components = components_stub
    sys.modules["streamlit"] = st_stub
    sys.modules["streamlit.components"] = components_stub
    sys.modules["streamlit.components.v1"] = v1_stub
