"""
Carnatic Raga Explorer & Clustering Lab
A dual-purpose learning tool: explore raga theory AND learn clustering/ML
concepts, using 889 real ragas scraped from karnatik.com as the dataset.
"""
import re
from collections import Counter

import numpy as np
import pandas as pd
import streamlit as st
import plotly.graph_objects as go
import plotly.express as px
from scipy.cluster.hierarchy import dendrogram as scipy_dendrogram

from raga_utils import (
    build_raga_dataframe, compute_linkage, cluster_at_k, nearest_neighbors,
    semitone_to_freq, SEMITONE_LABEL, DISTANCE_METRICS, LINKAGE_METHODS,
    TONIC_HZ_DEFAULT, tokens_to_semitone_sequence,
)
from audio_component import render_raga_player

st.set_page_config(
    page_title="Carnatic Raga Explorer",
    page_icon="🎼",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------------------
# Data loading (cached)
# ---------------------------------------------------------------------------

@st.cache_data
def load_data():
    df, df_raw = build_raga_dataframe("ragas_raw_scraped.csv")
    return df, df_raw

@st.cache_data
def get_linkage(vectors_tuple, metric, method):
    vectors = np.array(vectors_tuple)
    Z, dist, coph, metric_used = compute_linkage(vectors, metric=metric, method=method)
    return Z, coph, metric_used

df, df_raw = load_data()
vectors = np.array(df["vector"].tolist(), dtype=float)

# ---------------------------------------------------------------------------
# Sidebar — global info
# ---------------------------------------------------------------------------

with st.sidebar:
    st.title("🎼 Raga Explorer")
    st.caption("889 Carnatic rāgas · scraped from karnatik.com")
    st.markdown("---")
    st.markdown(
        """
        **What this app does**

        Every rāga is represented as a set of up to 12 notes (semitones),
        parsed from its arohana/avarohana (ascending/descending scale).
        This app lets you:

        - 🔍 **Explore** the raw dataset
        - 🌳 See how ragas group into **families** (dendrogram)
        - 🎛️ Experiment with **clustering parameters** live
        - 🎯 Find a raga's **nearest neighbors** and hear its scale
        - 📚 **Learn** the theory behind both the music and the math
        """
    )
    st.markdown("---")
    st.metric("Ragas with usable note data", len(df))
    st.metric("Raw scraped entries", len(df_raw))
    st.caption("Source: [karnatik.com/ragass.shtml](https://www.karnatik.com/ragass.shtml)")

# ---------------------------------------------------------------------------
# Tabs
# ---------------------------------------------------------------------------

tab_explore, tab_dendro, tab_lab, tab_similar, tab_compare, tab_learn = st.tabs(
    ["🔍 Explore", "🌳 Dendrogram", "🎛️ Cluster Lab", "🎯 Similarity Finder",
     "⚖️ Compare", "📚 Learn"]
)

# ===========================================================================
# TAB 1: EXPLORE
# ===========================================================================
with tab_explore:
    st.header("Explore the Raga Dataset")
    st.caption(
        "Every row is one rāga with usable arohana/avarohana data. "
        "Filter, search, and inspect the underlying swara sets."
    )

    col1, col2, col3 = st.columns([2, 1, 1])
    with col1:
        search = st.text_input("Search by name", placeholder="e.g. mohan, kalyani, bhairavi…")
    with col2:
        note_count_filter = st.multiselect(
            "Note count", sorted(df["note_count"].unique()), default=[]
        )
    with col3:
        mela_filter = st.number_input(
            "Parent mēla # (0 = any)", min_value=0, max_value=72, value=0
        )

    filtered = df.copy()
    if search:
        filtered = filtered[filtered["name"].str.contains(search, case=False, na=False)]
    if note_count_filter:
        filtered = filtered[filtered["note_count"].isin(note_count_filter)]
    if mela_filter > 0:
        filtered = filtered[filtered["mela_num"] == mela_filter]

    st.caption(f"Showing {len(filtered)} of {len(df)} ragas")

    display_df = filtered[["name", "mela_num", "mela_name", "note_count", "aa_raw", "av_raw"]].rename(
        columns={
            "name": "Raga", "mela_num": "Mēla #", "mela_name": "Parent Mēla",
            "note_count": "# Notes", "aa_raw": "Arohana", "av_raw": "Avarohana",
        }
    )
    st.dataframe(display_df, use_container_width=True, height=380, hide_index=True)

    st.markdown("---")
    st.subheader("Inspect a single raga")
    if len(filtered) > 0:
        pick = st.selectbox("Pick a raga to see its full note breakdown", filtered["name"].tolist())
        row = df[df["name"] == pick].iloc[0]

        c1, c2 = st.columns([1, 1])
        with c1:
            st.markdown(f"**{row['name']}**")
            st.write(f"Parent mēla: {row['mela_num']} {row['mela_name'] or ''}")
            st.write(f"Arohana: `{row['aa_raw']}`")
            st.write(f"Avarohana: `{row['av_raw']}`")
            st.write(f"Distinct notes: {row['note_count']}")

            notes_present = [SEMITONE_LABEL[s] for s in row["combined_set"]]
            st.write("Notes used: " + ", ".join(notes_present))

            render_raga_player(
                tokens_to_semitone_sequence(row["aa_tokens"]),
                tokens_to_semitone_sequence(row["av_tokens"]),
                label=f"Hear {row['name']} (aro/avar)",
            )

        with c2:
            # 12-note keyboard-strip visual
            fig = go.Figure()
            for i in range(12):
                present = i in row["combined_set"]
                fig.add_shape(
                    type="rect", x0=i, x1=i + 0.92, y0=0, y1=1,
                    fillcolor="#b5541f" if present else "#efe8e2",
                    line=dict(color="#d9cfc6", width=1),
                )
                label = SEMITONE_LABEL.get(i, "")
                fig.add_annotation(
                    x=i + 0.46, y=0.5, text=label, showarrow=False,
                    font=dict(color="white" if present else "#b0a59b", size=11),
                )
            fig.update_xaxes(visible=False, range=[0, 12])
            fig.update_yaxes(visible=False, range=[0, 1])
            fig.update_layout(height=110, margin=dict(l=0, r=0, t=10, b=0), plot_bgcolor="white")
            st.plotly_chart(fig, use_container_width=True)
            st.caption("Highlighted = notes present in this rāga's combined swara set.")
    else:
        st.info("No ragas match your filters.")

# ===========================================================================
# TAB 2: DENDROGRAM
# ===========================================================================
with tab_dendro:
    st.header("Hierarchical Clustering Dendrogram")
    st.caption(
        "Ragas that merge close to the right edge share almost all their notes; "
        "merges near the root just mean 'both are Carnatic ragas'."
    )

    col1, col2, col3 = st.columns(3)
    with col1:
        dendro_metric = st.selectbox("Distance metric", DISTANCE_METRICS, index=0, key="dendro_metric")
    with col2:
        dendro_method = st.selectbox("Linkage method", LINKAGE_METHODS, index=0, key="dendro_method")
    with col3:
        n_leaves_show = st.slider("Ragas to display (truncated view)", 20, 150, 60, step=10)

    Z, coph, metric_used = get_linkage(tuple(map(tuple, vectors)), dendro_metric, dendro_method)
    if metric_used != dendro_metric:
        st.warning(f"Ward linkage requires Euclidean distance — auto-switched metric to '{metric_used}'.")
    st.metric("Cophenetic correlation", f"{coph:.4f}", help="How faithfully the tree preserves the original pairwise distances. Closer to 1 is better.")

    names = df["name"].tolist()
    dn = scipy_dendrogram(
        Z, labels=names, no_plot=True, truncate_mode="lastp", p=n_leaves_show
    )

    # Build a plotly horizontal dendrogram from scipy's icoord/dcoord
    fig = go.Figure()
    icoord = np.array(dn["icoord"])
    dcoord = np.array(dn["dcoord"])
    for xs, ys in zip(icoord, dcoord):
        fig.add_trace(go.Scatter(
            x=ys, y=xs, mode="lines", line=dict(color="#b5541f", width=1.3),
            hoverinfo="skip", showlegend=False,
        ))
    tickvals = list(np.arange(5, len(dn["ivl"]) * 10, 10))[: len(dn["ivl"])]
    fig.update_layout(
        height=max(500, len(dn["ivl"]) * 16),
        yaxis=dict(tickmode="array", tickvals=tickvals, ticktext=dn["ivl"], tickfont=dict(size=10)),
        xaxis=dict(title="Distance"),
        plot_bgcolor="white",
        margin=dict(l=10, r=10, t=10, b=10),
    )
    st.plotly_chart(fig, use_container_width=True)
    st.caption(
        f"Truncated to the last {n_leaves_show} merges for readability "
        f"(full dataset has {len(names)} ragas — see Cluster Lab tab to explore all of them numerically)."
    )

# ===========================================================================
# TAB 3: CLUSTER LAB
# ===========================================================================
with tab_lab:
    st.header("Cluster Lab — experiment with the algorithm live")
    st.caption(
        "This is the core data-science learning tool: change the parameters below "
        "and watch how the clustering changes. There's no single 'correct' answer — "
        "that's the point of unsupervised learning."
    )

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        lab_metric = st.selectbox("Distance metric", DISTANCE_METRICS, index=0, key="lab_metric")
    with col2:
        lab_method = st.selectbox("Linkage method", LINKAGE_METHODS, index=0, key="lab_method")
    with col3:
        k = st.slider("Number of clusters (k)", 2, 40, 20, key="lab_k")
    with col4:
        st.write("")
        st.write("")
        show_explainer = st.checkbox("Show method explainer", value=True)

    if show_explainer:
        with st.expander("What do these parameters mean?", expanded=True):
            st.markdown(
                """
                **Distance metric** — how "different" two ragas' note-sets are:
                - `jaccard`: fraction of notes that differ, treating note-sets as sets (recommended default — matches how musicians think about shared notes)
                - `hamming`: fraction of the 12 positions that differ (very similar to Jaccard here since vectors are binary)
                - `cosine`: angle between note vectors — less intuitive for sparse binary data but included for comparison
                - `euclidean`: straight-line distance — technically valid but not a natural fit for binary set data (included so you can see *why* it's a worse fit)

                **Linkage method** — how two *clusters* (not just two ragas) get a distance, once you're merging groups:
                - `average`: mean distance between all pairs across the two clusters — balanced, generally reliable default
                - `complete`: distance between the two *most different* members — produces tight, compact clusters
                - `single`: distance between the two *most similar* members — prone to "chaining" long straggly clusters
                - `ward`: minimizes variance within clusters — statistically elegant, but **requires Euclidean distance** (the app will auto-switch if you pick another metric)

                **k (number of clusters)** — you're cutting the tree at a height that produces k groups.
                Watch how cluster sizes become wildly uneven at low k (a few giant "generic" clusters)
                versus more balanced but less meaningful groups at high k.
                """
            )

    Z_lab, coph_lab, metric_used_lab = get_linkage(tuple(map(tuple, vectors)), lab_metric, lab_method)
    if metric_used_lab != lab_metric:
        st.warning(f"Ward linkage requires Euclidean distance — auto-switched metric to '{metric_used_lab}'.")

    clusters = cluster_at_k(Z_lab, k)
    df_lab = df.copy()
    df_lab["cluster"] = clusters

    m1, m2, m3 = st.columns(3)
    m1.metric("Cophenetic correlation", f"{coph_lab:.4f}")
    sizes = np.bincount(clusters)[1:]
    m2.metric("Largest cluster", int(sizes.max()))
    m3.metric("Smallest cluster", int(sizes.min()))

    st.markdown("#### Cluster size distribution")
    size_fig = px.bar(
        x=[f"C{i+1}" for i in range(len(sizes))],
        y=sorted(sizes, reverse=True),
        labels={"x": "Cluster", "y": "# ragas"},
        color_discrete_sequence=["#b5541f"],
    )
    size_fig.update_layout(height=280, margin=dict(l=10, r=10, t=10, b=10), plot_bgcolor="white")
    st.plotly_chart(size_fig, use_container_width=True)

    st.markdown("#### Cluster contents")
    cluster_choice = st.selectbox(
        "View a cluster",
        sorted(df_lab["cluster"].unique(), key=lambda c: -(df_lab["cluster"] == c).sum()),
        format_func=lambda c: f"Cluster {c}  ({(df_lab['cluster']==c).sum()} ragas)",
    )
    members = df_lab[df_lab["cluster"] == cluster_choice]
    set_counter = Counter(members["combined_set"])
    common_set, common_count = set_counter.most_common(1)[0]
    st.write(
        f"**Dominant note-set:** {', '.join(SEMITONE_LABEL[s] for s in common_set)} "
        f"({common_count}/{len(members)} ragas share it exactly)"
    )
    mela_counter = Counter(members["mela_num"].dropna())
    if mela_counter:
        top_melas = ", ".join(f"mēla {int(m)} ({c})" for m, c in mela_counter.most_common(3))
        st.write(f"**Top parent mēlas in this cluster:** {top_melas}")
    st.dataframe(
        members[["name", "mela_num", "note_count", "aa_raw", "av_raw"]].rename(
            columns={"name": "Raga", "mela_num": "Mēla #", "note_count": "# Notes",
                     "aa_raw": "Arohana", "av_raw": "Avarohana"}
        ),
        use_container_width=True, height=250, hide_index=True,
    )

# ===========================================================================
# TAB 4: SIMILARITY FINDER
# ===========================================================================
with tab_similar:
    st.header("Similarity Finder")
    st.caption("Pick a raga and find its closest relatives by shared notes — and hear them.")

    col1, col2, col3 = st.columns([2, 1, 1])
    with col1:
        target_name = st.selectbox("Choose a raga", df["name"].tolist(), key="sim_target")
    with col2:
        sim_metric = st.selectbox("Distance metric", DISTANCE_METRICS, index=0, key="sim_metric")
    with col3:
        top_n = st.slider("How many neighbors?", 3, 15, 6)

    target_idx = df[df["name"] == target_name].index[0]
    target_row = df.iloc[target_idx]

    st.markdown(f"### {target_row['name']}")
    c1, c2 = st.columns([1, 2])
    with c1:
        st.write(f"Parent mēla: {target_row['mela_num']} {target_row['mela_name'] or ''}")
        st.write(f"Arohana: `{target_row['aa_raw']}`")
        st.write(f"Avarohana: `{target_row['av_raw']}`")
        render_raga_player(
            tokens_to_semitone_sequence(target_row["aa_tokens"]),
            tokens_to_semitone_sequence(target_row["av_tokens"]),
            label=f"Hear {target_row['name']}",
        )

    neighbor_idx, neighbor_dist = nearest_neighbors(
        df, vectors, target_idx, metric=sim_metric, top_n=top_n
    )

    st.markdown("#### Nearest neighbors")
    for i, d in zip(neighbor_idx, neighbor_dist):
        nrow = df.iloc[i]
        shared = set(target_row["combined_set"]) & set(nrow["combined_set"])
        with st.container(border=True):
            cc1, cc2 = st.columns([3, 1])
            with cc1:
                st.markdown(f"**{nrow['name']}**  ·  distance = {d:.3f}")
                st.caption(
                    f"Mēla {nrow['mela_num']} {nrow['mela_name'] or ''} · "
                    f"Shares {len(shared)}/{len(set(target_row['combined_set']) | set(nrow['combined_set']))} notes "
                    f"({', '.join(SEMITONE_LABEL[s] for s in sorted(shared))})"
                )
            with cc2:
                render_raga_player(
                    tokens_to_semitone_sequence(nrow["aa_tokens"]),
                    tokens_to_semitone_sequence(nrow["av_tokens"]),
                    label="Hear (aro/avar)",
                )

# ===========================================================================
# TAB 5: COMPARE
# ===========================================================================
with tab_compare:
    st.header("Compare Two Rāgas")
    st.caption(
        "Pick two rāgas to see their note sets side by side on one keyboard strip, "
        "inspect shared and unique notes, and hear their arohana/avarohana back to back."
    )

    c1, c2 = st.columns(2)
    with c1:
        name_a = st.selectbox("Rāga A", df["name"].tolist(), index=0, key="cmp_a")
    with c2:
        # default index: pick a different raga than A so the comparison is meaningful
        default_b = 1 if df["name"].iloc[0] == name_a else 0
        name_b = st.selectbox("Rāga B", df["name"].tolist(), index=default_b, key="cmp_b")

    idx_a = df.index[df["name"] == name_a][0]
    idx_b = df.index[df["name"] == name_b][0]
    row_a = df.loc[idx_a]
    row_b = df.loc[idx_b]
    set_a = set(row_a["combined_set"])
    set_b = set(row_b["combined_set"])
    shared = set_a & set_b
    only_a = set_a - set_b
    only_b = set_b - set_a

    # ---- Combined keyboard strip: A on top half, B on bottom half ----
    fig = go.Figure()
    for i in range(12):
        a_present = i in set_a
        b_present = i in set_b
        # Rāga A row (y: 0.55-1.0)
        fig.add_shape(
            type="rect", x0=i, x1=i + 0.92, y0=0.55, y1=1.0,
            fillcolor="#b5541f" if a_present else "#efe8e2",
            line=dict(color="#d9cfc6", width=1),
        )
        fig.add_annotation(
            x=i + 0.46, y=0.775, text=SEMITONE_LABEL.get(i, ""),
            showarrow=False, font=dict(color="white" if a_present else "#b0a59b", size=10),
        )
        # Rāga B row (y: 0.0-0.45)
        fig.add_shape(
            type="rect", x0=i, x1=i + 0.92, y0=0.0, y1=0.45,
            fillcolor="#2f6f9e" if b_present else "#e2eef2",
            line=dict(color="#c6d9e6", width=1),
        )
        fig.add_annotation(
            x=i + 0.46, y=0.225, text=SEMITONE_LABEL.get(i, ""),
            showarrow=False, font=dict(color="white" if b_present else "#a0b0bc", size=10),
        )
    # legend labels for the two rows
    fig.add_annotation(x=-0.5, y=0.775, text="A", showarrow=False,
                       font=dict(color="#b5541f", size=12, family="sans-serif"))
    fig.add_annotation(x=-0.5, y=0.225, text="B", showarrow=False,
                       font=dict(color="#2f6f9e", size=12, family="sans-serif"))
    fig.update_xaxes(visible=False, range=[-0.8, 12])
    fig.update_yaxes(visible=False, range=[-0.1, 1.1])
    fig.update_layout(height=180, margin=dict(l=10, r=10, t=10, b=10), plot_bgcolor="white")
    st.plotly_chart(fig, use_container_width=True)
    st.caption("Orange = Rāga A · Blue = Rāga B · highlighted cells = note present in that rāga.")

    # ---- Shared / unique notes summary ----
    m1, m2, m3 = st.columns(3)
    m1.metric("Shared notes", len(shared))
    m2.metric("Only in A", len(only_a))
    m3.metric("Only in B", len(only_b))

    def _label_set(s):
        return ", ".join(SEMITONE_LABEL[x] for x in sorted(s)) if s else "—"

    with st.expander("Note breakdown", expanded=True):
        st.markdown(f"**Shared** ({len(shared)}): {_label_set(shared)}")
        st.markdown(f"**Only in {row_a['name']}** ({len(only_a)}): {_label_set(only_a)}")
        st.markdown(f"**Only in {row_b['name']}** ({len(only_b)}): {_label_set(only_b)}")

    # ---- Side-by-side audio ----
    st.markdown("#### Hear both rāgas")
    pa, pb = st.columns(2)
    with pa:
        st.markdown(f"**{row_a['name']}**  ·  mēla {row_a['mela_num']} {row_a['mela_name'] or ''}")
        st.caption(f"Aro: `{row_a['aa_raw']}`  ·  Avar: `{row_a['av_raw']}`")
        render_raga_player(
            tokens_to_semitone_sequence(row_a["aa_tokens"]),
            tokens_to_semitone_sequence(row_a["av_tokens"]),
            label=f"Hear {row_a['name']}",
        )
    with pb:
        st.markdown(f"**{row_b['name']}**  ·  mēla {row_b['mela_num']} {row_b['mela_name'] or ''}")
        st.caption(f"Aro: `{row_b['aa_raw']}`  ·  Avar: `{row_b['av_raw']}`")
        render_raga_player(
            tokens_to_semitone_sequence(row_b["aa_tokens"]),
            tokens_to_semitone_sequence(row_b["av_tokens"]),
            label=f"Hear {row_b['name']}",
        )

    # ---- Distance between the two ----
    from scipy.spatial.distance import pdist
    va = np.array(row_a["vector"], dtype=float).reshape(1, -1)
    vb = np.array(row_b["vector"], dtype=float).reshape(1, -1)
    jac = float(pdist(np.vstack([va, vb]), metric="jaccard")[0])
    st.markdown(
        f"**Jaccard distance** between the two note sets: **{jac:.3f}** "
        f"(0 = identical notes, 1 = no shared notes)."
    )

# ===========================================================================
# TAB 6: LEARN
# ===========================================================================
with tab_learn:
    st.header("Learn: Carnatic Theory ↔ Clustering Concepts")

    col1, col2 = st.columns(2)

    with col1:
        st.subheader("🎵 Carnatic Music Side")
        st.markdown(
            """
            **Swaras (notes).** Carnatic music names up to 16 *swarasthanas* per
            octave — S, R1/R2/R3, G1/G2/G3, M1/M2, P, D1/D2/D3, N1/N2/N3 — but
            there are only **12 physical semitones**. Some names share a pitch
            slot: R2 and G1 can land on the same key, depending on which
            *melakarta* (parent scale) is in use.

            **Melakarta system.** There are 72 melakartas — every possible
            complete 7-note scale using one R, one G, one M, one D, one N per
            octave (plus S and P, which are fixed). Every other raga (a *janya*,
            or "derived" raga) is built by taking a subset — or a zigzag/vakra
            pattern — of some melakarta's notes.

            **Arohana / Avarohana.** The ascending and descending forms of a
            raga. Many ragas use different notes going up vs. coming down —
            that asymmetry is part of what gives a raga its character (and is
            deliberately *not* captured by the clustering here, which only
            looks at the combined note set).
            """
        )

    with col2:
        st.subheader("📊 Data Science Side")
        st.markdown(
            """
            **Feature vectors.** Each raga becomes a 12-length binary vector —
            1 if that semitone is used, 0 if not. This is a classic
            *bag-of-features* representation: it throws away order and
            frequency, keeping only "is this feature present."

            **Distance metrics.** Jaccard distance asks "of all notes used by
            either raga, what fraction differ?" — well-suited to sparse binary
            set data. Euclidean distance (straight-line) technically works but
            treats "both ragas use 5 notes, sharing none" the same as "close in
            space," which doesn't match musical intuition as well.

            **Hierarchical clustering.** Instead of picking a fixed number of
            clusters upfront (like k-means), this builds a full tree by
            repeatedly merging the two closest groups. You can then "cut" the
            tree at any height to get anywhere from 2 to 889 clusters — try
            it in the Cluster Lab tab.

            **Cophenetic correlation.** A diagnostic for how well the tree
            *actually* represents the original pairwise distances — not a
            measure of "good clustering" in an absolute sense, since many
            ragas are genuinely tied (share the exact same 5–7 notes).
            """
        )

    st.markdown("---")
    st.subheader("Try it yourself")
    st.markdown(
        """
        1. Go to **Cluster Lab**, set linkage to `single` and watch clusters get
           long and straggly ("chaining") compared to `average` or `complete`.
        2. Go to **Similarity Finder**, pick a well-known raga like `mOhanam`,
           and listen to its nearest neighbors — do they sound alike to you?
        3. Go to **Dendrogram**, switch the metric to `euclidean` and compare
           the tree shape to `jaccard` — notice how much flatter/different
           the merge heights look.
        """
    )
