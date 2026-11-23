"""Physical-design experiments from proposal section F.

Each Experiment runs one query under several Variants. A variant may:
  * create indexes (named ix_*) before running; the runner restores the baseline after
  * override query parameters (e.g. to change predicate selectivity)
  * set session variables (e.g. sort_buffer_size)
  * rewrite the SQL (IGNORE INDEX, optimizer hints)

Baseline physical design = PKs + UNIQUE keys + FK indexes (sql/constraints.sql).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from queries import QUERIES, load_sql


@dataclass
class Variant:
    label: str
    setup: list[str] = field(default_factory=list)       # DDL run before (indexes)
    params: dict = field(default_factory=dict)           # overrides on query params
    session: dict = field(default_factory=dict)          # SET SESSION var = value
    rewrite: Callable[[str], str] | None = None          # SQL rewrite


@dataclass
class Experiment:
    eid: str
    title: str
    qid: str                    # workload query (or "custom")
    question: str               # what the experiment tests
    variants: list[Variant]
    sql: str | None = None      # custom SQL (when qid == "custom")
    defaults: dict = field(default_factory=dict)
    sizes: tuple[str, ...] = ("small", "full")
    shared_setup: list[str] = field(default_factory=list)  # ix_* indexes kept for all variants

    def base_sql(self) -> str:
        # Experiments measure the original formulations, not the tuned rewrites.
        return self.sql if self.sql else QUERIES[self.qid].original_sql

    def base_params(self, size: str) -> dict:
        base = QUERIES[self.qid].params(size) if self.qid in QUERIES else {}
        return {**base, **self.defaults}


def with_index(label: str, table: str, name: str, cols: str, **kw) -> Variant:
    # Teardown is done by run_experiments.restore_baseline(), which also handles
    # InnoDB replacing the implicit FK index when an experiment index can serve the FK.
    return Variant(label, setup=[f"CREATE INDEX {name} ON {table} ({cols})"], **kw)


def hint(text: str) -> Callable[[str], str]:
    """Insert an optimizer hint after the first SELECT."""
    return lambda sql: sql.replace("SELECT", f"SELECT /*+ {text} */", 1)


def replace(old: str, new: str) -> Callable[[str], str]:
    def f(sql: str) -> str:
        assert old in sql, f"rewrite target not found: {old!r}"
        return sql.replace(old, new, 1)
    return f


# --------------------------------------------------------------------------- sorting query
# A large ORDER BY whose result is consumed by LIMIT/OFFSET: MySQL must sort
# ~all matching rows (offset too large for the priority-queue optimisation),
# but only 10 rows cross the network, so timing reflects the sort itself.
LARGE_SORT_SQL = """
SELECT r.user_id, r.movie_id, r.rating, r.rated_at
FROM rating r
WHERE r.rated_at >= %(since)s
ORDER BY r.rating DESC, r.rated_at DESC
LIMIT 10 OFFSET %(offset)s
""".strip()


# Q3's two range predicates, counted server-side (no rows sent to the client).
SELECTIVITY_SQL = """
SELECT COUNT(*) AS n_matching
FROM rating r
WHERE r.rating   >= %(min_rating)s
  AND r.rated_at >= %(since)s
""".strip()


EXPERIMENTS: list[Experiment] = [
    # ---------------------------------------------------------------- indexing + sorting
    Experiment(
        "E1", "Q2 user history: PK + filesort vs (user_id, rated_at)", "Q2",
        "Does a composite index return a user's rows already in time order, removing the sort?",
        [
            Variant("PK only (filesort)"),
            with_index("INDEX(user_id, rated_at)", "rating", "ix_rating_user_time", "user_id, rated_at"),
        ],
    ),
    Experiment(
        "E2", "Q3 high recent ratings: five index alternatives", "Q3",
        "Which single-column or composite index serves two range predicates + ORDER BY best?",
        [
            Variant("no index"),
            with_index("INDEX(rating)", "rating", "ix_r", "rating"),
            with_index("INDEX(rated_at)", "rating", "ix_t", "rated_at"),
            with_index("INDEX(rating, rated_at)", "rating", "ix_rt", "rating, rated_at"),
            with_index("INDEX(rated_at, rating)", "rating", "ix_tr", "rated_at, rating"),
        ],
    ),
    Experiment(
        "E3", "Q3 predicates: selectivity sweep, index range scan vs full scan", "custom",
        "As the date range widens, when does a full scan beat the rated_at index (one clustered "
        "lookup per matching entry), and does the optimizer switch at the right point? Rows are "
        "counted inside MySQL so client transfer does not distort the timing.",
        [
            Variant(f"since {d}: {mode}", params={"since": d}, rewrite=rw)
            for d in ["2023-06-01", "2022-01-01", "2020-01-01", "2015-01-01", "2005-01-01", "1995-01-01"]
            for mode, rw in [("optimizer's choice", None),
                             ("FORCE INDEX", replace("FROM rating r", "FROM rating r FORCE INDEX (ix_t)")),
                             ("full scan", replace("FROM rating r", "FROM rating r IGNORE INDEX (ix_t)"))]
        ],
        sql=SELECTIVITY_SQL,
        defaults={"min_rating": 4.5},
        sizes=("full",),
        shared_setup=["CREATE INDEX ix_t ON rating (rated_at)"],
    ),
    Experiment(
        "E4", "Q4 monthly counts: narrow vs wide range, with/without INDEX(rated_at)", "Q4",
        "Narrow ranges should use the index; wide ranges should prefer a full scan.",
        [
            Variant("no index, 1 month", params={"start": "2015-06-01", "end": "2015-07-01"}),
            Variant("no index, 10 years", params={"start": "2005-01-01", "end": "2015-01-01"}),
            with_index("INDEX(rated_at), 1 month", "rating", "ix_t", "rated_at",
                       params={"start": "2015-06-01", "end": "2015-07-01"}),
            with_index("INDEX(rated_at), 10 years", "rating", "ix_t", "rated_at",
                       params={"start": "2005-01-01", "end": "2015-01-01"}),
            with_index("INDEX(rated_at), 10 years, FORCE INDEX", "rating", "ix_t", "rated_at",
                       params={"start": "2005-01-01", "end": "2015-01-01"},
                       rewrite=replace("FROM rating r", "FROM rating r FORCE INDEX (ix_t)")),
        ],
    ),
    Experiment(
        "E5", "Q1 genre top list: FK index vs covering (movie_id, rating)", "Q1",
        "Can aggregation read only the index instead of looking up each clustered row?",
        [
            Variant("FK index rating(movie_id)"),
            with_index("covering INDEX(movie_id, rating)", "rating", "ix_rating_movie_cov", "movie_id, rating"),
        ],
    ),
    Experiment(
        "E6", "Q5 directors: FK index vs covering (movie_id, rating)", "Q5",
        "Same covering-index idea on a larger 4-way join + aggregation.",
        [
            Variant("FK index rating(movie_id)"),
            with_index("covering INDEX(movie_id, rating)", "rating", "ix_rating_movie_cov", "movie_id, rating"),
        ],
    ),
    Experiment(
        "E12", "Q8 per-movie averages: FK index vs covering (movie_id, rating)", "Q8",
        "GROUP BY movie_id over all ratings: walking the FK index costs one clustered-index lookup "
        "per rating; a covering index reads only the index.",
        [
            Variant("FK index rating(movie_id)"),
            Variant("FK index ignored (full scan + temp table)",
                    rewrite=replace("FROM rating\n", "FROM rating IGNORE INDEX (fk_rating_movie)\n")),
            with_index("covering INDEX(movie_id, rating)", "rating", "ix_rating_movie_cov", "movie_id, rating"),
        ],
    ),
    Experiment(
        "E13", "Q10 genre x decade: index nested-loop vs covering index vs hash join", "Q10",
        "Driving from movie_genre costs ~74M FK-index lookups on the full data; does a covering "
        "index or one hash-join pass over rating do better?",
        [
            Variant("index nested-loop (FK index)"),
            with_index("covering INDEX(movie_id, rating)", "rating", "ix_rating_movie_cov", "movie_id, rating"),
            Variant("hash join (IGNORE INDEX)",
                    rewrite=replace("FROM rating r\n", "FROM rating r IGNORE INDEX (fk_rating_movie)\n")),
        ],
    ),
    Experiment(
        "E7", "Q9 tag search: prefix vs substring LIKE", "Q9",
        "LIKE 'x%' can range-scan an index on tag_text; LIKE '%x%' cannot.",
        [
            Variant("no index, prefix 'time travel%'", params={"pattern": "time travel%"}),
            Variant("no index, substring '%time travel%'", params={"pattern": "%time travel%"}),
            with_index("INDEX(tag_text), prefix", "tag", "ix_tag_text", "tag_text",
                       params={"pattern": "time travel%"}),
            with_index("INDEX(tag_text), substring", "tag", "ix_tag_text", "tag_text",
                       params={"pattern": "%time travel%"}),
        ],
    ),
    Experiment(
        "E8", "Large ORDER BY: small vs large sort_buffer_size", "custom",
        "When does MySQL switch from in-memory sort to external merge sort (Sort_merge_passes)?",
        [
            Variant("sort_buffer 32 KB", session={"sort_buffer_size": 32 * 1024}),
            Variant("sort_buffer 256 KB (default)", session={"sort_buffer_size": 256 * 1024}),
            Variant("sort_buffer 8 MB", session={"sort_buffer_size": 8 * 1024 * 1024}),
            Variant("sort_buffer 256 MB", session={"sort_buffer_size": 256 * 1024 * 1024}),
        ],
        sql=LARGE_SORT_SQL,
        defaults={"since": "2015-01-01", "offset": 1_000_000},
    ),
    # ---------------------------------------------------------------- joins
    Experiment(
        "E9", "Q1 join algorithm: index nested-loop vs hash join", "Q1",
        "Without the FK index MySQL must hash-join the 32M-row rating table.",
        [
            Variant("index nested-loop (FK index)"),
            Variant("hash join (IGNORE INDEX)",
                    rewrite=replace("JOIN rating r ", "JOIN rating r IGNORE INDEX (fk_rating_movie) ")),
        ],
    ),
    Experiment(
        "E10", "Q7 self-join: index nested-loop vs hash join", "Q7",
        "r2 is reached through the PK prefix user_id; ignoring it forces a hash join.",
        [
            Variant("index nested-loop (PK user_id prefix)"),
            Variant("hash join (IGNORE INDEX for r2)",
                    rewrite=replace("JOIN rating r2 ", "JOIN rating r2 IGNORE INDEX (PRIMARY) ")),
        ],
    ),
    Experiment(
        "E11", "Q1 join order: small vs large genre, optimizer vs forced order", "Q1",
        "Does MySQL drive the join from the small filtered table, and what if we force rating first?",
        [
            Variant("Film-Noir (small), optimizer order", params={"genre": "Film-Noir"}),
            Variant("Drama (large), optimizer order", params={"genre": "Drama"}),
            Variant("Film-Noir, forced rating-first", params={"genre": "Film-Noir"},
                    rewrite=hint("JOIN_ORDER(r, mg, g, m)")),
            Variant("Drama, forced rating-first", params={"genre": "Drama"},
                    rewrite=hint("JOIN_ORDER(r, mg, g, m)")),
        ],
    ),
]

EXPERIMENTS_BY_ID = {e.eid: e for e in EXPERIMENTS}

__all__ = ["EXPERIMENTS", "EXPERIMENTS_BY_ID", "Experiment", "Variant", "load_sql"]
