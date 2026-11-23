"""Rebuild CineBase from scratch with one command.

    python run_all.py                 # both sizes: download, fetch, transform, load
    python run_all.py --size small    # only the 100k-rating development database
    python run_all.py --skip-fetch    # reuse the TMDB cache as-is

Every step is idempotent: downloads and TMDB responses are cached, and the
transform/load steps rebuild their outputs completely.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def run(script: str, *args: str) -> None:
    cmd = [sys.executable, str(ROOT / "pipeline" / script), *args]
    print(f"\n>>> {' '.join(cmd[1:])}", flush=True)
    subprocess.run(cmd, check=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", choices=["small", "full", "both"], default="both")
    ap.add_argument("--skip-fetch", action="store_true", help="do not call the TMDB API")
    args = ap.parse_args()

    t0 = time.time()
    # The TMDB selection is ranked by ml-32m rating counts, so ml-32m is always downloaded.
    run("01_download_movielens.py", "--size", "both")
    if not args.skip_fetch:
        run("02_fetch_tmdb.py")
    run("03_transform.py", "--size", args.size)
    run("04_load_mysql.py", "--size", args.size)
    print(f"\nCineBase rebuilt in {(time.time() - t0) / 60:.1f} min")


if __name__ == "__main__":
    main()
