"""Tests for raga_utils — the parsing, vectorization, and clustering math.

These tests pin down the non-obvious behaviors documented in AGENTS.md:
- Semitones 4 and 11 are intentionally unused.
- Ward linkage auto-corrects to Euclidean and reports the metric used.
- Cosine NaNs for all-zero pairs are replaced with the max valid distance.
- 969 raw entries -> 889 usable after the <3-swaras filter.
- Homonym ragas get a (2)/(3) suffix in `name`, keyed on `base_name`.
- M1' / M2' in the source CSV are normalized to M2 before tokenizing.
"""
import numpy as np
import pandas as pd
import pytest

from raga_utils import (
    SWARA_TO_SEMITONE,
    SEMITONE_LABEL,
    DISTANCE_METRICS,
    LINKAGE_METHODS,
    TONIC_HZ_DEFAULT,
    build_raga_dataframe,
    compute_linkage,
    cluster_at_k,
    nearest_neighbors,
    parse_swara_string,
    tokens_to_semitone_set,
    tokens_to_semitone_sequence,
    vector_from_set,
    semitone_to_freq,
)

CSV_PATH = "ragas_raw_scraped.csv"


@pytest.fixture(scope="module")
def built():
    """Build the dataframe once per module (the CSV parse is the slow step)."""
    return build_raga_dataframe(CSV_PATH)


@pytest.fixture(scope="module")
def vectors(built):
    df, _ = built
    return np.array(df["vector"].tolist(), dtype=float)


# ---------------------------------------------------------------------------
# Swara theory invariants
# ---------------------------------------------------------------------------

class TestSwaraTheory:
    def test_semitones_4_and_11_unused(self):
        """Per melakarta theory, R/G and D/N pairs collapse onto shared slots,
        leaving semitones 4 and 11 unmapped. This is correct, not a bug."""
        used = set(SWARA_TO_SEMITONE.values())
        assert 4 not in used, "semitone 4 should be unmapped"
        assert 11 not in used, "semitone 11 should be unmapped"
        assert used == {0, 1, 2, 3, 5, 6, 7, 8, 9, 10}, "exactly 10 of 12 slots used"

    def test_swarasthanas_map_to_16_tokens(self):
        assert len(SWARA_TO_SEMITONE) == 16, "16 Carnatic swarasthanas expected"

    def test_label_keys_match_used_semitones(self):
        assert set(SEMITONE_LABEL.keys()) == set(SWARA_TO_SEMITONE.values())

    def test_shared_slots(self):
        # The theory-mandated slot sharings an agent might "fix" by accident.
        assert SWARA_TO_SEMITONE["R1"] == SWARA_TO_SEMITONE["G1"]
        assert SWARA_TO_SEMITONE["R2"] == SWARA_TO_SEMITONE["G2"]
        assert SWARA_TO_SEMITONE["R3"] == SWARA_TO_SEMITONE["G3"]
        assert SWARA_TO_SEMITONE["D1"] == SWARA_TO_SEMITONE["N1"]
        assert SWARA_TO_SEMITONE["D2"] == SWARA_TO_SEMITONE["N2"]
        assert SWARA_TO_SEMITONE["D3"] == SWARA_TO_SEMITONE["N3"]

    def test_metric_and_method_lists(self):
        assert DISTANCE_METRICS == ["jaccard", "hamming", "cosine", "euclidean"]
        assert LINKAGE_METHODS == ["average", "complete", "single", "ward"]


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

class TestParsing:
    def test_basic_parse(self):
        assert parse_swara_string("S R2 G3 M1 P D2 N3 S") == [
            "S", "R2", "G3", "M1", "P", "D2", "N3", "S",
        ]

    def test_strips_punctuation(self):
        assert parse_swara_string("S, R2. G3; M1") == ["S", "R2", "G3", "M1"]

    def test_rejects_non_swara_tokens(self):
        # tokens must match ^[SRGMPDN]\d?$
        assert parse_swara_string("S R2 foo X1 12 G3") == ["S", "R2", "G3"]

    def test_empty_and_none(self):
        assert parse_swara_string("") == []
        assert parse_swara_string(None) == []
        assert parse_swara_string("   ") == []

    def test_M1_prime_normalized_to_M2(self):
        # The source CSV uses M1' / M2' for prati-madhyamam; the parser
        # normalizes both to M2 before tokenizing.
        toks = parse_swara_string("S R2 G3 M1' P D2 N3 S")
        assert "M2" in toks
        assert "M1'" not in toks

    def test_M2_prime_also_normalized(self):
        toks = parse_swara_string("S M2' P")
        assert "M2" in toks

    def test_tokens_to_semitone_set_drops_unknown(self):
        # tokens already filtered by parse, but this fn is called independently
        assert tokens_to_semitone_set(["S", "R2", "ZZZ"]) == {0, 2}

    def test_tokens_to_semitone_set_shared_slots_collapse(self):
        # R2 and G2 map to the same semitone (2); set collapses them.
        assert tokens_to_semitone_set(["R2", "G2"]) == {2}

    def test_tokens_to_semitone_sequence_preserves_order(self):
        # Unlike the set version, the sequence keeps contour order and
        # duplicates (a raga can touch the same semitone twice via R2 then G2).
        toks = ["S", "R2", "G3", "M1", "P", "D2", "N3", "S"]
        assert tokens_to_semitone_sequence(toks) == [0, 2, 3, 5, 7, 9, 10, 0]

    def test_tokens_to_semitone_sequence_does_not_collapse_shared_slots(self):
        # R2 and G2 both map to semitone 2; the sequence keeps both entries
        # because the musician's intent is two distinct swara names.
        assert tokens_to_semitone_sequence(["R2", "G2"]) == [2, 2]

    def test_tokens_to_semitone_sequence_drops_unknown(self):
        assert tokens_to_semitone_sequence(["S", "ZZZ", "P"]) == [0, 7]

    def test_tokens_to_semitone_sequence_empty(self):
        assert tokens_to_semitone_sequence([]) == []

    def test_vector_from_set(self):
        assert vector_from_set({0, 7}, dim=12) == [
            1, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0,
        ]
        assert vector_from_set(set()) == [0] * 12


# ---------------------------------------------------------------------------
# Full pipeline: CSV -> vectorized DataFrame
# ---------------------------------------------------------------------------

class TestBuildRagaDataframe:
    def test_returns_two_dataframes(self, built):
        df, df_raw = built
        assert isinstance(df, pd.DataFrame)
        assert isinstance(df_raw, pd.DataFrame)

    def test_raw_row_count(self, built):
        _, df_raw = built
        assert len(df_raw) == 969, "raw CSV has 969 entries (AGENTS.md invariant)"

    def test_usable_row_count(self, built):
        df, _ = built
        assert len(df) == 889, "889 ragas survive the <3-swaras filter (AGENTS.md invariant)"

    def test_expected_columns(self, built):
        df, _ = built
        for col in [
            "name", "base_name", "letter", "mela_num", "mela_name",
            "is_melakarta", "aa_raw", "av_raw", "aa_tokens", "av_tokens",
            "combined_set", "note_count", "vector",
        ]:
            assert col in df.columns, f"missing column: {col}"

    def test_all_vectors_are_12_dim_binary(self, built):
        df, _ = built
        for v in df["vector"]:
            assert len(v) == 12
            assert all(b in (0, 1) for b in v)

    def test_no_semitone_4_or_11_ever_set(self, built):
        """An agent might 'fix' the unused slots — this test guards against that."""
        df, _ = built
        for v in df["vector"]:
            assert v[4] == 0, "semitone 4 must never be set"
            assert v[11] == 0, "semitone 11 must never be set"

    def test_combined_set_matches_vector(self, built):
        df, _ = built
        for _, row in df.iterrows():
            set_semitones = set(row["combined_set"])
            vec_semitones = {i for i, b in enumerate(row["vector"]) if b}
            assert set_semitones == vec_semitones

    def test_note_count_matches_combined_set(self, built):
        df, _ = built
        for _, row in df.iterrows():
            assert row["note_count"] == len(row["combined_set"])

    def test_min_three_notes_per_raga(self, built):
        df, _ = built
        assert df["note_count"].min() >= 3

    def test_homonym_suffix_logic(self, built):
        """Homonym ragas share base_name but get (2)/(3) suffix in name.
        Match on `name`, never on `base_name`."""
        df, _ = built
        dupes = df[df["name"].str.contains(r"\(\d+\)$", regex=True)]
        assert len(dupes) > 0, "expected homonym-suffixed ragas in the dataset"
        # every suffixed name's base_name must also appear unsuffixed
        for _, row in dupes.iterrows():
            base = row["base_name"]
            assert ((df["base_name"] == base) & (df["name"] == base)).any(), (
                f"homonym {base!r} has suffix variant but no unsuffixed original"
            )

    def test_names_unique_in_disp_name(self, built):
        df, _ = built
        assert df["name"].is_unique, "disp_name column should be unique after suffixing"

    def test_mela_num_range(self, built):
        df, _ = built
        known = df["mela_num"].dropna()
        assert known.between(1, 72).all(), "melakarta numbers are 1-72"

    def test_shankarabharanam_correct(self, built):
        """Sanity check: shankarAbharaNam = major scale = {0,2,3,5,7,9,10}."""
        df, _ = built
        # Source site names it 'shankarAbharaNam (dhIra shankarAbharaNam)';
        # match the prefix to avoid cAyashankarAbharaNam etc.
        matches = df[df["base_name"].str.startswith("shankarAbharaNam")]
        assert len(matches) > 0, "shankarAbharaNam must be in the dataset"
        row = matches.iloc[0]
        assert set(row["combined_set"]) == {0, 2, 3, 5, 7, 9, 10}, (
            f"shankarAbharaNam vector wrong: {set(row['combined_set'])}"
        )

    def test_mohanam_correct(self, built):
        """Sanity check: mOhanam = major pentatonic = {0,2,3,7,9}."""
        df, _ = built
        # Exact match — many janyas contain 'mOhan' as a substring.
        matches = df[df["base_name"] == "mOhanam"]
        assert len(matches) > 0, "mOhanam must be in the dataset"
        row = matches.iloc[0]
        assert set(row["combined_set"]) == {0, 2, 3, 7, 9}, (
            f"mOhanam vector wrong: {set(row['combined_set'])}"
        )


# ---------------------------------------------------------------------------
# Clustering
# ---------------------------------------------------------------------------

class TestComputeLinkage:
    def test_basic_shape(self, vectors):
        Z, dist, coph, metric_used = compute_linkage(vectors, metric="jaccard", method="average")
        # linkage matrix: (n-1) rows, 4 cols
        assert Z.shape == (len(vectors) - 1, 4)
        assert len(dist) == len(vectors) * (len(vectors) - 1) // 2
        assert 0.0 <= coph <= 1.0
        assert metric_used == "jaccard"

    def test_ward_forces_euclidean(self, vectors):
        """Ward linkage auto-corrects any metric to euclidean (scipy requirement).
        The returned metric_used reflects the correction; app.py surfaces a warning."""
        Z, dist, coph, metric_used = compute_linkage(vectors, metric="jaccard", method="ward")
        assert metric_used == "euclidean", (
            "ward must auto-correct to euclidean — don't remove this guard"
        )

    def test_ward_with_euclidean_passes_through(self, vectors):
        Z, dist, coph, metric_used = compute_linkage(vectors, metric="euclidean", method="ward")
        assert metric_used == "euclidean"

    def test_non_ward_keeps_requested_metric(self, vectors):
        for metric in ["jaccard", "hamming", "cosine", "euclidean"]:
            _, _, _, metric_used = compute_linkage(vectors, metric=metric, method="average")
            assert metric_used == metric

    def test_cosine_nan_guard_for_degenerate_vectors(self):
        """Cosine distance between two all-zero vectors is NaN; compute_linkage
        replaces it with the max valid distance. Keep this guard."""
        # Two identical all-zero vectors + one normal vector to provide a
        # valid max distance.
        vecs = np.array([
            [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            [1, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0],
        ], dtype=float)
        Z, dist, coph, metric_used = compute_linkage(vecs, metric="cosine", method="average")
        assert not np.isnan(dist).any(), "NaNs must be replaced, not propagated"
        assert metric_used == "cosine"

    def test_all_metrics_and_methods_produce_valid_linkage(self, vectors):
        for metric in DISTANCE_METRICS:
            for method in LINKAGE_METHODS:
                Z, _, coph, _ = compute_linkage(vectors, metric=metric, method=method)
                assert Z.shape == (len(vectors) - 1, 4)
                assert np.isfinite(coph)

    def test_linkage_is_monotonic(self, vectors):
        """In a valid hierarchical clustering, merge distances are non-decreasing."""
        Z, _, _, _ = compute_linkage(vectors, metric="jaccard", method="average")
        heights = Z[:, 2]
        assert np.all(np.diff(heights) >= -1e-9), "merge heights should be non-decreasing"


class TestClusterAtK:
    def test_produces_k_clusters(self, vectors):
        Z, _, _, _ = compute_linkage(vectors, metric="jaccard", method="average")
        for k in [2, 5, 20, 40]:
            labels = cluster_at_k(Z, k)
            assert len(np.unique(labels)) == k, f"k={k} should yield exactly k clusters"
            assert len(labels) == len(vectors)

    def test_labels_are_positive_ints(self, vectors):
        Z, _, _, _ = compute_linkage(vectors, metric="jaccard", method="average")
        labels = cluster_at_k(Z, 10)
        assert (np.array(labels) >= 1).all()


class TestNearestNeighbors:
    def test_excludes_self(self, vectors):
        df, _ = build_raga_dataframe(CSV_PATH)
        idx, dists = nearest_neighbors(df, vectors, target_idx=0, metric="jaccard", top_n=5)
        assert 0 not in idx
        assert len(idx) == 5

    def test_distances_sorted_ascending(self, vectors):
        df, _ = build_raga_dataframe(CSV_PATH)
        _, dists = nearest_neighbors(df, vectors, target_idx=10, metric="jaccard", top_n=8)
        assert np.all(np.diff(dists) >= -1e-9)

    def test_identical_vectors_have_zero_distance(self):
        """Two ragas with the same note set should be at distance 0."""
        df = pd.DataFrame({"combined_set": [(0, 2, 3, 7, 9), (0, 2, 3, 7, 9), (0, 2, 3, 5, 7, 9, 10)]})
        vecs = np.array([vector_from_set(s) for s in df["combined_set"]], dtype=float)
        idx, dists = nearest_neighbors(df, vecs, target_idx=0, metric="jaccard", top_n=2)
        assert dists[0] == pytest.approx(0.0), "identical note sets must be at distance 0"

    def test_metric_affects_ordering(self, vectors):
        df, _ = build_raga_dataframe(CSV_PATH)
        idx_j, _ = nearest_neighbors(df, vectors, 0, metric="jaccard", top_n=5)
        idx_e, _ = nearest_neighbors(df, vectors, 0, metric="euclidean", top_n=5)
        # Not guaranteed to differ, but the call must succeed for each metric.
        assert len(idx_j) == len(idx_e) == 5


# ---------------------------------------------------------------------------
# Audio helper (pure math)
# ---------------------------------------------------------------------------

class TestSemitoneToFreq:
    def test_tonic_default(self):
        assert semitone_to_freq(0) == pytest.approx(TONIC_HZ_DEFAULT)

    def test_octave_doubles(self):
        assert semitone_to_freq(12) == pytest.approx(TONIC_HZ_DEFAULT * 2)

    def test_equal_temperament_step(self):
        # semitone 1 = tonic * 2^(1/12)
        assert semitone_to_freq(1) == pytest.approx(TONIC_HZ_DEFAULT * (2 ** (1 / 12)))
