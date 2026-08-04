# 🎼 Carnatic Raga Explorer & Clustering Lab

A dual-purpose interactive learning tool — explore Carnatic rāga theory *and*
learn hierarchical clustering / distance-metric concepts, using **889 real
rāgas** scraped from [karnatik.com](https://www.karnatik.com/ragass.shtml) as
the dataset.

Built with **Streamlit** + **scipy** + **Plotly** + **Web Audio API**. No
database, no API keys, no audio files — everything is synthesized in-browser.

---

## 🚀 Quick Start

```bash
# 1. Clone
git clone <your-fork-url>
cd ragas

# 2. (Recommended) Create a virtual environment
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Launch the app
streamlit run app.py
```

Streamlit prints a local URL (usually `http://localhost:8501`) — open it in
your browser. That's it; no env vars or external services required.

### Requirements

- Python 3.9+
- See [`requirements.txt`](requirements.txt): `streamlit`, `pandas`, `numpy`,
  `scipy`, `plotly`

---

## 🧭 What's Inside

| File | Purpose |
|---|---|
| [`app.py`](app.py) | Main Streamlit app — 6 tabs (see below) |
| [`raga_utils.py`](raga_utils.py) | Parsing / vectorization / clustering logic, re-derived from the raw CSV at startup (cached) |
| [`audio_component.py`](audio_component.py) | Web Audio API synth, embedded via `st.components.v1.html`, for the "hear the rāga" playback feature — plays the real arohana/avarohana contour, not a flat sorted scale |
| [`ragas_raw_scraped.csv`](ragas_raw_scraped.csv) | Seed data — 969 rows scraped directly from karnatik.com, before any cleaning |
| [`requirements.txt`](requirements.txt) | Python dependencies |
| [`tests/`](tests) | Pytest suite (66 tests) pinning every non-obvious invariant in `AGENTS.md` |

### Pre-generated static artifacts (not used at runtime)

| File | What it is |
|---|---|
| [`raga_clusters.html`](raga_clusters.html) | Standalone D3 interactive dendrogram (889 leaves, cluster coloring, search, tooltips) |
| [`raga_dendrogram_full.png`](raga_dendrogram_full.png) | Full matplotlib dendrogram (2187×6587) |
| [`note_count_distribution.png`](note_count_distribution.png) | Histogram of note-set sizes |
| [`top_melakarta_parents.png`](top_melakarta_parents.png) | Bar chart of most "generative" parent rāgas |
| [`cluster_summary_k20.json`](cluster_summary_k20.json) | Cluster membership + dominant note-sets at k=20 |
| [`raga_clustering_verification.ipynb`](raga_clustering_verification.ipynb) | Audit notebook reproducing the pipeline independently (source of truth for correctness checks) |

---

## 🗂️ The 6 Tabs

1. **🔍 Explore** — search/filter the rāga dataset, inspect any single rāga's
   note breakdown on a 12-tone keyboard-strip visual, and hear its real
   arohana/avarohana (ascending then descending form).
2. **🌳 Dendrogram** — an interactive hierarchical clustering tree (switch
   distance metric / linkage method live).
3. **🎛️ Cluster Lab** — the core data-science learning tool: adjust *k*
   (number of clusters), distance metric, and linkage method with sliders /
   dropdowns and watch cluster composition change in real time, with an
   explainer of what each parameter means.
4. **🎯 Similarity Finder** — pick any rāga, find its nearest neighbors by
   shared notes, and listen to each one's arohana/avarohana back to back.
5. **⚖️ Compare** — pick any two rāgas and see them on one combined
   keyboard strip (color-coded), with shared/unique note counts, a note
   breakdown, side-by-side arohana/avarohana playback, and the Jaccard
   distance between their note sets.
6. **📚 Learn** — a side-by-side explainer connecting Carnatic music theory
   (swaras, melakartas, arohana/avarohana) to the data-science concepts used
   to cluster them (feature vectors, distance metrics, linkage methods,
   cophenetic correlation).

---

## 📊 Data Pipeline (re-derived at app startup, cached)

1. **Parse** `aa_raw` / `av_raw` swara strings into tokens
   (`S`, `R1`/`R2`/`R3`, `G1`/`G2`/`G3`, `M1`/`M2`, `P`, `D1`/`D2`/`D3`,
   `N1`/`N2`/`N3`).
2. **Map** each swara onto one of 12 semitones (R1/G1, R2/G2, R3/G3 and
   D1/N1, D2/N2, D3/N3 share slots, per standard melakarta theory).
3. **Build** a 12-dim binary vector per rāga = its combined note set
   (arohana ∪ avarohana).
4. **Cluster** with `scipy.cluster.hierarchy.linkage` — metric and method are
   both adjustable live in the app.

**889 of 969** raw scraped entries have usable note data (~80 stub entries on
the source site have no arohana/avarohana listed at all).

---

## ⚠️ Known Limitations

- **Unordered note set.** Clustering uses the *combined* note set, not melodic
  sequence — two rāgas with the same notes but different vakra (zigzag)
  movement will cluster identically. This is a deliberate simplification, not
  a bug; see the **Learn** tab for the rationale.
- **Homonym rāgas.** A few rāga names on the source site are homonyms for
  genuinely different rāgas (different parent mēlas). These are kept as
  separate rows with a `(2)` / `(3)` suffix.
- **Sine-tone playback.** Audio is a simple 12-tone equal-temperament sine
  approximation — not authentic Carnatic gamaka / microtonal ornamentation.
- **Semitones 4 and 11 are intentionally unused.** The 16 Carnatic
  swarasthanas map onto only 10 of the 12 semitone slots (shared slots per
  melakarta theory). A "missing" semitone 4 or 11 is correct, not a bug.

---

## 🛠️ For Developers

- **Run the test suite** (66 tests, covers `raga_utils.py` + `audio_component.py`):
  ```bash
  pip install -r requirements.txt   # includes pytest
  pytest                             # or: python -m pytest tests/
  pytest tests/test_raga_utils.py -k ward   # single file / keyword
  ```
  The suite pins down every non-obvious invariant documented in
  [`AGENTS.md`](AGENTS.md): unused semitones 4/11, the Ward→Euclidean guard,
  the cosine-NaN guard, the 969→889 row filter, homonym suffixing, the
  arohana/avarohana sequence preservation, and musical sanity checks
  (shankarābharaṇam = major scale, mōhanam = major pentatonic).
- **No lint or CI** — this is a standalone learning tool. The
  [`raga_clustering_verification.ipynb`](raga_clustering_verification.ipynb)
  notebook is the secondary correctness check.
- **Comments are heavy and explanatory by design.** Don't strip them when
  editing.
- **Accent color:** orange `#b5541f` is used consistently across Plotly
  charts, the keyboard-strip visual, and the audio play button. The Compare
  tab uses blue `#2f6f9e` for the second rāga to distinguish it.
- See [`AGENTS.md`](AGENTS.md) for the full set of gotchas an automated
  editor should know before touching this codebase.

---

## 📜 License

GPL-3.0. See [`LICENSE`](LICENSE).

## 🙏 Acknowledgements

- Rāga data sourced from [karnatik.com](https://www.karnatik.com/ragass.shtml).
- Built with [Streamlit](https://streamlit.io/), [scipy](https://scipy.org/),
  [Plotly](https://plotly.com/), and the [Web Audio API](https://developer.mozilla.org/en-US/docs/Web/API/Web_Audio_API).
