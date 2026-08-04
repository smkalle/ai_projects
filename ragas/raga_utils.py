"""
raga_utils.py
Shared data loading, swara-theory mapping, and clustering utilities for the
Carnatic Raga Explorer Streamlit app. Re-derives the full pipeline from the
raw scraped CSV, so the app is self-contained and auditable (same philosophy
as the verification notebook).
"""
import re
import json
from collections import defaultdict, Counter

import numpy as np
import pandas as pd
from scipy.cluster.hierarchy import linkage, fcluster, cophenet, dendrogram
from scipy.spatial.distance import pdist

# ---------------------------------------------------------------------------
# Carnatic swara theory
# ---------------------------------------------------------------------------

SWARA_TO_SEMITONE = {
    'S': 0,
    'R1': 1, 'G1': 1,
    'R2': 2, 'G2': 2,
    'R3': 3, 'G3': 3,
    'M1': 5,
    'M2': 6,
    'P': 7,
    'D1': 8, 'N1': 8,
    'D2': 9, 'N2': 9,
    'D3': 10, 'N3': 10,
}

SEMITONE_LABEL = {
    0: 'S', 1: 'R1/G1', 2: 'R2/G2', 3: 'R3/G3', 5: 'M1', 6: 'M2',
    7: 'P', 8: 'D1/N1', 9: 'D2/N2', 10: 'D3/N3',
}

# Frequency ratios (just intonation-ish, but we use 12-TET semitones for playback
# simplicity) relative to a Sa (tonic) of 261.63 Hz (middle C) by default.
TONIC_HZ_DEFAULT = 261.63

DISTANCE_METRICS = ["jaccard", "hamming", "cosine", "euclidean"]
LINKAGE_METHODS = ["average", "complete", "single", "ward"]


def semitone_to_freq(semitone, tonic_hz=TONIC_HZ_DEFAULT):
    """12-tone equal temperament frequency for a semitone offset from tonic."""
    return tonic_hz * (2 ** (semitone / 12))


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def parse_swara_string(s):
    if not isinstance(s, str) or not s.strip():
        return []
    tokens = s.replace("M1'", "M2").replace("M2'", "M2").split()
    cleaned = []
    for t in tokens:
        t = t.strip(",.;")
        if re.match(r'^[SRGMPDN]\d?$', t):
            cleaned.append(t)
    return cleaned


def tokens_to_semitone_set(tokens):
    return {SWARA_TO_SEMITONE[t] for t in tokens if t in SWARA_TO_SEMITONE}


def tokens_to_semitone_sequence(tokens):
    """Map tokens to semitone offsets *in order*, preserving the melodic
    contour of an arohana/avarohana. Unlike tokens_to_semitone_set, this does
    NOT collapse shared slots (R2 and G2 both map to semitone 2 — both are
    kept, since the musician's intent is two distinct swara names even if
    they land on the same key) and does NOT sort. Unknown tokens are dropped.

    Example: ['S','R2','G3','M1','P','D2','N3','S'] -> [0,2,3,5,7,9,10,0]
    """
    return [SWARA_TO_SEMITONE[t] for t in tokens if t in SWARA_TO_SEMITONE]


def vector_from_set(sset, dim=12):
    return [1 if i in sset else 0 for i in range(dim)]


# ---------------------------------------------------------------------------
# Full pipeline: CSV -> vectorized DataFrame
# ---------------------------------------------------------------------------

def build_raga_dataframe(csv_path):
    """Reproduce the full parse -> vectorize pipeline from the raw scraped CSV."""
    df_raw = pd.read_csv(csv_path, keep_default_na=False)

    records = []
    seen_names = defaultdict(int)

    for _, e in df_raw.iterrows():
        aa_tokens = parse_swara_string(e['aa_raw'])
        av_tokens = parse_swara_string(e['av_raw'])
        if len(aa_tokens) < 3 or len(av_tokens) < 3:
            continue

        aa_set = tokens_to_semitone_set(aa_tokens)
        av_set = tokens_to_semitone_set(av_tokens)
        combined_set = aa_set | av_set
        if len(combined_set) < 3:
            continue

        base_name = e['name_raw']
        seen_names[base_name] += 1
        disp_name = base_name if seen_names[base_name] == 1 else f"{base_name} ({seen_names[base_name]})"

        mela_num, mela_names = None, []
        mm = re.findall(r'(\d+)\s+([a-zA-Z][a-zA-Z\s]*?)\s*(?:mEla|mela|janya)', str(e['mela_raw']))
        if mm:
            mela_num = int(mm[0][0])
            mela_names = [x[1].strip() for x in mm]
        is_melakarta = bool(re.search(r'mEla|mela\b', str(e['mela_raw']), re.IGNORECASE)) and \
                       not re.search(r'janya', str(e['mela_raw']), re.IGNORECASE)

        records.append({
            'name': disp_name,
            'base_name': base_name,
            'letter': e['letter'],
            'mela_num': mela_num,
            'mela_name': mela_names[0] if mela_names else None,
            'is_melakarta': is_melakarta,
            'aa_raw': e['aa_raw'],
            'av_raw': e['av_raw'],
            'aa_tokens': aa_tokens,
            'av_tokens': av_tokens,
            'combined_set': tuple(sorted(combined_set)),
            'note_count': len(combined_set),
            'vector': vector_from_set(combined_set),
        })

    df = pd.DataFrame(records)
    return df, df_raw


# ---------------------------------------------------------------------------
# Clustering
# ---------------------------------------------------------------------------

def compute_linkage(vectors, metric="jaccard", method="average"):
    """
    Compute pairwise distance + linkage. Ward requires euclidean; guard against
    invalid combos so the UI can't silently produce nonsense.
    """
    if method == "ward" and metric != "euclidean":
        metric = "euclidean"  # scipy enforces this; we auto-correct and surface a note in the UI
    dist_condensed = pdist(vectors, metric=metric)
    # pdist can produce nan for degenerate all-zero vs all-zero comparisons under
    # cosine distance; guard by replacing nan with max observed distance
    if np.isnan(dist_condensed).any():
        max_valid = np.nanmax(dist_condensed) if not np.all(np.isnan(dist_condensed)) else 1.0
        dist_condensed = np.nan_to_num(dist_condensed, nan=max_valid)
    Z = linkage(dist_condensed, method=method)
    coph_corr, _ = cophenet(Z, dist_condensed)
    return Z, dist_condensed, coph_corr, metric


def cluster_at_k(Z, k):
    return fcluster(Z, k, criterion="maxclust")


def nearest_neighbors(df, vectors, target_idx, metric="jaccard", top_n=8):
    """Return the top_n closest ragas to df.iloc[target_idx] by the given metric."""
    from scipy.spatial.distance import cdist
    target_vec = vectors[target_idx].reshape(1, -1)
    dists = cdist(target_vec, vectors, metric=metric)[0]
    order = np.argsort(dists)
    order = [i for i in order if i != target_idx][:top_n]
    return order, dists[order]
