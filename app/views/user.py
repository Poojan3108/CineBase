"""A user's rating history (workload Q2) and adding/changing a rating (upsert)."""
import streamlit as st

from db import connection, current_size, query, timing
from queries import QUERIES, upsert_rating

size = current_size()
st.header("User history & rating")
if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))

q2 = QUERIES["Q2"]
default_user = q2.params(size)["user_id"]
c1, c2 = st.columns([1, 1])
user_id = int(c1.number_input("User id", min_value=1, value=int(st.session_state.get("user_id", default_user)),
                              step=1))
st.session_state["user_id"] = user_id
limit = c2.slider("Latest ratings to show", 5, 100, 20)

stats, _ = query("SELECT COUNT(*) AS n, ROUND(AVG(rating), 2) AS avg_r, MIN(rated_at) AS first_r, "
                 "MAX(rated_at) AS last_r FROM rating WHERE user_id = %(u)s", {"u": user_id})
s = stats.iloc[0]
if s.n == 0:
    st.info(f"User {user_id} has no ratings yet. Rate a movie below to create the user.")
else:
    m = st.columns(4)
    m[0].metric("Ratings", f"{s.n:,}")
    m[1].metric("Average ★", f"{s.avg_r:.2f}")
    m[2].metric("First rating", f"{s.first_r:%d %b %Y}")
    m[3].metric("Latest rating", f"{s.last_r:%d %b %Y}")

    st.subheader("Most recent ratings")
    hist, secs = query(q2.sql, q2.params(size, user_id=user_id, limit=limit))
    hist["rating"] = hist["rating"].astype(float)
    st.dataframe(hist, hide_index=True, width="stretch", column_config={
        "rating": st.column_config.NumberColumn("★", format="%.1f"),
        "rated_at": st.column_config.DatetimeColumn("Rated at (UTC)", format="YYYY-MM-DD HH:mm"),
    })
    timing(secs)

# ---- rate a movie ---------------------------------------------------------------------
st.subheader("Rate a movie")
st.caption("Runs `INSERT ... ON DUPLICATE KEY UPDATE` on rating — a new row, or an update of this user's "
           "existing rating for that movie (primary key user_id, movie_id).")
title = st.text_input("Find a movie", placeholder="Type part of a title")
if title:
    hits, _ = query("SELECT movie_id, title, release_year FROM movie WHERE title LIKE %(p)s "
                    "ORDER BY release_year DESC LIMIT 30", {"p": f"%{title}%"})
    if hits.empty:
        st.warning("No titles match.")
    else:
        labels = {int(r.movie_id): f"{r.title} ({r.release_year or '?'})" for r in hits.itertuples()}
        movie_id = st.selectbox("Movie", list(labels), format_func=labels.get)
        existing, _ = query("SELECT rating, rated_at FROM rating WHERE user_id = %(u)s AND movie_id = %(m)s",
                            {"u": user_id, "m": movie_id})
        current = float(existing.iloc[0]["rating"]) if not existing.empty else None
        if current is not None:
            st.caption(f"User {user_id} currently rates this {current:.1f} ★ "
                       f"(since {existing.iloc[0]['rated_at']:%d %b %Y}).")
        stars = st.select_slider("Your rating", options=[x / 2 for x in range(1, 11)],
                                 value=current or 4.0, format_func=lambda v: f"{v:.1f} ★")
        if st.button("Update rating" if current is not None else "Save rating", type="primary"):
            conn = connection()
            try:
                upsert_rating(conn, user_id, movie_id, stars)
            finally:
                conn.close()
            st.cache_data.clear()  # movie stats / top lists change
            st.session_state["flash"] = f"Saved: user {user_id} rated {labels[movie_id]} {stars:.1f} ★"
            st.rerun()
