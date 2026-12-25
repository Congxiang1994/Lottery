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

CREATE TABLE IF NOT EXISTS dsh_mail_sender (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    host       TEXT NOT NULL,
    port       INTEGER NOT NULL,
    user       TEXT NOT NULL,
    password   TEXT NOT NULL,
    use_ssl    INTEGER NOT NULL DEFAULT 1,
    enabled    INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dsh_recipient (
    email      TEXT PRIMARY KEY,
    enabled    INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dsh_mail_log (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    sent_at   TEXT NOT NULL,
    recipient TEXT NOT NULL,
    version   TEXT NOT NULL,
    kind      TEXT NOT NULL DEFAULT 'release',
    status    TEXT NOT NULL,
    error     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_dsh_mail_log_time ON dsh_mail_log(id DESC);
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
        return _rows(
            con,
            "SELECT * FROM dsh_release ORDER BY published_at DESC, tag DESC LIMIT ?",
            (limit,),
        )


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
            "(SELECT tag FROM dsh_release ORDER BY published_at DESC, tag DESC LIMIT ?)",
            (KEEP_RELEASES,),
        )


# ------------------------------------------------------------ 邮件通知（私有）


def get_sender() -> dict[str, Any] | None:
    """读取发件人配置（含 SMTP 授权码，**仅供内部发信使用，不得直接返回前端**）。"""
    with get_conn(DB_PATH) as con:
        rows = _rows(con, "SELECT * FROM dsh_mail_sender WHERE id = 1")
    return rows[0] if rows else None


def public_sender() -> dict[str, Any]:
    """面向前端的脱敏发件人配置（只回密码是否已设置，绝不回明文）。"""
    s = get_sender()
    if not s:
        return {
            "configured": False, "host": "", "port": 465, "user": "",
            "password_set": False, "use_ssl": True, "enabled": True, "updated_at": "",
        }
    return {
        "configured": True,
        "host": s["host"],
        "port": s["port"],
        "user": s["user"],
        "password_set": bool(s["password"]),
        "use_ssl": bool(s["use_ssl"]),
        "enabled": bool(s["enabled"]),
        "updated_at": s["updated_at"],
    }


def save_sender(
    *, host: str, port: int, user: str, password: str,
    use_ssl: bool, enabled: bool, updated_at: str,
) -> None:
    """保存发件人配置；密码留空且用户名未变时保留原授权码。"""
    old = get_sender()
    pwd = password or (old["password"] if old and old["user"] == user else "")
    with get_conn(DB_PATH) as con:
        con.execute(
            """INSERT OR REPLACE INTO dsh_mail_sender
               (id, host, port, user, password, use_ssl, enabled, updated_at)
               VALUES (1, ?, ?, ?, ?, ?, ?, ?)""",
            (host, port, user, pwd, 1 if use_ssl else 0, 1 if enabled else 0, updated_at),
        )


def list_recipients() -> list[dict[str, Any]]:
    with get_conn(DB_PATH) as con:
        return _rows(con, "SELECT email, enabled, created_at FROM dsh_recipient ORDER BY created_at, email")


def set_recipients(items: list[dict[str, Any]], created_at: str) -> int:
    with get_conn(DB_PATH) as con:
        con.execute("DELETE FROM dsh_recipient")
        con.executemany(
            "INSERT INTO dsh_recipient (email, enabled, created_at) VALUES (?, ?, ?)",
            [(it["email"], 1 if it.get("enabled", True) else 0, created_at) for it in items],
        )
    return len(items)


def enabled_recipients() -> list[str]:
    return [r["email"] for r in list_recipients() if r["enabled"]]


def mail_configured() -> bool:
    s = get_sender()
    return bool(s and s["enabled"] and s["user"] and s["password"] and enabled_recipients())


def log_mail(
    *, sent_at: str, recipient: str, version: str,
    kind: str, status: str, error: str = "",
) -> None:
    with get_conn(DB_PATH) as con:
        con.execute(
            """INSERT INTO dsh_mail_log (sent_at, recipient, version, kind, status, error)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (sent_at, recipient, version, kind, status, error[:300]),
        )


def list_mail_logs(limit: int = 30) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 200))
    with get_conn(DB_PATH) as con:
        return _rows(con, "SELECT * FROM dsh_mail_log ORDER BY id DESC LIMIT ?", (limit,))


def notified_recipients(version: str, kind: str = "release") -> set[str]:
    with get_conn(DB_PATH) as con:
        rows = _rows(
            con,
            "SELECT DISTINCT recipient FROM dsh_mail_log "
            "WHERE version = ? AND kind = ? AND status = 'ok'",
            (version, kind),
        )
    return {r["recipient"] for r in rows}
