# CineBase

A MySQL database that combines MovieLens 32M ratings with TMDB film metadata.
It is used to study how indexing, sorting and join choices change MySQL query
execution. DSCI 551, Fall 2026 course project.

## Setup

1. Python 3.11+ virtual environment:
   ```
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
2. MySQL 8.0 one-time setup (Administrator PowerShell). This sets the buffer
   pool to 4G, the redo log to 2G and local_infile=1, creates the `cinebase`
   user and writes `.env`:
   ```
   powershell -ExecutionPolicy Bypass -File setup\setup_mysql.ps1
   .venv\Scripts\python setup\check_mysql.py
   ```
3. Put your TMDB API Read Access Token in `.env` as `TMDB_READ_TOKEN=`.

## Pipeline

| Step | Script | Output |
|---|---|---|
| 01 | `pipeline/01_download_movielens.py` | `data/raw/ml-latest-small`, `data/raw/ml-32m` |
| 02 | `pipeline/02_fetch_tmdb.py` | `data/tmdb_cache/*.json` |
| 03 | `pipeline/03_transform.py` | `data/clean/{small,full}/*.tsv` |
| 04 | `pipeline/04_load_mysql.py` | databases `cinebase_small`, `cinebase_full` (baseline design) |
| 05 | `pipeline/05_apply_tuned_indexes.py --size full` | tuned `tx_*` indexes (`--drop` returns to baseline) |

`python run_all.py --size small` runs steps 01–04 in one go.

## Workload and experiments

```powershell
python queries.py --size full                 # run Q1-Q10 (tuned SQL); --original for the original SQL
python pipeline/05_apply_tuned_indexes.py --size full --drop        # experiments need the baseline
python experiments/run_experiments.py --size full --skip-done       # about 3 h on full; resumable
python pipeline/05_apply_tuned_indexes.py --size full               # tuned design for the app
```

The results are in `results/experiments_<size>.csv`, with per-variant plans in `results/plans/<size>/`.
**`results/FINDINGS.md` summarises every experiment** and the final tuned design.

## App

```powershell
streamlit run app/streamlit_app.py
```

Use the sidebar to switch between the small and full databases. Query Lab runs any workload query with EXPLAIN / EXPLAIN ANALYZE, compares the original SQL with the tuned rewrite, and charts the experiment results.

## Data attribution

This product uses the TMDB API but is not endorsed or certified by TMDB.
MovieLens data: F. Maxwell Harper and Joseph A. Konstan. 2015. The MovieLens
Datasets: History and Context. ACM TiiS 5, 4. MovieLens data is not
redistributed in this repository.
