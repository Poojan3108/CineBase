"""CineBase query workload: catalog, default parameters, run / explain helpers.

Shared by the Streamlit app and the experiment runner. SQL lives in
sql/queries/*.sql and uses mysql-connector named placeholders: %(name)s.

    python queries.py --size small          # run every query once, print timing + rows
    python queries.py --size full --only Q2 Q3
"""
from __future__ import annotations

import argparse
import re
import time
from dataclasses import dataclass, field

from config import SQL_DIR, connect

QUERY_DIR = SQL_DIR / "queries"


@dataclass(frozen=True)
class Query:
    qid: str
    title: str
    file: str
    defaults: dict = field(default_factory=dict)       # shared defaults
    size_defaults: dict = field(default_factory=dict)  # {"small": {...}, "full": {...}}
    tuned_file: str | None = None                      # equivalent rewrite (same result, faster)

    @property
    def sql(self) -> str:
        """The SQL the app runs: the tuned rewrite when one exists."""
        return load_sql(self.tuned_file or self.file)

    @property
    def original_sql(self) -> str:
        """The proposal's original formulation (what the experiments measure)."""
        return load_sql(self.file)

    def params(self, size: str, **overrides) -> dict:
        return {**self.defaults, **self.size_defaults.get(size, {}), **overrides}


def load_sql(file: str) -> str:
    """Read a .sql file and strip full-line comments (they may contain % signs)."""
    text = (QUERY_DIR / file).read_text(encoding="utf-8")
    lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("--")]
    return "\n".join(lines).strip().rstrip(";")


QUERIES: dict[str, Query] = {q.qid: q for q in [
    Query("Q1", "Top-rated movies in a genre (min. N ratings)", "q01_top_in_genre.sql",
          {"genre": "Sci-Fi", "limit": 20},
          {"small": {"min_ratings": 50}, "full": {"min_ratings": 1000}},
          tuned_file="q01_top_in_genre_tuned.sql"),
    Query("Q2", "A user's most recent ratings", "q02_user_recent.sql",
          {"limit": 20},
          # Heavy raters make the sort visible; chosen from the data (see README).
          {"small": {"user_id": 414}, "full": {"user_id": 175325}}),
    Query("Q3", "Very high ratings since a date, newest first", "q03_recent_high.sql",
          {"min_rating": 4.5, "limit": 50},
          {"small": {"since": "2018-01-01"}, "full": {"since": "2023-01-01"}}),
    Query("Q4", "Ratings per month in a period", "q04_monthly_counts.sql",
          {"start": "2015-01-01", "end": "2016-01-01"}),
    Query("Q5", "Directors (min. K films) with the highest audience rating", "q05_top_directors.sql",
          {"min_films": 5, "limit": 20},
          {"small": {"min_ratings": 100}, "full": {"min_ratings": 10000}},
          tuned_file="q05_top_directors_tuned.sql"),
    Query("Q6", "Actors most often in films earning > M x budget", "q06_profitable_actors.sql",
          {"min_budget": 1_000_000, "multiple": 3, "top_billed": 10, "limit": 20}),
    Query("Q7", "People who loved movie X also loved...", "q07_also_loved.sql",
          {"min_rating": 4.5, "limit": 20},
          # The Matrix has 47k fans >= 4.5 in the full data (huge self-join); Totoro has ~7k.
          {"small": {"movie_id": 2571}, "full": {"movie_id": 5971}}),   # Matrix / My Neighbor Totoro
    Query("Q8", "Where MovieLens and TMDB voters disagree most", "q08_audience_vs_tmdb.sql",
          {"limit": 20},
          {"small": {"min_ratings": 20, "min_votes": 500}, "full": {"min_ratings": 500, "min_votes": 1000}}),
    Query("Q9", "Movies with a tag matching a pattern", "q09_tag_search.sql",
          {"pattern": "%time travel%", "limit": 20}),
    Query("Q10", "Average rating of each genre by release decade", "q10_genre_by_decade.sql",
          tuned_file="q10_genre_by_decade_tuned.sql"),
]}

UPSERT_RATING_SQL = load_sql("upsert_rating.sql")


def run(conn, sql: str, params: dict | None = None) -> tuple[list[str], list[tuple], float]:
    """Execute a query; return (column names, rows, elapsed seconds)."""
    cur = conn.cursor()
    t0 = time.perf_counter()
    cur.execute(sql, params or {})
    rows = cur.fetchall()
    elapsed = time.perf_counter() - t0
    cols = [d[0] for d in cur.description] if cur.description else []
    cur.close()
    return cols, rows, elapsed


def explain(conn, sql: str, params: dict | None = None, analyze: bool = False) -> str:
    """EXPLAIN FORMAT=TREE, or EXPLAIN ANALYZE (which executes the query)."""
    prefix = "EXPLAIN ANALYZE " if analyze else "EXPLAIN FORMAT=TREE "
    cur = conn.cursor()
    cur.execute(prefix + sql, params or {})
    text = "\n".join(row[0] for row in cur.fetchall())
    cur.close()
    return text


def explain_table(conn, sql: str, params: dict | None = None) -> tuple[list[str], list[tuple]]:
    """Traditional tabular EXPLAIN (type / key / rows / Extra columns)."""
    cols, rows, _ = run(conn, "EXPLAIN " + sql, params)
    return cols, rows


def upsert_rating(conn, user_id: int, movie_id: int, rating: float) -> None:
    cur = conn.cursor()
    cur.execute("INSERT IGNORE INTO app_user (user_id) VALUES (%s)", (user_id,))
    cur.execute(UPSERT_RATING_SQL, {"user_id": user_id, "movie_id": movie_id, "rating": rating})
    conn.commit()
    cur.close()


def render(sql: str, params: dict) -> str:
    """Inline parameters for display only (never executed)."""
    def lit(v):
        return f"'{v}'" if isinstance(v, str) else str(v)
    return re.sub(r"%\((\w+)\)s", lambda m: lit(params[m.group(1)]), sql).replace("%%", "%")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", choices=["small", "full"], default="small")
    ap.add_argument("--only", nargs="*", help="query ids, e.g. Q1 Q7")
    ap.add_argument("--rows", type=int, default=5, help="rows to print per query")
    ap.add_argument("--original", action="store_true", help="run the original SQL, not the tuned rewrites")
    args = ap.parse_args()

    conn = connect(args.size)
    for qid, q in QUERIES.items():
        if args.only and qid not in args.only:
            continue
        params = q.params(args.size)
        sql = q.original_sql if args.original else q.sql
        cols, rows, secs = run(conn, sql, params)
        tag = " (tuned SQL)" if q.tuned_file and not args.original else ""
        print(f"\n{qid} {q.title}{tag}  [{len(rows)} rows, {secs:.3f}s]  params={params}")
        print("   ", cols)
        for r in rows[: args.rows]:
            print("   ", tuple(str(v)[:60] for v in r))
    conn.close()


if __name__ == "__main__":
    main()
