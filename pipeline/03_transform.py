"""Step 03: clean and transform MovieLens + TMDB into load-ready files.

Output: data/clean/{small,full}/<table>.tsv, one file per table, in MySQL's
native LOAD DATA format: tab-separated, header row, \\N for NULL, backslash-escaped.
Also writes _summary.json with row counts and validation results.

Cleaning rules:
  movie       - year parsed from "Title (1999)" (ranges such as (2006-2007) take
                the first year), falling back to the TMDB release year;
                trailing English articles moved to the front ("Matrix, The" -> "The Matrix");
                TMDB budget/revenue/runtime of 0 -> NULL; imdb id -> "tt0133093"
  genre       - pipe-separated genres split into a junction table;
                "(no genres listed)" produces no rows
  rating      - Unix timestamp -> UTC DATETIME; rows ordered by (user_id, movie_id)
                (primary-key order, so InnoDB appends to the clustered index)
  tag         - trimmed, empty tags dropped, de-duplicated per (user, movie, tag)
                ignoring case/accents (matching the utf8mb4_0900_ai_ci UNIQUE key);
                the earliest timestamp is kept
  app_user    - every user id seen in ratings or tags
  person      - union of TMDB cast and crew people
  movie_cast  - de-duplicated on (movie_id, cast_order)
  movie_crew  - de-duplicated on (movie_id, person_id, job)

Usage:
    python pipeline/03_transform.py                # both sizes
    python pipeline/03_transform.py --size small
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import unicodedata
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import CLEAN_DIR, DATASETS, RAW_DIR, TMDB_CACHE_DIR  # noqa: E402

NO_GENRE = "(no genres listed)"
TITLE_YEAR_RE = re.compile(r"^(?P<title>.*?)\s*\((?P<year>\d{4})(?:\s*[-–]\s*\d{0,4})?\)\s*$")
ARTICLE_RE = re.compile(r"^(?P<body>.+?), (?P<article>The|A|An)(?P<alt>\s+\(.*\))?$")
RATING_CHUNK = 2_000_000


# --------------------------------------------------------------------------- helpers
def esc(value: str) -> str:
    """Escape a text value for MySQL LOAD DATA (tab-separated, ESCAPED BY '\\')."""
    return (value.replace("\\", "\\\\").replace("\t", " ").replace("\n", " ")
            .replace("\r", " ").replace("\x1f", " "))


def write_tsv(df: pd.DataFrame, path: Path, mode: str = "w", header: bool = True, **kw) -> None:
    df = df.copy()
    for col in df.columns:
        if df[col].dtype == object or pd.api.types.is_string_dtype(df[col]):
            df[col] = df[col].map(esc, na_action="ignore")
    df.to_csv(path, sep="\t", index=False, header=header, mode=mode, na_rep=r"\N",
              quoting=csv.QUOTE_NONE, quotechar="\x1f", lineterminator="\n",
              encoding="utf-8", **kw)


def truncate(s: pd.Series, n: int) -> pd.Series:
    return s.where(s.isna(), s.astype("string").str.slice(0, n))


def fold(text: str) -> str:
    """Case- and accent-insensitive key, approximating utf8mb4_0900_ai_ci."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def parse_title(raw: str) -> tuple[str, int | None]:
    raw = raw.strip()
    m = TITLE_YEAR_RE.match(raw)
    title, year = (m.group("title"), int(m.group("year"))) if m else (raw, None)
    a = ARTICLE_RE.match(title)
    if a:
        title = f"{a.group('article')} {a.group('body')}{a.group('alt') or ''}"
    return title.strip(), year


# --------------------------------------------------------------------------- TMDB
def load_tmdb() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Parse every cached TMDB response. Returns (meta, cast, crew) keyed by tmdb_id."""
    files = sorted((TMDB_CACHE_DIR / "movie").glob("*.json"))
    print(f"Parsing {len(files):,} cached TMDB responses...")
    meta, cast, crew = [], [], []
    for path in files:
        d = json.loads(path.read_text(encoding="utf-8"))
        tid = d["id"]
        rd = d.get("release_date") or ""
        meta.append({
            "tmdb_id": tid,
            "tmdb_year": int(rd[:4]) if rd[:4].isdigit() else None,
            "runtime_min": d.get("runtime") or None,
            "budget_usd": d.get("budget") or None,
            "revenue_usd": d.get("revenue") or None,
            "original_language": d.get("original_language") or None,
            "tmdb_vote_avg": d.get("vote_average"),
            "tmdb_vote_count": d.get("vote_count"),
            "tmdb_popularity": d.get("popularity"),
            "poster_path": d.get("poster_path") or None,
            "overview": (d.get("overview") or "").strip() or None,
        })
        credits = d.get("credits") or {}
        for c in credits.get("cast", []):
            cast.append((tid, c["order"], c["id"], c.get("character") or None,
                         c.get("name") or "", c.get("gender"), c.get("known_for_department")))
        for c in credits.get("crew", []):
            crew.append((tid, c["id"], c.get("job") or "", c.get("department") or "",
                         c.get("name") or "", c.get("gender"), c.get("known_for_department")))
    meta_df = pd.DataFrame(meta)
    people_cols = ["name", "gender", "known_for"]
    cast_df = pd.DataFrame(cast, columns=["tmdb_id", "cast_order", "person_id", "character_name", *people_cols])
    crew_df = pd.DataFrame(crew, columns=["tmdb_id", "person_id", "job", "department", *people_cols])
    print(f"  {len(meta_df):,} movies, {len(cast_df):,} cast credits, {len(crew_df):,} crew credits")
    return meta_df, cast_df, crew_df


# --------------------------------------------------------------------------- per size
def transform(size: str, tmdb: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]) -> dict:
    t0 = time.time()
    src = RAW_DIR / DATASETS[size]["folder"]
    out = CLEAN_DIR / size
    out.mkdir(parents=True, exist_ok=True)
    meta, cast_raw, crew_raw = tmdb
    summary: dict = {"size": size, "rows": {}, "checks": {}, "notes": []}
    print(f"\n=== {size} ({src})")

    # ---- movie ---------------------------------------------------------------
    movies = pd.read_csv(src / "movies.csv", dtype={"movieId": "int32", "title": str, "genres": str})
    links = pd.read_csv(src / "links.csv", dtype={"movieId": "int32", "imdbId": str, "tmdbId": "Int64"})
    parsed = movies["title"].map(parse_title)
    movie = pd.DataFrame({
        "movie_id": movies["movieId"],
        "title": [p[0] for p in parsed],
        "release_year": pd.array([p[1] for p in parsed], dtype="Int16"),
    }).merge(links.rename(columns={"movieId": "movie_id"}), on="movie_id", how="left")
    movie["imdb_id"] = ("tt" + movie["imdbId"].str.zfill(7)).where(movie["imdbId"].notna())
    movie["tmdb_id"] = movie["tmdbId"]
    movie = movie.merge(meta, on="tmdb_id", how="left")
    no_year = movie["release_year"].isna()
    movie.loc[no_year, "release_year"] = movie.loc[no_year, "tmdb_year"]
    summary["notes"].append(f"{int(no_year.sum())} titles had no (year); "
                            f"{int(no_year.sum() - movie['release_year'].isna().sum())} filled from TMDB")
    movie["title"] = truncate(movie["title"], 255)
    movie["tmdb_vote_avg"] = movie["tmdb_vote_avg"].round(1)
    movie["tmdb_popularity"] = movie["tmdb_popularity"].round(3)
    int_cols = ["release_year", "tmdb_id", "runtime_min", "budget_usd", "revenue_usd", "tmdb_vote_count"]
    for c in int_cols:
        movie[c] = movie[c].astype("Int64")
    movie_cols = ["movie_id", "title", "release_year", "imdb_id", "tmdb_id", "runtime_min",
                  "budget_usd", "revenue_usd", "original_language", "tmdb_vote_avg",
                  "tmdb_vote_count", "tmdb_popularity", "poster_path", "overview"]
    movie = movie[movie_cols]
    write_tsv(movie, out / "movie.tsv")
    movie_ids = set(movie["movie_id"])
    summary["rows"]["movie"] = len(movie)
    summary["checks"]["movies_with_tmdb_metadata"] = int(movie["tmdb_vote_count"].notna().sum())

    # ---- genre / movie_genre ---------------------------------------------------
    mg = movies[["movieId", "genres"]].assign(name=movies["genres"].str.split("|")).explode("name")
    mg = mg[mg["name"].notna() & (mg["name"] != NO_GENRE)]
    genre = pd.DataFrame({"name": sorted(mg["name"].unique())})
    genre.insert(0, "genre_id", range(1, len(genre) + 1))
    movie_genre = (mg.merge(genre, on="name")[["movieId", "genre_id"]]
                   .rename(columns={"movieId": "movie_id"}).drop_duplicates()
                   .sort_values(["movie_id", "genre_id"]))
    write_tsv(genre, out / "genre.tsv")
    write_tsv(movie_genre, out / "movie_genre.tsv")
    summary["rows"]["genre"] = len(genre)
    summary["rows"]["movie_genre"] = len(movie_genre)

    # ---- tag -------------------------------------------------------------------
    tags = pd.read_csv(src / "tags.csv", dtype={"userId": "int32", "movieId": "int32", "tag": str, "timestamp": "int64"})
    n_raw = len(tags)
    tags["tag"] = tags["tag"].str.strip()
    tags = tags[tags["tag"].notna() & (tags["tag"] != "")]
    tags["tag"] = truncate(tags["tag"], 255)
    tags["key"] = tags["tag"].map(fold)
    tags = (tags.sort_values("timestamp")
                .drop_duplicates(["userId", "movieId", "key"], keep="first")
                .sort_values(["userId", "movieId", "timestamp"]))
    tag = pd.DataFrame({
        "user_id": tags["userId"], "movie_id": tags["movieId"], "tag_text": tags["tag"],
        "tagged_at": pd.to_datetime(tags["timestamp"], unit="s"),
    })
    write_tsv(tag, out / "tag.tsv", date_format="%Y-%m-%d %H:%M:%S")
    summary["rows"]["tag"] = len(tag)
    summary["notes"].append(f"tags: {n_raw:,} raw -> {len(tag):,} after trim/empty/duplicate removal")

    # ---- rating ----------------------------------------------------------------
    print("Reading ratings...")
    ratings = pd.read_csv(src / "ratings.csv",
                          dtype={"userId": "int32", "movieId": "int32", "rating": "float32", "timestamp": "int64"})
    key = ratings["userId"].astype("int64") * 10_000_000 + ratings["movieId"]
    if not key.is_monotonic_increasing:
        print("  ratings not in (user, movie) order; sorting...")
        ratings = ratings.iloc[key.argsort(kind="stable")].reset_index(drop=True)
    summary["checks"]["rating_pk_duplicates"] = int(key.duplicated().sum())
    summary["checks"]["rating_value_out_of_range"] = int((~ratings["rating"].between(0.5, 5.0)).sum())
    summary["checks"]["rating_orphan_movies"] = int((~ratings["movieId"].isin(movie_ids)).sum())
    summary["checks"]["tag_orphan_movies"] = int((~tag["movie_id"].isin(movie_ids)).sum())

    path = out / "rating.tsv"
    print(f"Writing {len(ratings):,} ratings...")
    for start in range(0, len(ratings), RATING_CHUNK):
        ch = ratings.iloc[start:start + RATING_CHUNK]
        chunk = pd.DataFrame({
            "user_id": ch["userId"], "movie_id": ch["movieId"],
            "rating": ch["rating"].map("{:.1f}".format),
            "rated_at": pd.to_datetime(ch["timestamp"], unit="s"),
        })
        write_tsv(chunk, path, mode="w" if start == 0 else "a", header=start == 0,
                  date_format="%Y-%m-%d %H:%M:%S")
    summary["rows"]["rating"] = len(ratings)
    summary["checks"]["rating_date_range"] = [
        str(pd.to_datetime(ratings["timestamp"].min(), unit="s")),
        str(pd.to_datetime(ratings["timestamp"].max(), unit="s")),
    ]

    # ---- app_user ----------------------------------------------------------------
    users = pd.DataFrame({"user_id": sorted(set(ratings["userId"].unique()) | set(tag["user_id"].unique()))})
    write_tsv(users, out / "app_user.tsv")
    summary["rows"]["app_user"] = len(users)
    del ratings, key

    # ---- person / movie_cast / movie_crew -------------------------------------------
    tmdb_map = movie.loc[movie["tmdb_id"].notna(), ["movie_id", "tmdb_id"]]
    cast = cast_raw.merge(tmdb_map, on="tmdb_id")
    crew = crew_raw.merge(tmdb_map, on="tmdb_id")

    people = pd.concat([cast[["person_id", "name", "gender", "known_for"]],
                        crew[["person_id", "name", "gender", "known_for"]]])
    people = people[people["name"] != ""]
    person = (people.sort_values("person_id").drop_duplicates("person_id", keep="first")
                    .assign(name=lambda d: truncate(d["name"], 255),
                            gender=lambda d: d["gender"].astype("Int64"),
                            known_for=lambda d: truncate(d["known_for"], 40)))
    person_ids = set(person["person_id"])

    movie_cast = (cast[cast["person_id"].isin(person_ids)]
                  .sort_values(["movie_id", "cast_order"])
                  .drop_duplicates(["movie_id", "cast_order"])
                  [["movie_id", "cast_order", "person_id", "character_name"]]
                  .assign(character_name=lambda d: truncate(d["character_name"], 255)))
    movie_crew = (crew[crew["person_id"].isin(person_ids) & (crew["job"] != "")]
                  .assign(job=lambda d: truncate(d["job"], 60),
                          department=lambda d: truncate(d["department"], 40))
                  .drop_duplicates(["movie_id", "person_id", "job"])
                  .sort_values(["movie_id", "person_id", "job"])
                  [["movie_id", "person_id", "job", "department"]])

    write_tsv(person, out / "person.tsv")
    write_tsv(movie_cast, out / "movie_cast.tsv")
    write_tsv(movie_crew, out / "movie_crew.tsv")
    summary["rows"].update(person=len(person), movie_cast=len(movie_cast), movie_crew=len(movie_crew))
    summary["notes"].append(f"cast: {len(cast):,} credits -> {len(movie_cast):,}; "
                            f"crew: {len(crew):,} credits -> {len(movie_crew):,} after de-duplication")

    summary["seconds"] = round(time.time() - t0, 1)
    (out / "_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    for table, n in summary["rows"].items():
        print(f"  {table:<12} {n:>12,}")
    for name, val in summary["checks"].items():
        print(f"  check {name}: {val}")
    for note in summary["notes"]:
        print(f"  note: {note}")
    bad = {k: v for k, v in summary["checks"].items()
           if k in ("rating_pk_duplicates", "rating_value_out_of_range",
                    "rating_orphan_movies", "tag_orphan_movies") and v}
    if bad:
        raise SystemExit(f"Validation failed for {size}: {bad}")
    print(f"  done in {summary['seconds']}s")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", choices=["small", "full", "both"], default="both")
    args = ap.parse_args()
    sizes = ["small", "full"] if args.size == "both" else [args.size]
    tmdb = load_tmdb()
    for size in sizes:
        transform(size, tmdb)


if __name__ == "__main__":
    main()
