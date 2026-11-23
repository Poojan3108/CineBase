"""Movie details: metadata, cast & crew, rating statistics, tags, 'fans also loved' (Q7)."""
import pandas as pd
import streamlit as st

from charts import rating_histogram
from db import cached_query, current_size, open_movie, poster_url, query, timing
from queries import QUERIES

size = current_size()
st.header("Movie details")

# ---- pick a movie ---------------------------------------------------------------
search = st.text_input("Search by title", placeholder="e.g. Matrix, Amélie, Spirited Away")
if search:
    hits, _ = query(
        "SELECT m.movie_id, m.title, m.release_year, COUNT(r.movie_id) AS n "
        "FROM movie m LEFT JOIN rating r ON r.movie_id = m.movie_id "
        "WHERE m.title LIKE %(p)s GROUP BY m.movie_id, m.title, m.release_year "
        "ORDER BY n DESC LIMIT 25", {"p": f"%{search}%"})
    if hits.empty:
        st.warning("No titles match.")
    else:
        labels = {int(r.movie_id): f"{r.title} ({r.release_year or '?'}) · {r.n:,} ratings"
                  for r in hits.itertuples()}
        choice = st.selectbox("Matches (most-rated first)", list(labels), format_func=labels.get)
        if st.button("Open"):
            st.session_state["movie_id"] = choice
            st.rerun()

movie_id = st.session_state.get("movie_id")
if movie_id is None:
    st.info("Search for a movie, or pick one from **Browse top movies**.")
    st.stop()

# ---- metadata -----------------------------------------------------------------------
m, secs = cached_query("SELECT * FROM movie WHERE movie_id = %(id)s", {"id": movie_id}, size)
if m.empty:
    st.error(f"Movie {movie_id} is not in the {size} database.")
    st.stop()
m = m.iloc[0]
stats, _ = cached_query(
    "SELECT COUNT(*) AS n, ROUND(AVG(rating), 2) AS avg_r, MIN(rated_at) AS first_r, MAX(rated_at) AS last_r "
    "FROM rating WHERE movie_id = %(id)s", {"id": movie_id}, size)
s = stats.iloc[0]
genres_df, _ = cached_query(
    "SELECT g.name FROM movie_genre mg JOIN genre g ON g.genre_id = mg.genre_id "
    "WHERE mg.movie_id = %(id)s ORDER BY g.name", {"id": movie_id}, size)

left, right = st.columns([1, 3])
with left:
    if poster_url(m.poster_path):
        st.image(poster_url(m.poster_path).replace("w185", "w342"), width="stretch")
with right:
    st.subheader(f"{m.title} ({m.release_year or '?'})")
    st.write(" · ".join(genres_df["name"]) or "No genres listed")
    if isinstance(m.overview, str):
        st.write(m.overview)
    c = st.columns(4)
    c[0].metric("MovieLens avg ★", f"{s.avg_r:.2f}" if s.n else "-", help=f"{s.n:,} ratings")
    c[1].metric("TMDB score", f"{m.tmdb_vote_avg:.1f}/10" if pd.notna(m.tmdb_vote_avg) else "-",
                help=f"{int(m.tmdb_vote_count):,} TMDB votes" if pd.notna(m.tmdb_vote_count) else None)
    c[2].metric("Budget", f"${m.budget_usd / 1e6:,.0f}M" if pd.notna(m.budget_usd) else "unknown")
    c[3].metric("Revenue", f"${m.revenue_usd / 1e6:,.0f}M" if pd.notna(m.revenue_usd) else "unknown")
    meta = [f"Runtime {int(m.runtime_min)} min" if pd.notna(m.runtime_min) else None,
            f"Language: {m.original_language}" if isinstance(m.original_language, str) else None,
            f"[IMDb](https://www.imdb.com/title/{m.imdb_id}/)" if isinstance(m.imdb_id, str) else None,
            f"[TMDB](https://www.themoviedb.org/movie/{int(m.tmdb_id)})" if pd.notna(m.tmdb_id) else None]
    st.caption(" · ".join(x for x in meta if x))

# ---- ratings + people -------------------------------------------------------------------
tab_r, tab_cast, tab_crew, tab_tags, tab_fans = st.tabs(
    ["Ratings", "Cast", "Crew", "Tags", "Fans also loved"])

with tab_r:
    hist, secs = cached_query(
        "SELECT rating, COUNT(*) AS n FROM rating WHERE movie_id = %(id)s GROUP BY rating ORDER BY rating",
        {"id": movie_id}, size)
    if hist.empty:
        st.info("No ratings yet.")
    else:
        hist["rating"] = hist["rating"].astype(float)
        st.altair_chart(rating_histogram(hist), width="stretch")
        st.caption(f"{s.n:,} ratings from {s.first_r:%b %Y} to {s.last_r:%b %Y}")
    timing(secs, cached=True)

with tab_cast:
    cast, _ = cached_query(
        "SELECT c.cast_order + 1 AS billing, p.name, c.character_name "
        "FROM movie_cast c JOIN person p ON p.person_id = c.person_id "
        "WHERE c.movie_id = %(id)s ORDER BY c.cast_order LIMIT 30", {"id": movie_id}, size)
    if cast.empty:
        st.info("No TMDB cast data (only the ~20,000 most-rated movies were fetched).")
    else:
        st.dataframe(cast, hide_index=True, width="stretch")

with tab_crew:
    crew, _ = cached_query(
        "SELECT cr.department, cr.job, p.name FROM movie_crew cr JOIN person p ON p.person_id = cr.person_id "
        "WHERE cr.movie_id = %(id)s AND cr.job IN ('Director','Screenplay','Writer','Producer',"
        "'Original Music Composer','Director of Photography','Editor','Novel','Story') "
        "ORDER BY FIELD(cr.job,'Director','Screenplay','Writer','Story','Novel','Producer',"
        "'Original Music Composer','Director of Photography','Editor'), p.name", {"id": movie_id}, size)
    if crew.empty:
        st.info("No TMDB crew data for this movie.")
    else:
        st.dataframe(crew, hide_index=True, width="stretch")

with tab_tags:
    tags, _ = cached_query(
        "SELECT tag_text AS tag, COUNT(*) AS users FROM tag WHERE movie_id = %(id)s "
        "GROUP BY tag_text ORDER BY users DESC, tag LIMIT 40", {"id": movie_id}, size)
    if tags.empty:
        st.info("No user tags.")
    else:
        st.write("  ".join(f"`{t.tag}` ×{t.users}" if t.users > 1 else f"`{t.tag}`"
                           for t in tags.itertuples()))

with tab_fans:
    q = QUERIES["Q7"]
    st.caption("Users who rated this movie ≥ 4.5 — which other movies did they also rate ≥ 4.5? (workload Q7, a "
               "self-join on rating; can take several seconds on the full database for very popular films)")
    if st.button("Find fans' favourites"):
        with st.spinner("Self-joining the rating table..."):
            fans, secs = cached_query(q.sql, q.params(size, movie_id=int(movie_id)), size)
        timing(secs, cached=True)
        st.session_state["fans"] = (movie_id, fans)
    if st.session_state.get("fans", (None,))[0] == movie_id:
        fans = st.session_state["fans"][1]
        if fans.empty:
            st.info("Not enough overlapping fans.")
        else:
            ev = st.dataframe(fans, hide_index=True, width="stretch",
                              on_select="rerun", selection_mode="single-row")
            if ev.selection.rows:
                open_movie(fans.iloc[ev.selection.rows[0]]["movie_id"])
