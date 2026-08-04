# AGENTS.md — Carnatic Raga Explorer & Clustering Lab

Standalone Streamlit app. Not part of any workspace-level build — this
directory is untracked in git and has no lint or CI of its own. It does have
a pytest suite (see below).

## Run

```bash
pip install -r requirements.txt
streamlit run app.py
```

No env vars, no external services, no database. The only runtime data file
is `ragas_raw_scraped.csv` (71 KB, committed alongside the app).

## Test

```bash
pytest                      # 66 tests, runs in ~2s
pytest tests/test_raga_utils.py -k ward   # single file / keyword
```

The suite (`tests/`) pins down every AGENTS.md invariant: unused semitones
4/11, Ward→Euclidean guard, cosine-NaN guard, 969→889 row filter, homonym
suffixing, arohana/avarohana sequence preservation, and musical sanity checks
(shankarābharaṇam = major scale, mōhanam = major pentatonic). `conftest.py`
stubs `streamlit` so `audio_component` tests collect without the runtime deps
installed.

## Architecture

- `app.py` — the whole app. 6 tabs, single file. Imports the two modules
  below and runs top-to-bottom (no router, no callbacks).
- `raga_utils.py` — the data pipeline + clustering math. `build_raga_dataframe()`
  re-parses the raw CSV into a vectorized DataFrame at startup; results are
  cached via `@st.cache_data` in `app.py`. Also holds `SWARA_TO_SEMITONE`,
  `SEMITONE_LABEL`, the metric/method lists, `compute_linkage` /
  `cluster_at_k` / `nearest_neighbors`, and `tokens_to_semitone_sequence`
  (preserves arohana/avarohana contour order for playback, unlike the
  set-based helpers which collapse and sort).
- `audio_component.py` — two renderers, both Web Audio API sine synths
  embedded via `st.components.v1.html`, no audio files:
  - `render_scale_player()` — plays a flat semitone list (kept for tests
    and backward compat; no longer used by `app.py`).
  - `render_raga_player()` — plays arohana ascending + octave Sa, pauses,
    then avarohana descending + tonic Sa. Used by all three playback sites
    in `app.py` (Explore, Similarity Finder, Compare).

Everything else in the directory is **not used by the app at runtime**:
- `raga_clustering_verification.ipynb` — audit notebook reproducing the
  pipeline independently (treat as the source of truth for correctness checks).
- `raga_clusters.html`, `raga_dendrogram_full.png`, `top_melakarta_parents.png`,
  `note_count_distribution.png`, `cluster_summary_k20.json` — pre-generated
  static artifacts from the original analysis run.
- `design.txt` — narrative build log, not authoritative.

## Gotchas an agent would miss

- **Semitones 4 and 11 are intentionally unused.** `SWARA_TO_SEMITONE` maps
  the 16 Carnatic swarasthanas onto only 10 of the 12 slots (R1/G1, R2/G2,
  R3/G3, D1/N1, D2/N2, D3/N3 share slots per melakarta theory). A "missing"
  semitone 4 or 11 is correct, not a bug.
- **Ward linkage silently forces Euclidean distance.** `compute_linkage`
  auto-corrects `method="ward"` to `metric="euclidean"` (scipy requirement)
  and returns the metric actually used; `app.py` surfaces a warning. Don't
  "fix" the mismatch by removing the guard.
- **Clustering uses the unordered note set**, not melodic sequence —
  arohana/avarohana are merged into one combined set. This is a known
  limitation documented in the README, not something to "upgrade" without
  intent.
- **Cosine distance can produce NaNs** for degenerate all-zero vector pairs;
  `compute_linkage` replaces them with the max valid distance. Keep this guard.
- **Raw CSV has 969 entries; app uses 889.** Entries with <3 parsed swaras in
  either direction are dropped in `build_raga_dataframe`. The sidebar metric
  reflects this split — don't reconcile the two numbers.
- **Raga name disambiguation:** homonym ragas get a `(2)`/`(3)` suffix in
  `disp_name` (counted per `base_name`), so names are not guaranteed unique
  as raw strings — match on the full `name` column, not `base_name`.

## Conventions

- Comments in the code are heavy and explanatory by design (this is a
  learning tool). Match that style when editing — don't strip them.
- The orange `#b5541f` is the app's accent color across Plotly charts, the
  keyboard-strip visual, and the audio play button. The Compare tab uses
  blue `#2f6f9e` for the second rāga — keep that pairing consistent.
