"""Tests for audio_component.render_scale_player.

The module imports `streamlit` at load time and calls `st.iframe` (migrated
from the deprecated `streamlit.components.v1.html`). conftest.py installs a
stub exposing `st.iframe` so collection works without the real Streamlit
installed. When streamlit IS installed (as in the app's runtime env), the
stub is skipped and the real `st.iframe` is used — we still verify the call
by monkeypatching.
"""
import json

import pytest

# conftest guarantees `import streamlit` will not crash.
from audio_component import render_scale_player, render_raga_player


@pytest.fixture
def captured_html(monkeypatch):
    """Capture the HTML string passed to st.iframe()."""
    calls = []

    def fake_iframe(html_str, **kwargs):
        calls.append(html_str)

    # audio_component does `import streamlit as st`, so `ac.st` IS the
    # streamlit module. Patch `iframe` directly on it to capture the call.
    import audio_component as ac
    monkeypatch.setattr(ac.st, "iframe", fake_iframe)
    return calls


class TestRenderScalePlayer:
    def test_returns_none_and_calls_html(self, captured_html):
        result = render_scale_player([0, 2, 3, 7, 9], label="test")
        assert result is None
        assert len(captured_html) == 1

    def test_semitones_embedded_as_json(self, captured_html):
        semitones = [0, 2, 3, 7, 9, 12]
        render_scale_player(semitones, label="mOhanam")
        html = captured_html[0]
        assert json.dumps(semitones) in html, "semitones must be JSON-embedded for the synth"

    def test_label_rendered_on_button(self, captured_html):
        render_scale_player([0, 5, 7], label="Hear scale")
        assert "Hear scale" in captured_html[0]

    def test_accent_color_used(self, captured_html):
        """#b5541f is the app's accent color (AGENTS.md). Keep it consistent."""
        render_scale_player([0], label="x")
        assert "#b5541f" in captured_html[0]

    def test_unique_uid_per_call(self, captured_html):
        # Different semitone sets should produce different element IDs so
        # multiple players on one page don't collide.
        render_scale_player([0, 2], label="a")
        render_scale_player([0, 3], label="b")
        # Extract uid from each; they should differ.
        ids = [html.split('id="', 1)[1].split('"', 1)[0] for html in captured_html]
        assert ids[0] != ids[1]

    def test_default_tonic(self, captured_html):
        render_scale_player([0])
        # 261.63 (TONIC_HZ_DEFAULT) should appear in the rendered JS.
        assert "261.63" in captured_html[0]

    def test_custom_tonic(self, captured_html):
        render_scale_player([0], tonic_hz=440.0)
        assert "440" in captured_html[0]

    def test_height_kwarg(self, captured_html):
        # render_scale_player calls st.iframe(html, height=52)
        # We can't easily assert the kwarg via the html stub, but we can at
        # least confirm the call didn't error.
        render_scale_player([0, 2, 3])
        assert len(captured_html) == 1


class TestRenderRagaPlayer:
    """Tests for render_raga_player — plays arohana ascending then avarohana
    descending, with a gap between the two halves."""

    def test_calls_html_once(self, captured_html):
        render_raga_player([0, 2, 3], [10, 9, 7], label="test")
        assert len(captured_html) == 1

    def test_label_on_button(self, captured_html):
        render_raga_player([0, 2], [3, 0], label="Hear mOhanam (aro/avar)")
        assert "Hear mOhanam (aro/avar)" in captured_html[0]

    def test_accent_color(self, captured_html):
        render_raga_player([0, 2], [3, 0], label="x")
        assert "#b5541f" in captured_html[0]

    def test_full_sequence_embedded(self, captured_html):
        # up = arohana + [12], down = reversed(avarohana) + [0]
        aro = [0, 2, 3]
        avar = [3, 2, 0]
        render_raga_player(aro, avar, label="x")
        html = captured_html[0]
        import json
        # full_seq = [0,2,3,12] + [0,2,3,0]  (reversed avar = [0,2,3], then + [0])
        expected = [0, 2, 3, 12, 0, 2, 3, 0]
        assert json.dumps(expected) in html, "full aro+avar sequence must be embedded"

    def test_split_point_embedded(self, captured_html):
        # splitAt = len(arohana) + 1 (for the octave Sa)
        render_raga_player([0, 2, 3, 5, 7], [7, 5, 3, 2, 0], label="x")
        html = captured_html[0]
        # splitAt should be 6 (5 arohana notes + 1 octave Sa)
        assert "const splitAt = 6" in html

    def test_unique_uid_per_call(self, captured_html):
        render_raga_player([0, 2], [2, 0], label="a")
        render_raga_player([0, 3], [3, 0], label="b")
        ids = [html.split('id="', 1)[1].split('"', 1)[0] for html in captured_html]
        assert ids[0] != ids[1]

    def test_default_tonic(self, captured_html):
        render_raga_player([0], [0], label="x")
        assert "261.63" in captured_html[0]

    def test_custom_tonic(self, captured_html):
        render_raga_player([0], [0], tonic_hz=440.0, label="x")
        assert "440" in captured_html[0]

    def test_custom_gap(self, captured_html):
        render_raga_player([0, 2], [2, 0], gap_ms=500, label="x")
        assert "const gapMs = 500" in captured_html[0]

    def test_descending_is_reversed(self, captured_html):
        # avarohana is given in source order (high->low); playback should
        # reverse it so listener hears descent. Source avar = [10,7,3,0]
        # means "N3, P, G3, S" — descending. Reversed for playback: [0,3,7,10]
        render_raga_player([0, 2, 3, 5, 7, 9, 10], [10, 7, 3, 0], label="x")
        import json
        html = captured_html[0]
        # up = [0,2,3,5,7,9,10,12], down = reversed([10,7,3,0]) + [0] = [0,3,7,10,0]
        expected = [0, 2, 3, 5, 7, 9, 10, 12, 0, 3, 7, 10, 0]
        assert json.dumps(expected) in html
