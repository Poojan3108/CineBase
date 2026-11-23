"""Browse top-rated movies by genre and decade (workload Q1 with a decade filter)."""
import streamlit as st

from db import cached_query, current_size, genres, open_movie, poster_url, timing

# Tuned Q1 form (see sql/queries/q01_top_in_genre_tuned.sql): aggregate on the
# integer movie_id so MySQL streams the GROUP BY, then fetch display columns.
SQL = """
SELECT m.movie_id, m.poster_path, m.title, m.release_year,
       s.avg_rating, s.n_ratings, m.tmdb_vote_avg
FROM (
    SELECT mg.movie_id, ROUND(AVG(r.rating), 2) AS avg_rating, COUNT(*) AS n_ratings
    FROM genre g
    JOIN movie_genre mg ON mg.genre_id = g.genre_id
    JOIN movie m        ON m.movie_id  = mg.movie_id
    JOIN rating r       ON r.movie_id  = mg.movie_id
    WHERE g.name = %(genre)s
      AND m.release_year BETWEEN %(y0)s AND %(y1)s
    GROUP BY mg.movie_id
    HAVING COUNT(*) >= %(min_ratings)s
) s
JOIN movie m ON m.movie_id = s.movie_id
ORDER BY avg_rating DESC, n_ratings DESC
LIMIT %(limit)s
"""

size = current_size()
st.header("Top-rated movies")
st.caption("Highest average audience rating in a genre, counting only movies with at least N ratings (workload Q1).")

all_genres = genres(size)
decades = ["All"] + [f"{d}s" for d in range(1900, 2030, 10)]
c1, c2, c3, c4 = st.columns([2, 1, 2, 1])
genre = c1.selectbox("Genre", all_genres, index=all_genres.index("Sci-Fi") if "Sci-Fi" in all_genres else 0)
decade = c2.selectbox("Decade", decades)
default_min = 1000 if size == "full" else 50
min_ratings = c3.slider("Minimum ratings", 10, 20000 if size == "full" else 300, default_min,
                        step=10)
limit = c4.number_input("Show", 5, 100, 25, step=5)

y0, y1 = (1800, 2100) if decade == "All" else (int(decade[:4]), int(decade[:4]) + 9)
params = {"genre": genre, "y0": y0, "y1": y1, "min_ratings": min_ratings, "limit": int(limit)}
with st.spinner("Querying ratings..."):
    df, secs = cached_query(SQL, params, size)
timing(secs, cached=True)

if df.empty:
    st.info("No movies match. Try lowering the minimum number of ratings.")
else:
    df.insert(0, "rank", range(1, len(df) + 1))
    df["poster"] = df["poster_path"].map(poster_url)
    event = st.dataframe(
        df[["rank", "poster", "title", "release_year", "avg_rating", "n_ratings", "tmdb_vote_avg"]],
        hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
        row_height=90, height=min(38 + 91 * len(df), 2400),
        column_config={
            "rank": st.column_config.NumberColumn("#", width="small"),
            "poster": st.column_config.ImageColumn("", width="small"),
            "title": st.column_config.TextColumn("Title", width="large"),
            "release_year": st.column_config.NumberColumn("Year", format="%d"),
            "avg_rating": st.column_config.NumberColumn("Avg ★", format="%.2f"),
            "n_ratings": st.column_config.NumberColumn("Ratings", format="localized"),
            "tmdb_vote_avg": st.column_config.NumberColumn("TMDB /10", format="%.1f"),
        },
    )
    st.caption("Select a row to open the movie.")
    if event.selection.rows:
        open_movie(df.iloc[event.selection.rows[0]]["movie_id"])
