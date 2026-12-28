"""dsh-qa-mode 索引源巡检持久化（SQLite，WAL）。"""
from __future__ import annotations

import sqlite3
from typing import Any

from app.common.db import get_conn, init_schema
from app.dsh_qa_mode.config import DB_PATH, KEEP_ROUNDS, SOURCES

SCHEMA = """
CREATE TABLE IF NOT EXISTS qa_round (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    checked_at           TEXT NOT NULL,
    status               TEXT NOT NULL,
    npm_latest           TEXT NOT NULL DEFAULT '',
    npm_published_at     TEXT NOT NULL DEFAULT '',
    npm_versions_count   INTEGER NOT NULL DEFAULT 0,
    npm_downloads_week   INTEGER,
    npm_downloads_month  INTEGER,
    npm_downloads_start  TEXT NOT NULL DEFAULT '',
    npm_downloads_end    TEXT NOT NULL DEFAULT '',
    listed_count         INTEGER NOT NULL DEFAULT 0,
    outdated_count       INTEGER NOT NULL DEFAULT 0,
    absent_count         INTEGER NOT NULL DEFAULT 0,
    unreachable_count    INTEGER NOT NULL DEFAULT 0,
    elapsed_ms           INTEGER NOT NULL DEFAULT 0,
    error                TEXT NOT NULL DEFAULT '',
    source               TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_qa_round_id ON qa_round(id DESC);

CREATE TABLE IF NOT EXISTS qa_snapshot (
    round_id         INTEGER NOT NULL,
    source_id        INTEGER NOT NULL,
    status           TEXT NOT NULL,
    version          TEXT,
    downloads        INTEGER,
    downloads_label  TEXT NOT NULL DEFAULT '',
    stars            INTEGER,
    error            TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (round_id, source_id)
);
"""


def init() -> None:
    init_schema(DB_PATH, SCHEMA)


def _rows(con: sqlite3.Connection, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    con.row_factory = sqlite3.Row
    return [dict(r) for r in con.execute(sql, args).fetchall()]


def record_round(
    *,
    checked_at: str,
    status: str,
    npm: dict[str, Any] | None = None,
    results: list[dict[str, Any]] | None = None,
    elapsed_ms: int = 0,
    error: str = "",
    source: str = "",
) -> dict[str, Any]:
    """写入一轮巡检结果（含每个索引源的快照），返回 round 行。"""
    npm = npm or {}
    results = results or []
    counts = {
        "listed": sum(1 for r in results if r.get("status") == "listed"),
        "outdated": sum(1 for r in results if r.get("status") == "outdated"),
        "absent": sum(1 for r in results if r.get("status") in ("absent", "unknown_version")),
        "unreachable": sum(1 for r in results if r.get("status") == "unreachable"),
    }
    round_row = {
        "checked_at": checked_at,
        "status": status,
        "npm_latest": str(npm.get("latest") or ""),
        "npm_published_at": str(npm.get("published_at") or ""),
        "npm_versions_count": int(npm.get("versions_count") or 0),
        "npm_downloads_week": npm.get("downloads_week"),
        "npm_downloads_month": npm.get("downloads_month"),
        "npm_downloads_start": str(npm.get("downloads_month_start") or ""),
        "npm_downloads_end": str(npm.get("downloads_month_end") or ""),
        "listed_count": counts["listed"],
        "outdated_count": counts["outdated"],
        "absent_count": counts["absent"],
        "unreachable_count": counts["unreachable"],
        "elapsed_ms": int(elapsed_ms),
        "error": error[:300],
        "source": source,
    }
    with get_conn(DB_PATH) as con:
        cur = con.execute(
            """INSERT INTO qa_round
               (checked_at, status, npm_latest, npm_published_at, npm_versions_count,
                npm_downloads_week, npm_downloads_month, npm_downloads_start,
                npm_downloads_end, listed_count, outdated_count, absent_count,
                unreachable_count, elapsed_ms, error, source)
               VALUES (:checked_at, :status, :npm_latest, :npm_published_at,
                       :npm_versions_count, :npm_downloads_week, :npm_downloads_month,
                       :npm_downloads_start, :npm_downloads_end, :listed_count,
                       :outdated_count, :absent_count, :unreachable_count,
                       :elapsed_ms, :error, :source)""",
            round_row,
        )
        round_id = cur.lastrowid
        if results:
            con.executemany(
                """INSERT OR REPLACE INTO qa_snapshot
                   (round_id, source_id, status, version, downloads, downloads_label, stars, error)
                   VALUES (:round_id, :source_id, :status, :version, :downloads,
                           :downloads_label, :stars, :error)""",
                [
                    {
                        "round_id": round_id,
                        "source_id": r.get("source_id"),
                        "status": r.get("status", "unreachable"),
                        "version": r.get("version"),
                        "downloads": r.get("downloads"),
                        "downloads_label": r.get("downloads_label") or "",
                        "stars": r.get("stars"),
                        "error": r.get("error") or "",
                    }
                    for r in results
                ],
            )
    return {"id": round_id, **round_row}


def list_rounds(limit: int = 12) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), KEEP_ROUNDS))
    with get_conn(DB_PATH) as con:
        return _rows(con, "SELECT * FROM qa_round ORDER BY id DESC LIMIT ?", (limit,))


def last_round(*, source: str = "") -> dict[str, Any] | None:
    sql = "SELECT * FROM qa_round WHERE 1=1"
    args: tuple[Any, ...] = ()
    if source:
        sql += " AND source = ?"
        args = (source,)
    sql += " ORDER BY id DESC LIMIT 1"
    with get_conn(DB_PATH) as con:
        rows = _rows(con, sql, args)
    return rows[0] if rows else None


def latest_sources(round_id: int | None = None) -> list[dict[str, Any]]:
    """返回一轮巡检的各源状态（按 SOURCES 清单顺序，缺失源填占位）。"""
    if round_id is None:
        latest = last_round()
        round_id = latest["id"] if latest else None
    by_id: dict[int, dict[str, Any]] = {}
    if round_id is not None:
        with get_conn(DB_PATH) as con:
            rows = _rows(con, "SELECT * FROM qa_snapshot WHERE round_id = ?", (round_id,))
        by_id = {r["source_id"]: r for r in rows}
    out: list[dict[str, Any]] = []
    for sid, name, url, kind, optional, note in SOURCES:
        snap = by_id.get(sid)
        out.append({
            "source_id": sid,
            "name": name,
            "url": url,
            "kind": kind,
            "optional": int(optional),
            "note": note,
            "status": snap["status"] if snap else "absent",
            "version": snap["version"] if snap else None,
            "downloads": snap["downloads"] if snap else None,
            "downloads_label": snap["downloads_label"] if snap else "",
            "stars": snap["stars"] if snap else None,
            "error": snap["error"] if snap else "",
        })
    return out


def cleanup() -> None:
    """保留最近 N 轮巡检及其快照，避免库无限增长。"""
    with get_conn(DB_PATH) as con:
        con.execute(
            "DELETE FROM qa_round WHERE id NOT IN "
            "(SELECT id FROM qa_round ORDER BY id DESC LIMIT ?)",
            (KEEP_ROUNDS,),
        )
        con.execute(
            "DELETE FROM qa_snapshot WHERE round_id NOT IN (SELECT id FROM qa_round)"
        )
