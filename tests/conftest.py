"""Shared pytest fixtures for toy SQLite and DuckDB databases."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import duckdb
import pytest


@pytest.fixture()
def toy_sqlite_db(tmp_path: Path) -> Path:
    db_file = tmp_path / "store.sqlite"
    conn = sqlite3.connect(str(db_file))
    try:
        conn.executescript(
            """
            CREATE TABLE customers (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                country TEXT NOT NULL,
                status TEXT NOT NULL
            );

            CREATE TABLE orders (
                id INTEGER PRIMARY KEY,
                customer_id INTEGER NOT NULL,
                total_amount REAL NOT NULL,
                item_count INTEGER NOT NULL,
                status TEXT NOT NULL,
                order_date DATE NOT NULL,
                FOREIGN KEY (customer_id) REFERENCES customers(id)
            );

            INSERT INTO customers (id, name, country, status) VALUES
                (1, 'Ada Lovelace', 'UK', 'active'),
                (2, 'Grace Hopper', 'US', 'active'),
                (3, 'Alan Turing', 'UK', 'inactive');

            INSERT INTO orders (
                id, customer_id, total_amount, item_count, status, order_date
            ) VALUES
                (101, 1, 250.0, 2, 'shipped', '2026-01-15'),
                (102, 1, 175.0, 1, 'shipped', '2026-02-20'),
                (103, 2, 520.0, 5, 'shipped', '2026-03-05'),
                (104, 3, 90.0, 4, 'pending', '2025-11-10');
            """
        )
        conn.commit()
    finally:
        conn.close()
    return db_file


@pytest.fixture()
def toy_duckdb_db(tmp_path: Path) -> Path:
    db_file = tmp_path / "warehouse.duckdb"
    conn = duckdb.connect(str(db_file))
    try:
        conn.execute(
            "CREATE TABLE departments (id INTEGER PRIMARY KEY, dept_name VARCHAR NOT NULL);"
        )
        conn.execute(
            "CREATE TABLE employees ("
            "id INTEGER PRIMARY KEY, "
            "dept_id INTEGER REFERENCES departments(id), "
            "full_name VARCHAR NOT NULL, "
            "salary DOUBLE NOT NULL"
            ");"
        )
        conn.execute(
            "INSERT INTO departments VALUES (10, 'Engineering'), (20, 'Research');"
        )
        conn.execute(
            "INSERT INTO employees VALUES "
            "(1, 10, 'Margaret Hamilton', 185000.0), "
            "(2, 10, 'Ken Thompson', 175000.0), "
            "(3, 20, 'Barbara Liskov', 195000.0);"
        )
    finally:
        conn.close()
    return db_file
