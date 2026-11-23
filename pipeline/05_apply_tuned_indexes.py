"""Step 05 (optional): apply or remove the tuned physical design.

The baseline design (PKs, UNIQUE keys, FK indexes) is what the experiments in
experiments/ measure against. The tuned design adds the indexes those
experiments showed to be worthwhile for the workload and the Streamlit app.
Tuned indexes are named tx_* so the experiment runner can detect them (it
refuses to run while they exist, so experiments always start from the baseline).

Usage:
    python pipeline/05_apply_tuned_indexes.py --size full           # add tuned indexes
    python pipeline/05_apply_tuned_indexes.py --size full --drop    # back to baseline
    python pipeline/05_apply_tuned_indexes.py --size full --status
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import connect  # noqa: E402

# (table, index name, columns, justification: experiment ids)
TUNED_INDEXES = [
    ("rating", "tx_rating_movie_rating", "movie_id, rating",
     "Covering index for per-movie aggregation: Q1, Q5, Q8, Q10 (E5, E6, E12, E13). "
     "InnoDB uses it for the movie_id FK and drops the implicit fk_rating_movie index."),
    ("rating", "tx_rating_time_rating", "rated_at, rating",
     "Q3 recent high ratings and Q4 narrow date ranges (E2, E4)."),
]
# Deliberately NOT included: (user_id, rated_at) for Q2. E1 showed no gain on either
# data size. The clustered PK (user_id, movie_id) already stores a user's ratings
# together, and sorting even the heaviest user's 33k rows takes ~40 ms. The index
# would cost ~160 s to build, ~0.8 GB, and extra work on every rating upsert.
# Listed here so --drop removes it if an older run created it.
RETIRED_INDEXES = [("rating", "tx_rating_user_time")]
FK_FALLBACK = ("rating", "fk_rating_movie", "movie_id")


def index_names(cur, table: str) -> set[str]:
    cur.execute("SELECT DISTINCT index_name FROM information_schema.statistics "
                "WHERE table_schema = DATABASE() AND table_name = %s", (table,))
    return {r[0] for r in cur.fetchall()}


def status(cur) -> None:
    cur.execute("SELECT table_name, index_name, GROUP_CONCAT(column_name ORDER BY seq_in_index) "
                "FROM information_schema.statistics WHERE table_schema = DATABASE() "
                "AND table_name IN ('rating', 'tag') GROUP BY table_name, index_name "
                "ORDER BY table_name, index_name")
    for table, name, cols in cur.fetchall():
        print(f"  {table:<7} {name:<26} ({cols})")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", choices=["small", "full"], required=True)
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--drop", action="store_true", help="remove tuned indexes (back to baseline)")
    group.add_argument("--status", action="store_true", help="list indexes on rating/tag")
    args = ap.parse_args()

    conn = connect(args.size, autocommit=True)
    cur = conn.cursor()
    if args.status:
        status(cur)
        return

    if args.drop:
        table, fk_name, col = FK_FALLBACK
        if fk_name not in index_names(cur, table):
            print(f"  CREATE INDEX {fk_name} (FK index must exist before the covering index is dropped)")
            cur.execute(f"CREATE INDEX {fk_name} ON {table} ({col})")
        for table, name in [(t, n) for t, n, _, _ in TUNED_INDEXES] + RETIRED_INDEXES:
            if name in index_names(cur, table):
                print(f"  DROP INDEX {name}")
                cur.execute(f"DROP INDEX {name} ON {table}")
    else:
        for table, name in RETIRED_INDEXES:
            if name in index_names(cur, table):
                print(f"  DROP INDEX {name}  (retired: no measured benefit)")
                cur.execute(f"DROP INDEX {name} ON {table}")
        for table, name, cols, why in TUNED_INDEXES:
            if name in index_names(cur, table):
                print(f"  {name} already exists")
                continue
            t0 = time.perf_counter()
            cur.execute(f"CREATE INDEX {name} ON {table} ({cols})")
            print(f"  CREATE INDEX {name} ON {table} ({cols})  {time.perf_counter() - t0:.1f}s  -- {why}")
        # (movie_id, rating) has movie_id as its prefix, so it can serve the FK on its own;
        # the single-column FK index is then redundant (space + write cost only).
        table, fk_name, _ = FK_FALLBACK
        if fk_name in index_names(cur, table):
            print(f"  DROP INDEX {fk_name}  (redundant: tx_rating_movie_rating serves the FK)")
            cur.execute(f"DROP INDEX {fk_name} ON {table}")
        cur.execute("ANALYZE TABLE rating")
        cur.fetchall()
    print("Indexes now:")
    status(cur)
    conn.close()


if __name__ == "__main__":
    main()
