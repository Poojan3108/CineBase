"""CineBase Streamlit app.  Run:  .venv\\Scripts\\streamlit run app\\streamlit_app.py"""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))
sys.path.insert(0, str(APP_DIR.parent))

from config import DEFAULT_SIZE  # noqa: E402
from db import SIZES, query  # noqa: E402

st.set_page_config(page_title="CineBase", page_icon="🎬", layout="wide")

pages = {
    "browse": st.Page("views/browse.py", title="Browse top movies", icon="🏆", default=True),
    "movie": st.Page("views/movie.py", title="Movie details", icon="🎞️"),
    "user": st.Page("views/user.py", title="User history & rating", icon="👤"),
    "leaders": st.Page("views/leaderboards.py", title="Leaderboards", icon="📊"),
    "trends": st.Page("views/trends.py", title="Trends", icon="📈"),
    "lab": st.Page("views/query_lab.py", title="Query lab", icon="🧪"),
}
st.session_state["_pages"] = pages

with st.sidebar:
    st.title("🎬 CineBase")
    st.session_state.setdefault("size", DEFAULT_SIZE)
    st.radio("Database", list(SIZES), format_func=SIZES.get, key="size")
    try:
        counts, _ = query("SELECT (SELECT COUNT(*) FROM movie), (SELECT COUNT(*) FROM app_user), "
                          "(SELECT table_rows FROM information_schema.tables "
                          " WHERE table_schema = DATABASE() AND table_name = 'rating')")
        m, u, r = counts.iloc[0]
        st.caption(f"{m:,} movies · {u:,} users · ~{r:,} ratings")
    except Exception as e:  # database not loaded yet
        st.error(f"Cannot reach the {st.session_state['size']} database: {e}")
    st.divider()
    st.caption("Ratings: MovieLens (GroupLens Research). Film metadata and images: "
               "[TMDB](https://www.themoviedb.org). This product uses the TMDB API "
               "but is not endorsed or certified by TMDB.")

st.navigation(list(pages.values())).run()
