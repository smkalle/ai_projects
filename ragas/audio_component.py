"""
audio_component.py
Renders a small Web Audio API synth (via st.iframe, which embeds raw HTML
in an iframe) that plays a sequence of semitone offsets as a simple sine-tone
scale — used for the "hear the raga" feature. No external audio files;
synthesized in-browser.

Note: this used to use `streamlit.components.v1.html`, deprecated and slated
for removal after 2026-06-01. `st.iframe` accepts a raw HTML string as its
`src` and embeds it in an iframe the same way — a drop-in replacement here.
"""
import streamlit as st
import json


def render_scale_player(semitones, tonic_hz=261.63, note_ms=450, label="Play scale"):
    """
    semitones: ordered list of semitone offsets from tonic (e.g. arohana order)
    Renders a self-contained button + Web Audio synth.
    """
    semitones_json = json.dumps(semitones)
    # unique-ish id so multiple players on one page don't collide
    uid = f"player_{abs(hash((tuple(semitones), label))) % 10_000_000}"

    html = f"""
    <div style="font-family: -apple-system, sans-serif;">
      <button id="{uid}_btn" style="
          background:#b5541f; color:white; border:none; padding:10px 18px;
          border-radius:7px; font-size:14px; cursor:pointer; font-weight:600;">
        ▶ {label}
      </button>
      <span id="{uid}_status" style="margin-left:10px; color:#8a7f76; font-size:12.5px;"></span>
    </div>
    <script>
    (function() {{
        const semitones = {semitones_json};
        const tonicHz = {tonic_hz};
        const noteMs = {note_ms};
        let audioCtx = null;

        function freqFor(semi) {{
            return tonicHz * Math.pow(2, semi / 12);
        }}

        function playTone(ctx, freq, startTime, duration) {{
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();
            osc.type = 'sine';
            osc.frequency.setValueAtTime(freq, startTime);
            gain.gain.setValueAtTime(0.0001, startTime);
            gain.gain.exponentialRampToValueAtTime(0.28, startTime + 0.03);
            gain.gain.exponentialRampToValueAtTime(0.0001, startTime + duration * 0.95);
            osc.connect(gain);
            gain.connect(ctx.destination);
            osc.start(startTime);
            osc.stop(startTime + duration);
        }}

        document.getElementById("{uid}_btn").addEventListener("click", function() {{
            if (!audioCtx) {{
                audioCtx = new (window.AudioContext || window.webkitAudioContext)();
            }}
            if (audioCtx.state === 'suspended') {{ audioCtx.resume(); }}
            const status = document.getElementById("{uid}_status");
            status.textContent = "playing…";
            const now = audioCtx.currentTime + 0.05;
            const gap = noteMs / 1000;
            semitones.forEach((semi, i) => {{
                playTone(audioCtx, freqFor(semi), now + i * gap, gap * 0.92);
            }});
            setTimeout(() => {{ status.textContent = ""; }}, semitones.length * noteMs + 200);
        }});
    }})();
    </script>
    """
    st.iframe(html, height=52)


def render_raga_player(arohana_semitones, avarohana_semitones,
                       tonic_hz=261.63, note_ms=450, gap_ms=250,
                       label="Hear raga (aro/avar)"):
    """Play a raga's actual melodic contour: ascending arohana then descending
    avarohana, with a short pause between the two halves.

    arohana_semitones: ordered semitone offsets for the ascent (e.g. [0,2,3,5,7,9,10])
    avarohana_semitones: ordered semitone offsets for the descent, in the order
                         the source notates them (we reverse for playback so the
                         listener hears down-then-to-tonic, matching musical practice)
    gap_ms: pause between the ascending and descending halves.

    The ascending half appends an octave Sa (12) so the ascent lands on the upper
    tonic; the descending half appends tonic Sa (0) so the descent resolves home.
    """
    up = list(arohana_semitones) + [12]
    down = list(reversed(avarohana_semitones)) + [0]
    full_seq = up + down  # played sequentially; the gap is baked into start times

    semitones_json = json.dumps(full_seq)
    # split point so the JS knows where to insert the gap (index into full_seq)
    split_at = len(up)
    uid = f"player_{abs(hash((tuple(full_seq), label))) % 10_000_000}"

    html = f"""
    <div style="font-family: -apple-system, sans-serif;">
      <button id="{uid}_btn" style="
          background:#b5541f; color:white; border:none; padding:10px 18px;
          border-radius:7px; font-size:14px; cursor:pointer; font-weight:600;">
        ▶ {label}
      </button>
      <span id="{uid}_status" style="margin-left:10px; color:#8a7f76; font-size:12.5px;"></span>
    </div>
    <script>
    (function() {{
        const semitones = {semitones_json};
        const splitAt = {split_at};
        const tonicHz = {tonic_hz};
        const noteMs = {note_ms};
        const gapMs = {gap_ms};
        let audioCtx = null;

        function freqFor(semi) {{
            return tonicHz * Math.pow(2, semi / 12);
        }}

        function playTone(ctx, freq, startTime, duration) {{
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();
            osc.type = 'sine';
            osc.frequency.setValueAtTime(freq, startTime);
            gain.gain.setValueAtTime(0.0001, startTime);
            gain.gain.exponentialRampToValueAtTime(0.28, startTime + 0.03);
            gain.gain.exponentialRampToValueAtTime(0.0001, startTime + duration * 0.95);
            osc.connect(gain);
            gain.connect(ctx.destination);
            osc.start(startTime);
            osc.stop(startTime + duration);
        }}

        document.getElementById("{uid}_btn").addEventListener("click", function() {{
            if (!audioCtx) {{
                audioCtx = new (window.AudioContext || window.webkitAudioContext)();
            }}
            if (audioCtx.state === 'suspended') {{ audioCtx.resume(); }}
            const status = document.getElementById("{uid}_status");
            status.textContent = "playing…";
            const now = audioCtx.currentTime + 0.05;
            const gap = noteMs / 1000;
            const midGap = gapMs / 1000;
            semitones.forEach((semi, i) => {{
                // insert the inter-half gap right before the first descending note
                const offset = (i < splitAt) ? i * gap : splitAt * gap + midGap + (i - splitAt) * gap;
                playTone(audioCtx, freqFor(semi), now + offset, gap * 0.92);
            }});
            setTimeout(() => {{ status.textContent = ""; }}, semitones.length * noteMs + gapMs + 200);
        }});
    }})();
    </script>
    """
    st.iframe(html, height=52)
