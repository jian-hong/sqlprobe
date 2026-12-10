"""Create sample SQLite and DuckDB databases for the sqlprobe quickstart and demo."""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

import duckdb


def build_sqlite_demo(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()

    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(
            """
            CREATE TABLE customers (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                country TEXT NOT NULL,
                tier TEXT NOT NULL
            );

            CREATE TABLE orders (
                id INTEGER PRIMARY KEY,
                customer_id INTEGER NOT NULL,
                total_amount REAL NOT NULL,
                item_count INTEGER NOT NULL,
                order_date DATE NOT NULL,
                FOREIGN KEY (customer_id) REFERENCES customers(id)
            );

            INSERT INTO customers (id, name, country, tier) VALUES
                (1, 'Grace Hopper', 'US', 'enterprise'),
                (2, 'Ada Lovelace', 'UK', 'enterprise'),
                (3, 'Barbara Liskov', 'US', 'pro'),
                (4, 'Alan Turing', 'UK', 'starter');

            INSERT INTO orders (id, customer_id, total_amount, item_count, order_date) VALUES
                (1001, 1, 640.00, 6, '2026-01-12'),
                (1002, 1, 310.50, 3, '2026-03-04'),
                (1003, 2, 480.00, 2, '2026-02-18'),
                (1004, 2, 245.00, 1, '2026-03-19'),
                (1005, 3, 515.00, 8, '2026-03-22'),
                (1006, 4, 120.00, 2, '2025-12-09');
            """
        )
        conn.commit()
    finally:
        conn.close()


def build_duckdb_demo(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()

    conn = duckdb.connect(str(path))
    try:
        conn.execute(
            "CREATE TABLE departments (id INTEGER PRIMARY KEY, name VARCHAR NOT NULL);"
        )
        conn.execute(
            "CREATE TABLE projects ("
            "id INTEGER PRIMARY KEY, "
            "department_id INTEGER REFERENCES departments(id), "
            "title VARCHAR NOT NULL, "
            "budget_usd DOUBLE NOT NULL, "
            "headcount INTEGER NOT NULL"
            ");"
        )
        conn.execute(
            "INSERT INTO departments VALUES (1, 'Platform'), (2, 'Applied AI'), (3, 'Security');"
        )
        conn.execute(
            "INSERT INTO projects VALUES "
            "(10, 1, 'Query Engine', 240000.0, 5), "
            "(11, 2, 'Schema Linker', 310000.0, 6), "
            "(12, 3, 'SQL Guardrails', 180000.0, 3);"
        )
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Create demo SQLite and DuckDB databases.")
    parser.add_argument(
        "--out-dir",
        default="data",
        help="Directory where demo databases will be created (default: data).",
    )
    args = parser.parse_args()
    out_dir = Path(args.out_dir)

    sqlite_path = out_dir / "demo_store.sqlite"
    duckdb_path = out_dir / "demo_warehouse.duckdb"
    build_sqlite_demo(sqlite_path)
    build_duckdb_demo(duckdb_path)

    print(f"Created SQLite demo DB: {sqlite_path}")
    print(f"Created DuckDB demo DB: {duckdb_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
