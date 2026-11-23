"""Step 02: fetch TMDB metadata + credits for the most-rated MovieLens movies.

Selection: movies from ml-32m that have a tmdbId, ordered by number of
ratings (top TMDB_TOP_N, default 20,000), plus every ml-latest-small movie
with a tmdbId so the small database has the same metadata coverage.

For each movie: GET /3/movie/{tmdb_id}?append_to_response=credits
  * throttled to --rate requests/second (default 20; TMDB allows ~40-50/s)
  * retried with exponential backoff on 429 / 5xx / network errors
  * every successful response is cached as data/tmdb_cache/movie/{id}.json;
    404s are recorded as data/tmdb_cache/missing/{id}.json
  * already-cached ids are skipped, so the run is resumable and repeatable

Usage:
    python pipeline/02_fetch_tmdb.py               # fetch everything not cached
    python pipeline/02_fetch_tmdb.py --limit 50    # quick test
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
import requests
from tqdm import tqdm

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import DATASETS, RAW_DIR, TMDB_CACHE_DIR, TMDB_READ_TOKEN, TMDB_TOP_N  # noqa: E402

API = "https://api.themoviedb.org/3/movie/{id}"
MOVIE_DIR = TMDB_CACHE_DIR / "movie"
MISSING_DIR = TMDB_CACHE_DIR / "missing"
SELECTION_CSV = TMDB_CACHE_DIR / "selection.csv"
MAX_ATTEMPTS = 6


class RateLimiter:
    """Simple thread-safe limiter: at most `rate` request starts per second."""

    def __init__(self, rate: float):
        self.interval = 1.0 / rate
        self.lock = threading.Lock()
        self.next_time = time.monotonic()

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            if self.next_time > now:
                time.sleep(self.next_time - now)
                now = self.next_time
            self.next_time = now + self.interval


def build_selection(top_n: int) -> pd.DataFrame:
    """Return movieId, tmdbId, n_ratings for the movies to fetch."""
    full_dir = RAW_DIR / DATASETS["full"]["folder"]
    small_dir = RAW_DIR / DATASETS["small"]["folder"]

    print("Counting ratings per movie in ml-32m (reads 32M rows)...")
    counts = (
        pd.read_csv(full_dir / "ratings.csv", usecols=["movieId"], dtype={"movieId": "int32"})
        ["movieId"].value_counts().rename("n_ratings")
    )
    links = pd.read_csv(full_dir / "links.csv", dtype={"tmdbId": "Int64"})
    links = links.dropna(subset=["tmdbId"]).join(counts, on="movieId")
    links["n_ratings"] = links["n_ratings"].fillna(0).astype(int)
    links = links.sort_values(["n_ratings", "movieId"], ascending=[False, True])

    top = links.head(top_n)
    small_ids = pd.read_csv(small_dir / "links.csv", usecols=["movieId"])["movieId"]
    extra = links[links["movieId"].isin(small_ids) & ~links["movieId"].isin(top["movieId"])]
    sel = pd.concat([top.assign(reason="top_n"), extra.assign(reason="small_dataset")])
    # A few MovieLens movies share a tmdbId; fetch each tmdbId once.
    sel = sel[["movieId", "tmdbId", "n_ratings", "reason"]].reset_index(drop=True)
    print(f"Selected {len(top):,} top-rated + {len(extra):,} extra (small dataset) "
          f"= {len(sel):,} movies, {sel['tmdbId'].nunique():,} distinct tmdb ids")
    return sel


def fetch_one(session: requests.Session, limiter: RateLimiter, tmdb_id: int) -> str:
    """Fetch one movie; returns 'ok', 'missing', or 'error:<detail>'."""
    for attempt in range(MAX_ATTEMPTS):
        limiter.wait()
        try:
            r = session.get(API.format(id=tmdb_id),
                            params={"append_to_response": "credits"}, timeout=30)
        except requests.RequestException as e:
            detail = type(e).__name__
        else:
            if r.status_code == 200:
                tmp = MOVIE_DIR / f"{tmdb_id}.json.part"
                tmp.write_text(r.text, encoding="utf-8")
                tmp.replace(MOVIE_DIR / f"{tmdb_id}.json")
                return "ok"
            if r.status_code == 404:
                (MISSING_DIR / f"{tmdb_id}.json").write_text(r.text, encoding="utf-8")
                return "missing"
            if r.status_code == 401:
                raise SystemExit("TMDB returned 401: check TMDB_READ_TOKEN in .env")
            detail = f"HTTP {r.status_code}"
            if r.status_code == 429:
                time.sleep(float(r.headers.get("Retry-After", 2)))
                continue
            if r.status_code < 500:
                return f"error:{detail}"
        time.sleep(min(2 ** attempt, 30))
    return f"error:{detail}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--top", type=int, default=TMDB_TOP_N)
    ap.add_argument("--limit", type=int, default=None, help="fetch at most this many (testing)")
    ap.add_argument("--rate", type=float, default=20.0, help="requests per second")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    if not TMDB_READ_TOKEN:
        raise SystemExit("TMDB_READ_TOKEN is not set in .env")
    for d in (MOVIE_DIR, MISSING_DIR):
        d.mkdir(parents=True, exist_ok=True)

    sel = build_selection(args.top)
    sel.to_csv(SELECTION_CSV, index=False)

    ids = sel["tmdbId"].drop_duplicates().astype(int).tolist()
    cached = {int(p.stem) for p in MOVIE_DIR.glob("*.json")} | {int(p.stem) for p in MISSING_DIR.glob("*.json")}
    todo = [i for i in ids if i not in cached]
    if args.limit is not None:
        todo = todo[: args.limit]
    print(f"{len(ids) - len([i for i in ids if i not in cached]):,} already cached, {len(todo):,} to fetch")

    session = requests.Session()
    session.headers.update({"Authorization": f"Bearer {TMDB_READ_TOKEN}", "accept": "application/json"})
    adapter = requests.adapters.HTTPAdapter(pool_connections=args.workers, pool_maxsize=args.workers)
    session.mount("https://", adapter)
    limiter = RateLimiter(args.rate)

    stats: dict[str, int] = {}
    errors: list[tuple[int, str]] = []
    start = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(fetch_one, session, limiter, i): i for i in todo}
        for fut in tqdm(as_completed(futures), total=len(futures), desc="TMDB", mininterval=5):
            result = fut.result()
            key = result.split(":")[0]
            stats[key] = stats.get(key, 0) + 1
            if key == "error":
                errors.append((futures[fut], result))

    elapsed = time.time() - start
    n_ok = len(list(MOVIE_DIR.glob("*.json")))
    n_missing = len(list(MISSING_DIR.glob("*.json")))
    print(f"\nThis run: {stats} in {elapsed / 60:.1f} min")
    print(f"Cache now: {n_ok:,} movies, {n_missing:,} not found on TMDB "
          f"({n_ok / max(len(ids), 1):.1%} of {len(ids):,} selected ids)")
    if errors:
        err_path = TMDB_CACHE_DIR / "errors.csv"
        pd.DataFrame(errors, columns=["tmdb_id", "error"]).to_csv(err_path, index=False)
        print(f"{len(errors)} errors written to {err_path}; rerun the script to retry them.")


if __name__ == "__main__":
    main()
