"""Query lab: run any workload query, show its plan, and browse experiment results."""
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

from charts import timing_bars
from db import connection, current_size, query, timing
from queries import QUERIES, explain, render

ROOT = Path(__file__).resolve().parents[2]
size = current_size()
st.header("Query lab")
st.caption(f"Run a workload query live against **cinebase_{size}** and inspect how MySQL executes it.")

qid = st.selectbox("Query", list(QUERIES), format_func=lambda k: f"{k} — {QUERIES[k].title}")
q = QUERIES[qid]
defaults = q.params(size)

# ---- parameters -----------------------------------------------------------------------
params = {}
if defaults:
    cols = st.columns(min(len(defaults), 4))
    for i, (name, value) in enumerate(defaults.items()):
        col = cols[i % len(cols)]
        key = f"lab_{qid}_{size}_{name}"
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            params[name] = col.text_input(name, str(value), key=key)
        elif isinstance(value, int):
            params[name] = int(col.number_input(name, value=value, step=1, key=key))
        else:
            params[name] = float(col.number_input(name, value=value, step=0.5, key=key))

sql = q.sql
if q.tuned_file:
    version = st.radio("SQL version", ["Tuned rewrite", "Original"], horizontal=True, key=f"lab_{qid}_version",
                       help="Both return identical rows. The tuned rewrite aggregates on the integer movie_id "
                            "(or per movie first), so MySQL can stream the GROUP BY. See results/FINDINGS.md.")
    if version == "Original":
        sql = q.original_sql

st.code(render(sql, params), language="sql")

b1, b2, b3, _ = st.columns([1, 1, 1.4, 3])
run_clicked = b1.button("▶ Run", type="primary")
explain_clicked = b2.button("EXPLAIN")
analyze_clicked = b3.button("EXPLAIN ANALYZE", help="Executes the query and reports actual rows and time "
                                                     "for each step of the plan.")

if run_clicked:
    with st.spinner("Running..."):
        df, secs = query(sql, params)
    timing(secs)
    st.dataframe(df, hide_index=True, width="stretch")

if explain_clicked or analyze_clicked:
    conn = connection()
    try:
        cur = conn.cursor()
        cur.execute("EXPLAIN " + sql, params)
        tab = pd.DataFrame(cur.fetchall(), columns=[d[0] for d in cur.description])
        cur.close()
        st.markdown("**EXPLAIN** — access type (`ALL` = full scan, `ref`/`eq_ref`/`range` = index), "
                    "chosen key, estimated rows, and Extra (e.g. *Using filesort*, *Using index*)")
        st.dataframe(tab, hide_index=True, width="stretch")
        with st.spinner("EXPLAIN ANALYZE executes the query..." if analyze_clicked else "Planning..."):
            tree = explain(conn, sql, params, analyze=analyze_clicked)
        st.markdown("**EXPLAIN ANALYZE**" if analyze_clicked else "**EXPLAIN FORMAT=TREE**")
        st.code(tree, language="text")
    finally:
        conn.close()

# ---- experiment results -------------------------------------------------------------------
st.divider()
st.subheader("Physical-design experiments")
csv_path = ROOT / "results" / f"experiments_{size}.csv"
if not csv_path.exists():
    st.info(f"No experiment results yet for {size}. Run `python experiments/run_experiments.py --size {size}`.")
    st.stop()

sys.path.insert(0, str(ROOT / "experiments"))
from definitions import EXPERIMENTS_BY_ID  # noqa: E402

res = pd.read_csv(csv_path)
exp_ids = list(dict.fromkeys(res["experiment"]))
eid = st.selectbox("Experiment", exp_ids,
                   format_func=lambda e: f"{e} — {EXPERIMENTS_BY_ID[e].title}" if e in EXPERIMENTS_BY_ID else e)
exp = EXPERIMENTS_BY_ID.get(eid)
if exp:
    st.caption(exp.question)
sub = res[res["experiment"] == eid].sort_values("variant_no")
ok = sub[sub["error"].isna() | (sub["error"] == "")]
if not ok.empty:
    st.altair_chart(timing_bars(ok[["variant", "median_s"]]), width="stretch")
show = ["variant", "median_s", "keys_used", "access_types", "uses_filesort", "hash_join",
        "st_Handler_read_next", "st_Handler_read_rnd_next", "st_Handler_read_key",
        "st_Sort_merge_passes", "st_Sort_rows", "index_build_s", "error"]
st.dataframe(sub[[c for c in show if c in sub.columns]], hide_index=True, width="stretch",
             column_config={"median_s": st.column_config.NumberColumn("median (s)", format="%.4f")})
st.caption("Handler_read_next ≈ index entries read in order; Handler_read_rnd_next ≈ rows read by a full "
           "scan; Handler_read_key ≈ index lookups; Sort_merge_passes > 0 means an external merge sort.")

variant_no = st.selectbox("Show full plan for variant", sub["variant_no"].tolist(),
                          format_func=lambda n: sub.loc[sub["variant_no"] == n, "variant"].iloc[0])
plan = ROOT / "results" / "plans" / size / f"{eid}_{variant_no}.txt"
if plan.exists():
    st.code(plan.read_text(encoding="utf-8"), language="text")
