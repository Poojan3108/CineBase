"""Step 04: (re)build a CineBase database from the files in data/clean/<size>/.

  1. DROP + CREATE DATABASE cinebase_<size> (utf8mb4)
  2. Create tables from sql/schema.sql (primary keys, UNIQUE, CHECK only)
  3. LOAD DATA LOCAL INFILE each table (FK and unique checks off; files are
     already in primary-key order so InnoDB appends to the clustered index)
  4. Verify row counts against data/clean/<size>/_summary.json
  5. Verify referential integrity with anti-joins, then add the foreign keys
     (sql/constraints.sql); InnoDB adds the FK indexes, e.g. rating(movie_id)
  6. ANALYZE TABLE so the optimizer has fresh statistics
Timings and counts are written to results/load_<size>.json.

Usage:
    python pipeline/04_load_mysql.py --size small
    python pipeline/04_load_mysql.py --size full
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import CLEAN_DIR, RESULTS_DIR, SQL_DIR, connect, database_for  # noqa: E402

# Load order (parents first; matters only once FKs exist, but keeps it tidy).
TABLES = ["movie", "genre", "movie_genre", "app_user", "rating", "tag",
          "person", "movie_cast", "movie_crew"]

# (child, column, parent, parent column) - mirrors sql/constraints.sql
FOREIGN_KEYS = [
    ("movie_genre", "movie_id", "movie", "movie_id"),
    ("movie_genre", "genre_id", "genre", "genre_id"),
    ("rating", "user_id", "app_user", "user_id"),
    ("rating", "movie_id", "movie", "movie_id"),
    ("tag", "user_id", "app_user", "user_id"),
    ("tag", "movie_id", "movie", "movie_id"),
    ("movie_cast", "movie_id", "movie", "movie_id"),
    ("movie_cast", "person_id", "person", "person_id"),
    ("movie_crew", "movie_id", "movie", "movie_id"),
    ("movie_crew", "person_id", "person", "person_id"),
]


def sql_statements(path: Path) -> list[str]:
    text = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8"))
    return [s.strip() for s in text.split(";") if s.strip()]


def timed(label: str):
    class _T:
        def __enter__(self):
            self.t = time.perf_counter()
            print(f"  {label} ...", end="", flush=True)
            return self

        def __exit__(self, *exc):
            self.seconds = round(time.perf_counter() - self.t, 2)
            if exc[0] is None:
                print(f" {self.seconds}s")
    return _T()


def load(size: str) -> dict:
    src = CLEAN_DIR / size
    summary = json.loads((src / "_summary.json").read_text(encoding="utf-8"))
    db = database_for(size)
    report: dict = {"size": size, "database": db, "tables": {}, "steps": {}}
    print(f"=== Loading {db} from {src}")
    t_all = time.perf_counter()

    conn = connect()
    cur = conn.cursor()
    cur.execute(f"DROP DATABASE IF EXISTS {db}")
    cur.execute(f"CREATE DATABASE {db} CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
    cur.execute(f"USE {db}")
    cur.execute("SET SESSION time_zone = '+00:00'")
    for stmt in sql_statements(SQL_DIR / "schema.sql"):
        cur.execute(stmt)

    cur.execute("SET SESSION foreign_key_checks = 0")
    cur.execute("SET SESSION unique_checks = 0")
    for table in TABLES:
        path = src / f"{table}.tsv"
        with path.open(encoding="utf-8") as f:
            columns = f.readline().rstrip("\n").split("\t")
        load_sql = (
            f"LOAD DATA LOCAL INFILE '{path.as_posix()}' INTO TABLE {table} "
            "CHARACTER SET utf8mb4 FIELDS TERMINATED BY '\\t' ESCAPED BY '\\\\' "
            "LINES TERMINATED BY '\\n' IGNORE 1 LINES "
            f"({', '.join(columns)})"
        )
        with timed(f"LOAD {table}") as t:
            cur.execute(load_sql)
            loaded = cur.rowcount
            cur.execute("SHOW COUNT(*) WARNINGS")
            n_warn = cur.fetchone()[0]
            cur.execute("SHOW WARNINGS")  # up to max_error_count (1024) messages
            all_warnings = [w[2] for w in cur.fetchall()]
            conn.commit()
        cur.execute(f"SELECT COUNT(*) FROM {table}")
        count = cur.fetchone()[0]
        expected = summary["rows"][table]
        # The UNIQUE key on tag is defined by MySQL's utf8mb4_0900_ai_ci collation, which
        # equates a few characters that the Python de-duplication treats as different
        # (e.g. 'l' and 'ł'). LOAD DATA LOCAL skips such rows with a duplicate-key warning;
        # those are expected and recorded, anything else is an error.
        dup_skipped = sum(1 for w in all_warnings if w.startswith("Duplicate entry"))
        warnings = all_warnings[:5]
        report["tables"][table] = {"rows": count, "expected": expected, "load_seconds": t.seconds,
                                   "warnings": n_warn, "collation_duplicates_skipped": dup_skipped,
                                   "sample_warnings": warnings}
        ok = count == expected or (count + dup_skipped == expected and dup_skipped == n_warn)
        status = "OK" if count == expected else (
            f"OK ({dup_skipped} collation duplicates skipped)" if ok else "MISMATCH")
        print(f"    {count:,} rows (expected {expected:,}) {status}; {n_warn} warnings")
        for w in warnings:
            print(f"      warning: {w}")
        if not ok:
            raise SystemExit(f"Row count mismatch in {table}")
    cur.execute("SET SESSION unique_checks = 1")

    with timed("referential-integrity check") as t:
        orphans = {}
        for child, col, parent, pcol in FOREIGN_KEYS:
            cur.execute(f"SELECT COUNT(*) FROM {child} c LEFT JOIN {parent} p ON p.{pcol} = c.{col} "
                        f"WHERE p.{pcol} IS NULL")
            n = cur.fetchone()[0]
            if n:
                orphans[f"{child}.{col}"] = n
    report["steps"]["integrity_check_seconds"] = t.seconds
    if orphans:
        raise SystemExit(f"Orphan rows found, not adding FKs: {orphans}")

    # Integrity verified above, so the FK DDL can skip re-validation.
    with timed("add foreign keys + FK indexes") as t:
        for stmt in sql_statements(SQL_DIR / "constraints.sql"):
            cur.execute(stmt)
    report["steps"]["add_foreign_keys_seconds"] = t.seconds
    cur.execute("SET SESSION foreign_key_checks = 1")

    with timed("ANALYZE TABLE") as t:
        cur.execute(f"ANALYZE TABLE {', '.join(TABLES)}")
        cur.fetchall()
    report["steps"]["analyze_seconds"] = t.seconds

    cur.execute(
        "SELECT table_name, ROUND(data_length/1048576, 1), ROUND(index_length/1048576, 1) "
        "FROM information_schema.tables WHERE table_schema = %s", (db,))
    for name, data_mb, index_mb in cur.fetchall():
        report["tables"][name].update(data_mb=float(data_mb), index_mb=float(index_mb))
    conn.close()

    report["total_seconds"] = round(time.perf_counter() - t_all, 1)
    RESULTS_DIR.mkdir(exist_ok=True)
    (RESULTS_DIR / f"load_{size}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"\n  {'table':<12}{'rows':>14}{'data MB':>10}{'index MB':>10}{'load s':>9}")
    for name, t in report["tables"].items():
        print(f"  {name:<12}{t['rows']:>14,}{t['data_mb']:>10}{t['index_mb']:>10}{t['load_seconds']:>9}")
    print(f"  total {report['total_seconds']}s")
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", choices=["small", "full", "both"], default="small")
    args = ap.parse_args()
    for size in (["small", "full"] if args.size == "both" else [args.size]):
        load(size)


if __name__ == "__main__":
    main()
