"""SQLite persistence for scheduled hotel-search runs."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


PROJECT_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = PROJECT_DIR / "data" / "stayscout.sqlite3"


def _database_path() -> Path:
    configured_path = os.environ.get("REPORT_DB_PATH")
    return Path(configured_path).expanduser() if configured_path else DEFAULT_DB_PATH


def _connect() -> sqlite3.Connection:
    path = _database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


@contextmanager
def _connection() -> Iterator[sqlite3.Connection]:
    connection = _connect()
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_store() -> None:
    with _connection() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS search_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                location TEXT NOT NULL,
                check_in TEXT NOT NULL,
                check_out TEXT NOT NULL,
                adults INTEGER NOT NULL,
                listing_count INTEGER NOT NULL,
                summary TEXT NOT NULL,
                search_url TEXT NOT NULL,
                offers_json TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS app_settings (
                setting_key TEXT PRIMARY KEY,
                setting_value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )


def set_setting(key: str, value: str) -> None:
    initialize_store()
    updated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _connection() as connection:
        connection.execute(
            """
            INSERT INTO app_settings (setting_key, setting_value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(setting_key) DO UPDATE SET
                setting_value = excluded.setting_value,
                updated_at = excluded.updated_at
            """,
            (key, value, updated_at),
        )


def get_setting(key: str) -> str | None:
    initialize_store()
    with _connection() as connection:
        row = connection.execute(
            "SELECT setting_value FROM app_settings WHERE setting_key = ?", (key,)
        ).fetchone()
    return str(row["setting_value"]) if row else None


def save_report(result: Any) -> int:
    initialize_store()
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    offers_json = json.dumps(
        [asdict(offer) for offer in result.offers], ensure_ascii=False
    )
    with _connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO search_reports (
                created_at, location, check_in, check_out, adults,
                listing_count, summary, search_url, offers_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                created_at,
                result.criteria.location,
                result.criteria.check_in.isoformat(),
                result.criteria.check_out.isoformat(),
                result.criteria.adults,
                len(result.offers),
                result.summary,
                result.final_url or result.search_url,
                offers_json,
            ),
        )
        return int(cursor.lastrowid)


def get_recent_reports(limit: int = 10) -> list[dict[str, Any]]:
    initialize_store()
    with _connection() as connection:
        rows = connection.execute(
            "SELECT * FROM search_reports ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    reports = []
    for row in rows:
        report = dict(row)
        report["offers"] = json.loads(report.pop("offers_json"))
        reports.append(report)
    return reports
