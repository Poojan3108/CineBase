"""Shared configuration for the CineBase pipeline, experiments and app.

Values come from environment variables, loaded from a .env file in the
project root if one exists. See .env.example.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
TMDB_CACHE_DIR = DATA_DIR / "tmdb_cache"
CLEAN_DIR = DATA_DIR / "clean"
SQL_DIR = ROOT / "sql"
RESULTS_DIR = ROOT / "results"

# Two dataset sizes: dev/small (ml-latest-small, ~100k ratings) and full (ml-32m).
DATASETS = {
    "small": {
        "zip_url": "https://files.grouplens.org/datasets/movielens/ml-latest-small.zip",
        "folder": "ml-latest-small",
        "database": "cinebase_small",
    },
    "full": {
        "zip_url": "https://files.grouplens.org/datasets/movielens/ml-32m.zip",
        "folder": "ml-32m",
        "database": "cinebase_full",
    },
}

MYSQL = {
    "host": os.getenv("MYSQL_HOST", "127.0.0.1"),
    "port": int(os.getenv("MYSQL_PORT", "3306")),
    "user": os.getenv("MYSQL_USER", "cinebase"),
    "password": os.getenv("MYSQL_PASSWORD", ""),
}

DEFAULT_SIZE = os.getenv("CINEBASE_SIZE", "small")
TMDB_READ_TOKEN = os.getenv("TMDB_READ_TOKEN", "")
TMDB_TOP_N = int(os.getenv("TMDB_TOP_N", "20000"))


def database_for(size: str) -> str:
    return DATASETS[size]["database"]


def connect(size: str | None = None, **overrides):
    """Open a mysql-connector connection, optionally selecting a dataset database."""
    import mysql.connector

    params = {**MYSQL, "allow_local_infile": True, "charset": "utf8mb4"}
    if size:
        params["database"] = database_for(size)
    params.update(overrides)
    return mysql.connector.connect(**params)
