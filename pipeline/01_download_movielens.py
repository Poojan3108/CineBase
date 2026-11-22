"""Step 01: download and unzip the MovieLens datasets.

Downloads ml-latest-small (development, ~100k ratings) and ml-32m (full,
~32M ratings) from GroupLens, checks the MD5 checksum when GroupLens
publishes one, unzips into data/raw/, and prints row counts.

Re-running skips files that are already present and valid.

Usage:
    python pipeline/01_download_movielens.py              # both sizes
    python pipeline/01_download_movielens.py --size small
    python pipeline/01_download_movielens.py --force      # re-download
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
import zipfile
from pathlib import Path

import requests
from tqdm import tqdm

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import DATASETS, RAW_DIR  # noqa: E402

EXPECTED_FILES = ["movies.csv", "ratings.csv", "tags.csv", "links.csv"]
HEADERS = {"User-Agent": "CineBase-course-project/1.0"}


def md5_of(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def published_md5(zip_url: str) -> str | None:
    """GroupLens publishes <zip>.md5 for some datasets (e.g. ml-32m)."""
    try:
        r = requests.get(zip_url + ".md5", headers=HEADERS, timeout=30)
        # Formats seen: "MD5 (file.zip) = <hex>" and "<hex>  file.zip"
        m = re.search(r"\b([0-9a-fA-F]{32})\b", r.text) if r.status_code == 200 else None
        if m:
            return m.group(1).lower()
    except requests.RequestException:
        pass
    return None


def download(url: str, dest: Path) -> None:
    tmp = dest.with_suffix(dest.suffix + ".part")
    with requests.get(url, headers=HEADERS, stream=True, timeout=60) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length", 0))
        with tmp.open("wb") as f, tqdm(
            total=total, unit="B", unit_scale=True, desc=dest.name
        ) as bar:
            for chunk in r.iter_content(chunk_size=1 << 20):
                f.write(chunk)
                bar.update(len(chunk))
    tmp.replace(dest)


def count_rows(csv_path: Path) -> int:
    """Count data rows (excluding header). Fields may contain quoted newlines
    in principle, but MovieLens files do not, so a line count is accurate."""
    with csv_path.open("rb") as f:
        return sum(1 for _ in f) - 1


def fetch_dataset(size: str, force: bool) -> None:
    spec = DATASETS[size]
    url = spec["zip_url"]
    zip_path = RAW_DIR / Path(url).name
    out_dir = RAW_DIR / spec["folder"]

    print(f"\n=== {size}: {url}")
    expected_md5 = published_md5(url)

    need_download = force or not zip_path.exists()
    if not need_download and expected_md5 and md5_of(zip_path) != expected_md5:
        print("Existing zip fails checksum; re-downloading.")
        need_download = True
    if need_download:
        download(url, zip_path)

    if expected_md5:
        actual = md5_of(zip_path)
        if actual != expected_md5:
            raise SystemExit(f"MD5 mismatch for {zip_path.name}: {actual} != {expected_md5}")
        print(f"MD5 OK ({actual})")
    else:
        print("No published MD5; skipping checksum.")

    if force or not all((out_dir / f).exists() for f in EXPECTED_FILES):
        print(f"Unzipping to {out_dir} ...")
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(RAW_DIR)

    missing = [f for f in EXPECTED_FILES if not (out_dir / f).exists()]
    if missing:
        raise SystemExit(f"Missing after unzip: {missing}")

    for f in EXPECTED_FILES:
        print(f"  {f:<12} {count_rows(out_dir / f):>12,} rows")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", choices=["small", "full", "both"], default="both")
    ap.add_argument("--force", action="store_true", help="re-download and re-extract")
    args = ap.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    sizes = ["small", "full"] if args.size == "both" else [args.size]
    for size in sizes:
        fetch_dataset(size, args.force)


if __name__ == "__main__":
    main()
