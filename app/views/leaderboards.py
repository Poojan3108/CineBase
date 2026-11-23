"""Leaderboards: directors (Q5), profitable actors (Q6), audience vs TMDB disagreement (Q8)."""
import streamlit as st

from charts import disagreement_bars
from db import cached_query, current_size, timing
from queries import QUERIES

size = current_size()
st.header("Leaderboards")
tab_d, tab_a, tab_x = st.tabs(["Directors", "Profitable actors", "Audience vs TMDB"])

with tab_d:
    q = QUERIES["Q5"]
    st.caption("Directors with at least K films, ranked by average audience rating across all their films' "
               "ratings (workload Q5: crew ⋈ person ⋈ movie ⋈ rating, then a large aggregation).")
    d = q.params(size)
    c1, c2 = st.columns(2)
    min_films = c1.slider("Minimum films", 2, 20, d["min_films"])
    min_ratings = c2.select_slider("Minimum ratings across films",
                                   [10, 50, 100, 500, 1000, 5000, 10000, 50000, 100000], d["min_ratings"])
    with st.spinner("Aggregating ratings per director..."):
        df, secs = cached_query(q.sql, q.params(size, min_films=min_films, min_ratings=min_ratings), size)
    df.insert(0, "rank", range(1, len(df) + 1))
    st.dataframe(df.drop(columns="person_id"), hide_index=True, width="stretch", column_config={
        "avg_rating": st.column_config.NumberColumn("Avg ★", format="%.3f"),
        "n_ratings": st.column_config.NumberColumn("Ratings", format="localized")})
    timing(secs, cached=True)

with tab_a:
    q = QUERIES["Q6"]
    st.caption("Actors (top-billed) who appear most often in films whose revenue exceeded M × budget "
               "(workload Q6). Budgets under the minimum are excluded because TMDB contains placeholder "
               "values such as $1.")
    d = q.params(size)
    c1, c2, c3 = st.columns(3)
    multiple = c1.slider("Revenue ≥ M × budget", 1.5, 10.0, float(d["multiple"]), 0.5)
    min_budget = c2.select_slider("Minimum budget (USD)", [100_000, 1_000_000, 5_000_000, 20_000_000],
                                  d["min_budget"], format_func=lambda v: f"${v:,}")
    top_billed = c3.slider("Billing position ≤", 1, 30, d["top_billed"])
    df, secs = cached_query(q.sql, q.params(size, multiple=multiple, min_budget=min_budget,
                                             top_billed=top_billed), size)
    df.insert(0, "rank", range(1, len(df) + 1))
    st.dataframe(df.drop(columns="person_id"), hide_index=True, width="stretch",
                 column_config={"films": st.column_config.TextColumn("Films (most profitable first)",
                                                                     width="large")})
    timing(secs, cached=True)

with tab_x:
    q = QUERIES["Q8"]
    st.caption("MovieLens averages (0.5–5 stars, doubled to a 10-point scale) compared with TMDB's vote "
               "average. Positive = MovieLens users like it more (workload Q8).")
    d = q.params(size)
    c1, c2, c3 = st.columns(3)
    min_ratings = c1.select_slider("Minimum MovieLens ratings", [10, 20, 50, 100, 500, 1000, 5000],
                                   d["min_ratings"])
    min_votes = c2.select_slider("Minimum TMDB votes", [50, 100, 500, 1000, 5000], d["min_votes"])
    limit = c3.slider("Movies", 10, 40, d["limit"])
    with st.spinner("Averaging every movie's ratings..."):
        df, secs = cached_query(q.sql, q.params(size, min_ratings=min_ratings, min_votes=min_votes,
                                                 limit=limit), size)
    if df.empty:
        st.info("No movies meet both thresholds.")
    else:
        for col in ("movielens_10", "tmdb_10", "difference"):
            df[col] = df[col].astype(float)
        df["title"] = df["title"] + " (" + df["release_year"].astype(str) + ")"
        st.altair_chart(disagreement_bars(df), width="stretch")
        with st.expander("Table view"):
            st.dataframe(df.drop(columns=["movie_id", "release_year"]), hide_index=True,
                         width="stretch")
    timing(secs, cached=True)
