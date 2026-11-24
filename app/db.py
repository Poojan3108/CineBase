"""Database access for the Streamlit app: a pooled connection per dataset size."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pandas as pd
import streamlit as st
from mysql.connector import pooling

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from config import DEFAULT_SIZE, MYSQL, database_for  # noqa: E402

POSTER_BASE = "https://image.tmdb.org/t/p/w185"
SIZES = {"small": "Small - 100k ratings", "full": "Full - 32M ratings"}


def current_size() -> str:
    return st.session_state.get("size", DEFAULT_SIZE)


@st.cache_resource
def _pool(size: str) -> pooling.MySQLConnectionPool:
    return pooling.MySQLConnectionPool(
        pool_name=f"cinebase_{size}", pool_size=5, charset="utf8mb4",
        database=database_for(size), **MYSQL)


def connection(size: str | None = None):
    return _pool(size or current_size()).get_connection()


def query(sql: str, params: dict | tuple | None = None, size: str | None = None) -> tuple[pd.DataFrame, float]:
    """Run a SELECT live (no cache). Returns (DataFrame, seconds)."""
    conn = connection(size)
    try:
        cur = conn.cursor()
        t0 = time.perf_counter()
        cur.execute(sql, params or {})
        rows = cur.fetchall()
        secs = time.perf_counter() - t0
        cols = [d[0] for d in cur.description]
        cur.close()
    finally:
        conn.close()
    return pd.DataFrame(rows, columns=cols), secs


@st.cache_data(ttl=12 * 3600, show_spinner=False)
def cached_query(sql: str, params: dict | tuple | None, size: str) -> tuple[pd.DataFrame, float]:
    """Cached SELECT; cache key includes the SQL, parameters and dataset size.

    The TTL is long on purpose: the heavy aggregates (Q5, Q8, Q10) take 10-30 s on the full
    database, and one upserted rating among 32M does not visibly change them. Results stay
    warm for a whole session once each page has been opened.
    """
    return query(sql, params, size)


def timing(secs: float, cached: bool = False) -> None:
    st.caption(f"Query time: {secs * 1000:,.0f} ms" + (" (may be served from the app cache)" if cached else ""))


def poster_url(path) -> str | None:
    return f"{POSTER_BASE}{path}" if isinstance(path, str) and path else None


def genres(size: str) -> list[str]:
    df, _ = cached_query("SELECT name FROM genre ORDER BY name", None, size)
    return df["name"].tolist()


def open_movie(movie_id: int) -> None:
    st.session_state["movie_id"] = int(movie_id)
    st.switch_page(st.session_state["_pages"]["movie"])
