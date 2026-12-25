"""DeepSeek Harness 版本发布持久化（SQLite，WAL）。"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from typing import Any

from app.common.db import get_conn, init_schema
from app.dsh.config import DB_PATH, KEEP_CHECKS, KEEP_RELEASES

SCHEMA = """
CREATE TABLE IF NOT EXISTS dsh_release (
    tag          TEXT PRIMARY KEY,
    version      TEXT NOT NULL,
    title        TEXT NOT NULL,
    published_at TEXT NOT NULL,
    html_url     TEXT NOT NULL,
    prerelease   INTEGER NOT NULL DEFAULT 0,
    notes        TEXT NOT NULL DEFAULT '',
    fetched_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dsh_release_published ON dsh_release(published_at DESC);

CREATE TABLE IF NOT EXISTS dsh_check (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    checked_at      TEXT NOT NULL,
    status          TEXT NOT NULL,
    latest_version  TEXT,
    previous_version TEXT NOT NULL DEFAULT '',
    is_new          INTEGER NOT NULL DEFAULT 0,
    releases_count  INTEGER NOT NULL DEFAULT 0,
    elapsed_ms      INTEGER NOT NULL DEFAULT 0,
    error           TEXT NOT NULL DEFAULT '',
    source          TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_dsh_check_time ON dsh_check(id DESC);
"""


def init() -> None:
    init_schema(DB_PATH, SCHEMA)


def _rows(con: sqlite3.Connection, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    con.row_factory = sqlite3.Row
    return [dict(r) for r in con.execute(sql, args).fetchall()]


def upsert_releases(rows: list[dict[str, Any]], fetched_at: str) -> int:
    if not rows:
        return 0
    with get_conn(DB_PATH) as con:
        con.executemany(
            """INSERT OR REPLACE INTO dsh_release
               (tag, version, title, published_at, html_url, prerelease, notes, fetched_at)
               VALUES (:tag, :version, :title, :published_at, :html_url, :prerelease, :notes, :fetched_at)""",
            [{**r, "fetched_at": fetched_at} for r in rows],
        )
    return len(rows)


def list_releases(limit: int = 30) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), KEEP_RELEASES))
    with get_conn(DB_PATH) as con:
        return _rows(con, "SELECT * FROM dsh_release ORDER BY published_at DESC LIMIT ?", (limit,))


def latest_release() -> dict[str, Any] | None:
    items = list_releases(1)
    return items[0] if items else None


def record_check(
    *,
    checked_at: str,
    status: str,
    latest_version: str = "",
    previous_version: str = "",
    is_new: bool = False,
    releases_count: int = 0,
    elapsed_ms: int = 0,
    error: str = "",
    source: str = "",
) -> None:
    with get_conn(DB_PATH) as con:
        con.execute(
            """INSERT INTO dsh_check
               (checked_at, status, latest_version, previous_version, is_new,
                releases_count, elapsed_ms, error, source)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                checked_at, status, latest_version, previous_version,
                1 if is_new else 0, releases_count, elapsed_ms, error, source,
            ),
        )


def list_checks(limit: int = 12) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), KEEP_CHECKS))
    with get_conn(DB_PATH) as con:
        return _rows(con, "SELECT * FROM dsh_check ORDER BY id DESC LIMIT ?", (limit,))


def last_check(*, status: str = "", source: str = "") -> dict[str, Any] | None:
    sql = "SELECT * FROM dsh_check WHERE 1=1"
    args: list[Any] = []
    if status:
        sql += " AND status = ?"
        args.append(status)
    if source:
        sql += " AND source = ?"
        args.append(source)
    sql += " ORDER BY id DESC LIMIT 1"
    with get_conn(DB_PATH) as con:
        rows = _rows(con, sql, tuple(args))
    return rows[0] if rows else None


def recent_new_check(hours: int = 24) -> dict[str, Any] | None:
    """24 小时内最近一次「发现新版本」的成功巡检（用于页面徽章持续展示）。"""
    with get_conn(DB_PATH) as con:
        rows = _rows(
            con,
            "SELECT * FROM dsh_check WHERE status = 'ok' AND is_new = 1 "
            "ORDER BY id DESC LIMIT 1",
        )
    row = rows[0] if rows else None
    if not row:
        return None
    try:
        when = datetime.strptime(row["checked_at"], "%Y-%m-%d %H:%M:%S")
    except (ValueError, KeyError, TypeError):
        return None
    return row if when >= datetime.now() - timedelta(hours=hours) else None


def cleanup() -> None:
    """保留最近 N 条巡检与版本记录，避免库无限增长。"""
    with get_conn(DB_PATH) as con:
        con.execute(
            "DELETE FROM dsh_check WHERE id NOT IN "
            "(SELECT id FROM dsh_check ORDER BY id DESC LIMIT ?)",
            (KEEP_CHECKS,),
        )
        con.execute(
            "DELETE FROM dsh_release WHERE tag NOT IN "
            "(SELECT tag FROM dsh_release ORDER BY published_at DESC LIMIT ?)",
            (KEEP_RELEASES,),
        )
