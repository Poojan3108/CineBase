"""Verify the MySQL setup CineBase needs (run after setup_mysql.ps1)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import MYSQL, connect  # noqa: E402


def main() -> int:
    if not MYSQL["password"]:
        print("MYSQL_PASSWORD is empty in .env - run setup/setup_mysql.ps1 first.")
        return 1
    conn = connect()
    cur = conn.cursor()
    cur.execute(
        "SELECT VERSION(), @@innodb_buffer_pool_size, @@local_infile, "
        "@@innodb_redo_log_capacity, CURRENT_USER()"
    )
    version, bp, infile, redo, user = cur.fetchone()
    cur.execute("SHOW GRANTS")
    grants = [g[0] for g in cur.fetchall()]
    conn.close()

    checks = [
        ("connected as", user, user.startswith("cinebase@")),
        ("MySQL version", version, version.startswith("8.")),
        ("innodb_buffer_pool_size", f"{bp / 2**30:.1f} GiB", bp >= 4 * 2**30),
        ("innodb_redo_log_capacity", f"{redo / 2**30:.1f} GiB", redo >= 2 * 2**30),
        ("local_infile", infile, int(infile) == 1),
        ("grant on cinebase_small", "", any("`cinebase_small`" in g for g in grants)),
        ("grant on cinebase_full", "", any("`cinebase_full`" in g for g in grants)),
    ]
    ok = True
    for name, value, passed in checks:
        ok &= passed
        print(f"[{'OK' if passed else 'FAIL'}] {name:<26} {value}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
