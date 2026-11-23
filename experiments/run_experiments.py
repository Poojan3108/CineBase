"""Run the physical-design experiments and record plans, timings and counters.

For every experiment variant:
  1. apply setup DDL (CREATE INDEX ...) and ANALYZE TABLE
  2. capture EXPLAIN (tabular), EXPLAIN FORMAT=TREE and EXPLAIN ANALYZE
  3. 1 warm-up run, then N timed runs (median reported; N=3 if the warm-up
     took > 10 s, N=1 if > 60 s)
  4. session status deltas for one run: Handler_read_*, Sort_*, Created_tmp_*
  5. restore the baseline physical design (FK indexes present, no ix_* indexes)

Outputs:
  results/experiments_<size>.csv            one row per variant
  results/plans/<size>/<eid>_<n>.txt         full plans per variant

Usage:
    python experiments/run_experiments.py --size small
    python experiments/run_experiments.py --size full --only E1 E2
"""
from __future__ import annotations

import argparse
import csv
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import RESULTS_DIR, connect  # noqa: E402
from definitions import EXPERIMENTS, Experiment, Variant  # noqa: E402
from queries import explain, explain_table, render  # noqa: E402

STATUS_VARS = ["Handler_read_first", "Handler_read_key", "Handler_read_last", "Handler_read_next",
               "Handler_read_prev", "Handler_read_rnd", "Handler_read_rnd_next",
               "Sort_merge_passes", "Sort_range", "Sort_rows", "Sort_scan",
               "Created_tmp_tables", "Created_tmp_disk_tables", "Select_full_join", "Select_scan"]
MAX_EXEC_MS = 600_000   # per-statement guard (SELECT only)


def session_status(cur) -> dict[str, int]:
    cur.execute("SHOW SESSION STATUS WHERE Variable_name IN (%s)" % ",".join(["%s"] * len(STATUS_VARS)),
                STATUS_VARS)
    return {k: int(v) for k, v in cur.fetchall()}


def execute_and_drain(cur, sql: str, params: dict) -> tuple[float, int]:
    t0 = time.perf_counter()
    cur.execute(sql, params)
    n = len(cur.fetchall())
    return time.perf_counter() - t0, n


BASELINE_FK_INDEXES = [("rating", "fk_rating_movie", "movie_id"), ("tag", "fk_tag_movie", "movie_id")]


def restore_baseline(cur, keep: set[str] = frozenset()) -> list[str]:
    """Return rating/tag to the baseline physical design.

    Experiment indexes are all named ix_*. Note: when an experiment index such as
    (movie_id, rating) can serve a foreign key, InnoDB silently DROPS the implicit FK
    index (fk_rating_movie) and then refuses to drop the experiment index. So the FK
    index is recreated first, and only then are ix_* indexes dropped.
    Returns the DDL that was executed (empty when already at baseline).
    """
    done = []
    for table, fk_index, column in BASELINE_FK_INDEXES:
        cur.execute(f"SELECT DISTINCT index_name FROM information_schema.statistics "
                    f"WHERE table_schema = DATABASE() AND table_name = %s", (table,))
        names = {r[0] for r in cur.fetchall()}
        if fk_index not in names:
            done.append(f"CREATE INDEX {fk_index} ON {table} ({column})")
            cur.execute(done[-1])
        for name in sorted(n for n in names if n.startswith("ix_") and n not in keep):
            done.append(f"DROP INDEX {name} ON {table}")
            cur.execute(done[-1])
    return done


def shared_indexes(exp: Experiment) -> set[str]:
    return {stmt.split()[2] for stmt in exp.shared_setup if stmt.upper().startswith("CREATE INDEX")}


def tables_in(ddl: list[str]) -> set[str]:
    return {stmt.split(" ON ")[1].split()[0] for stmt in ddl if " ON " in stmt}


def run_variant(conn, size: str, exp: Experiment, idx: int, v: Variant, runs: int, plan_dir: Path) -> dict:
    cur = conn.cursor()
    sql = v.rewrite(exp.base_sql()) if v.rewrite else exp.base_sql()
    params = {**exp.base_params(size), **v.params}
    row = {"size": size, "experiment": exp.eid, "variant_no": idx, "variant": v.label,
           "query": exp.qid, "params": params}

    ddl_seconds = 0.0
    t0 = time.perf_counter()
    for stmt in v.setup:
        cur.execute(stmt)
    for table in tables_in(v.setup):
        cur.execute(f"ANALYZE TABLE {table}")
        cur.fetchall()
    ddl_seconds = time.perf_counter() - t0
    row["index_build_s"] = round(ddl_seconds, 2)
    cur.execute("SELECT table_name, GROUP_CONCAT(DISTINCT index_name ORDER BY index_name) "
                "FROM information_schema.statistics WHERE table_schema = DATABASE() "
                "AND table_name IN ('rating', 'tag') GROUP BY table_name")
    row["indexes"] = "; ".join(f"{t}: {names}" for t, names in cur.fetchall())

    defaults = {}
    for var, value in v.session.items():
        cur.execute(f"SELECT @@SESSION.{var}")
        defaults[var] = cur.fetchone()[0]
        cur.execute(f"SET SESSION {var} = %s", (value,))

    try:
        cols, rows = explain_table(conn, sql, params)
        tree = explain(conn, sql, params)
        first = dict(zip(cols, rows[0]))
        row["access_types"] = " | ".join(f"{dict(zip(cols, r))['table']}:{dict(zip(cols, r))['type']}"
                                          for r in rows)
        row["keys_used"] = " | ".join(str(dict(zip(cols, r))["key"]) for r in rows)
        row["extra_first"] = first.get("Extra")
        row["est_rows_first"] = first.get("rows")
        row["uses_filesort"] = any("filesort" in str(dict(zip(cols, r)).get("Extra") or "") for r in rows)
        row["hash_join"] = "hash join" in tree.lower()

        warm_s, n_rows = execute_and_drain(cur, sql, params)
        # Slow variants: fewer repetitions (EXPLAIN ANALYZE below executes it once more).
        n = runs if warm_s < 10 else (min(runs, 3) if warm_s < 60 else 1)
        before = session_status(cur)
        times = []  # warm-up run excluded
        for i in range(n):
            t, _ = execute_and_drain(cur, sql, params)
            times.append(t)
            if i == 0:
                after = session_status(cur)
        row.update({f"st_{k}": after[k] - before[k] for k in STATUS_VARS})
        row["rows_returned"] = n_rows
        row["warmup_s"] = round(warm_s, 4)
        row["runs"] = n
        row["median_s"] = round(statistics.median(times), 4)
        row["min_s"] = round(min(times), 4)
        row["max_s"] = round(max(times), 4)

        analyze = explain(conn, sql, params, analyze=True)
        tabular = "\n".join("  " + " | ".join(f"{c}={val}" for c, val in zip(cols, r)) for r in rows)
        (plan_dir / f"{exp.eid}_{idx}.txt").write_text(
            f"{exp.eid} [{size}] {exp.title}\nVariant {idx}: {v.label}\n"
            f"Question: {exp.question}\nSession: {v.session or '-'}\nIndexes: {v.setup or '-'}\n\n"
            f"-- SQL\n{render(sql, params)}\n\n-- EXPLAIN\n{tabular}\n\n"
            f"-- EXPLAIN FORMAT=TREE\n{tree}\n\n-- EXPLAIN ANALYZE\n{analyze}\n\n"
            f"-- timings (s): {[round(t, 4) for t in times]}  median={row['median_s']}\n",
            encoding="utf-8")
        row["error"] = ""
    except Exception as e:  # keep going; record failure (e.g. max_execution_time)
        row["error"] = f"{type(e).__name__}: {e}"
        print(f"      ERROR {row['error']}")
    finally:
        for var, value in defaults.items():
            cur.execute(f"SET SESSION {var} = %s", (value,))
        restore_baseline(cur, keep=shared_indexes(exp))  # replaces per-variant teardown
        cur.close()
    return row


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", choices=["small", "full"], required=True)
    ap.add_argument("--only", nargs="*", help="experiment ids, e.g. E1 E5")
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--skip-done", action="store_true",
                    help="resume: skip experiments whose variants are all in the results CSV")
    args = ap.parse_args()

    conn = connect(args.size, autocommit=True)
    cur = conn.cursor()
    cur.execute(f"SET SESSION max_execution_time = {MAX_EXEC_MS}")
    cur.execute("SELECT VERSION(), @@innodb_buffer_pool_size")
    version, bp = cur.fetchone()
    cur.execute("SELECT DISTINCT index_name FROM information_schema.statistics "
                "WHERE table_schema = DATABASE() AND index_name LIKE 'tx\\_%'")
    tuned = [r[0] for r in cur.fetchall()]
    if tuned:
        raise SystemExit(f"Tuned indexes present ({', '.join(tuned)}); experiments must start from the "
                         f"baseline. Run: python pipeline/05_apply_tuned_indexes.py --size {args.size} --drop")
    fixed = restore_baseline(cur)
    if fixed:
        print(f"Restored baseline physical design: {fixed}")
    cur.close()

    plan_dir = RESULTS_DIR / "plans" / args.size
    plan_dir.mkdir(parents=True, exist_ok=True)
    out_csv = RESULTS_DIR / f"experiments_{args.size}.csv"

    selected = [e for e in EXPERIMENTS if (not args.only or e.eid in args.only) and args.size in e.sizes]
    print(f"MySQL {version}, buffer pool {int(bp) / 2**30:.1f} GiB, {len(selected)} experiments on {args.size}")

    previous = []
    if out_csv.exists():
        with out_csv.open(newline="", encoding="utf-8") as f:
            previous = list(csv.DictReader(f))
    if args.skip_done:
        done = {e.eid for e in selected
                if sum(1 for r in previous if r["experiment"] == e.eid and not r.get("error"))
                == len(e.variants)}
        if done:
            print(f"Skipping experiments already complete in {out_csv.name}: {sorted(done)}")
        selected = [e for e in selected if e.eid not in done]
    # Keep earlier results for experiments not re-run this time.
    existing = [r for r in previous if r["experiment"] not in {e.eid for e in selected}]

    def write_csv(rows: list[dict]) -> None:
        """Rewritten after every variant, so an interrupted run loses nothing."""
        fields = list(dict.fromkeys(k for r in rows for k in r))
        tmp = out_csv.with_suffix(".csv.tmp")
        with tmp.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
        tmp.replace(out_csv)

    results = []
    for exp in selected:
        if exp.shared_setup:
            c = conn.cursor()
            t0 = time.perf_counter()
            for stmt in exp.shared_setup:
                c.execute(stmt)
            for table in tables_in(exp.shared_setup):
                c.execute(f"ANALYZE TABLE {table}")
                c.fetchall()
            print(f"  shared setup {exp.shared_setup} {time.perf_counter() - t0:.1f}s")
            c.close()
        print(f"\n{exp.eid}: {exp.title}")
        for i, v in enumerate(exp.variants, 1):
            r = run_variant(conn, args.size, exp, i, v, args.runs, plan_dir)
            r["run_at"] = datetime.now().isoformat(timespec="seconds")
            results.append(r)
            write_csv(existing + results)
            if not r["error"]:
                print(f"  {i}. {v.label:<45} median {r['median_s']:>9.4f}s  "
                      f"keys={r['keys_used']}  filesort={r['uses_filesort']}  "
                      f"merge_passes={r['st_Sort_merge_passes']}")
        if exp.shared_setup:
            c = conn.cursor()
            restore_baseline(c)
            c.close()
    conn.close()

    write_csv(existing + results)
    print(f"\nWrote {out_csv} and plans in {plan_dir}")


if __name__ == "__main__":
    main()
