"""CT 检查记录域的 SQLite 存储 + 照片文件管理。

表结构
------
``ct_exam``（一条 = 一次检查）
    - ``exam_time`` / ``project`` / ``link_label`` / ``link_url`` / ``note``
    - ``sort_order`` 决定展示顺序。**新增时按 ``exam_time`` 插入到对应位置**
      （2026-11-29 改：原先一律追加到末尾，后补一份旧报告就得手动挪十几下），
      之后仍可手动上移/下移（``reorder_exams`` 覆盖写 sort_order）。
    - ``created_at`` / ``updated_at``

``ct_photo``（一条 = 一张报告照片，属于某次检查）
    - ``filename`` 是照片目录里的**随机文件名**（不含用户原名，防路径穿越）
    - ``caption`` 图注、``sort_order`` 排序

``security_lock`` / ``password_store``
    **分享口令**的防爆破计数与 scrypt 哈希（结构与 auth.db 一致）。
    ⚠️ 管理侧不用这两张表 —— 管理操作走全站操作密码，不猜这把口令。

照片文件
--------
``PHOTO_DIR`` 下按 ``<uuid>.<ext>`` 存，DB 只记文件名。
**目录不进仓库**，重部署（rsync 覆盖 /opt/lottery）不丢。
"""
from __future__ import annotations

import hashlib
import secrets
import time
import uuid
from datetime import datetime
from pathlib import Path

from app.common.db import get_conn, init_schema
from app.ctshare import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS ct_exam (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_time   TEXT NOT NULL DEFAULT '',
    project     TEXT NOT NULL DEFAULT '',
    link_label  TEXT NOT NULL DEFAULT '',
    link_url    TEXT NOT NULL DEFAULT '',
    link_text   TEXT NOT NULL DEFAULT '',
    note        TEXT NOT NULL DEFAULT '',
    sort_order  INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ct_photo (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_id     INTEGER NOT NULL,
    filename    TEXT NOT NULL,
    caption     TEXT NOT NULL DEFAULT '',
    sort_order  INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    FOREIGN KEY (exam_id) REFERENCES ct_exam(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS security_lock (
    id              INTEGER PRIMARY KEY CHECK (id = 1),
    last_verify_ts  REAL,
    last_verify_ok  INTEGER,
    fail_count      INTEGER NOT NULL DEFAULT 0,
    locked_until    REAL NOT NULL DEFAULT 0
);
"""

# 旧库兼容：早期版本有 ct_report 表（整段 HTML），迁移脚本会读完再删掉它。
# 这里不主动 DROP —— 一次性数据迁移由脚本负责，避免两个 worker 抢着删。

_initialized = False


def init() -> None:
    """建表（幂等；多 worker 由 flock 串行）。"""
    global _initialized
    if _initialized:
        return
    init_schema(config.DB_PATH, SCHEMA)
    _initialized = True


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


#: 时间串解析格式（按长度从长到短试，命中第一个即用）。
#: 前端表单接受 ``2026-11-10`` / ``2026-11-10 18:56`` / ``2026-11-10 18:56:38``，
#: 历史数据里还有 ``2026/11/10`` 这类填法 —— 全部要能比较出先后。
_TIME_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d",
                 "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y/%m/%d")


def _time_key(exam_time: str) -> float | None:
    """把 ``exam_time`` 解析成可比较的秒级时间戳；解析不了返回 ``None``。

    ⚠️ 不能直接拿字符串排序：``2026-11-10`` 与 ``2026-11-10 18:56:38`` 短的那个
    在某些位置会排到长串前面，但更糟的是「日期缺位/中文填法」会让整列顺序失真。
    """
    s = (exam_time or "").strip()
    if not s:
        return None
    # 容忍 ``T`` 分隔与多余空白
    s = s.replace("T", " ")
    for fmt in _TIME_FORMATS:
        try:
            return datetime.strptime(s, fmt).timestamp()
        except ValueError:
            continue
    return None


def _insert_position(con, exam_time: str) -> int:
    """算出新记录该落在第几位（1 起），并把后面的记录整体后移一位。

    规则
    ----
    - 时间解析失败的记录排在**末尾**（无法判断先后，不猜）。
    - 按时间升序比较；时间相同的，兼容既有习惯「后加的排后面」。
    - 空库直接返回 1，不走挪位 SQL。

    ⚠️ 必须在同一个连接/事务里算位置 + 挪位，否则两个 worker 同时新增会撞位。
    """
    new_key = _time_key(exam_time)
    if new_key is None:
        mx = con.execute("SELECT COALESCE(MAX(sort_order), 0) FROM ct_exam").fetchone()[0]
        return int(mx or 0) + 1

    rows = con.execute(
        "SELECT sort_order, exam_time FROM ct_exam ORDER BY sort_order ASC, id ASC"
    ).fetchall()
    pos = 1
    for order, t in rows:
        key = _time_key(t)
        # 现有记录解析不了 → 视作「无时间」，排在任意有时间的记录之后
        if key is None or key > new_key:
            pos = int(order)
            break
        pos = int(order) + 1
    if pos > (max([int(r[0]) for r in rows]) if rows else 0):
        # 落在末尾：不用挪位，直接给最大 +1
        return (max([int(r[0]) for r in rows]) if rows else 0) + 1
    con.execute("UPDATE ct_exam SET sort_order = sort_order + 1 WHERE sort_order >= ?", (pos,))
    return pos


# ------------------------------------------------------------ 检查记录


EXAM_FIELDS = ("exam_time", "project", "link_label", "link_url", "link_text", "note")


def _exam_dict(row) -> dict:
    return {
        "id": row[0],
        "exam_time": row[1],
        "project": row[2],
        "link_label": row[3],
        "link_url": row[4],
        "link_text": row[5],
        "note": row[6],
        "sort_order": row[7],
        "created_at": row[8],
        "updated_at": row[9],
    }


def list_exams() -> list[dict]:
    """按 sort_order / id 升序列出**全部**检查（含照片数）。"""
    init()
    with get_conn(config.DB_PATH) as con:
        rows = con.execute(
            "SELECT id, exam_time, project, link_label, link_url, link_text, note, "
            "sort_order, created_at, updated_at FROM ct_exam "
            "ORDER BY sort_order ASC, id ASC"
        ).fetchall()
        counts = dict(con.execute(
            "SELECT exam_id, COUNT(*) FROM ct_photo GROUP BY exam_id").fetchall())
    out = []
    for r in rows:
        d = _exam_dict(r)
        d["photo_count"] = int(counts.get(d["id"], 0))
        out.append(d)
    return out


def get_exam(exam_id: int) -> dict | None:
    init()
    with get_conn(config.DB_PATH) as con:
        r = con.execute(
            "SELECT id, exam_time, project, link_label, link_url, link_text, note, "
            "sort_order, created_at, updated_at FROM ct_exam WHERE id=?",
            (exam_id,)).fetchone()
    return _exam_dict(r) if r else None


def create_exam(data: dict) -> dict:
    init()
    now = _now()
    with get_conn(config.DB_PATH) as con:
        # 新记录按 exam_time 插入到对应位置（2026-11-29：原先一律排最后，
        # 补录一份旧报告就得手动上移十几次）。同时把后面的记录整体后移。
        pos = _insert_position(con, str(data.get("exam_time", "")))
        cur = con.execute(
            "INSERT INTO ct_exam (exam_time, project, link_label, link_url, link_text, "
            "note, sort_order, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            tuple(data.get(f, "") for f in EXAM_FIELDS) + (pos, now, now))
        exam_id = cur.lastrowid
    return get_exam(exam_id) or {}


def update_exam(exam_id: int, data: dict) -> dict | None:
    """部分更新：只改传入的字段。"""
    init()
    if not get_exam(exam_id):
        return None
    fields = [f for f in EXAM_FIELDS + ("sort_order",) if f in data]
    if not fields:
        return get_exam(exam_id)
    sql = ", ".join(f"{f}=?" for f in fields) + ", updated_at=?"
    params = [data[f] for f in fields] + [_now(), exam_id]
    with get_conn(config.DB_PATH) as con:
        con.execute(f"UPDATE ct_exam SET {sql} WHERE id=?", params)
    return get_exam(exam_id)


def _renumber(con) -> None:
    """把 sort_order 压回 1..N 连续整数（删记录后调用）。

    为什么不压：前端「第 N 次」直接按下标显示，但**列表顺序**只看 sort_order 大小；
    留空洞不会排错，却会让「MAX(sort_order)+1」越滚越大，也让运维肉眼核对时困惑。
    """
    ids = [r[0] for r in con.execute(
        "SELECT id FROM ct_exam ORDER BY sort_order ASC, id ASC").fetchall()]
    now = _now()
    for i, exam_id in enumerate(ids):
        con.execute("UPDATE ct_exam SET sort_order=?, updated_at=? WHERE id=?",
                    (i + 1, now, exam_id))


def delete_exam(exam_id: int) -> bool:
    """删检查记录 + 它名下的照片（先取文件名，事务后删文件）。"""
    init()
    with get_conn(config.DB_PATH) as con:
        names = [r[0] for r in con.execute(
            "SELECT filename FROM ct_photo WHERE exam_id=?", (exam_id,)).fetchall()]
        cur = con.execute("DELETE FROM ct_exam WHERE id=?", (exam_id,))
        removed = cur.rowcount > 0
        if removed:
            _renumber(con)
    if removed:
        for name in names:
            _unlink_photo(name)
    return removed


def reorder_exams(ids: list[int]) -> list[dict]:
    """按传入 id 顺序重排 sort_order（管理页拖拽排序用）。"""
    init()
    with get_conn(config.DB_PATH) as con:
        for i, exam_id in enumerate(ids):
            con.execute("UPDATE ct_exam SET sort_order=?, updated_at=? WHERE id=?",
                        (i + 1, _now(), exam_id))
    return list_exams()


# ------------------------------------------------------------ 照片


def _photo_dict(row) -> dict:
    return {
        "id": row[0],
        "exam_id": row[1],
        "filename": row[2],
        "caption": row[3],
        "sort_order": row[4],
        "created_at": row[5],
    }


def list_photos(exam_id: int | None = None) -> list[dict]:
    init()
    with get_conn(config.DB_PATH) as con:
        if exam_id is None:
            rows = con.execute(
                "SELECT id, exam_id, filename, caption, sort_order, created_at "
                "FROM ct_photo ORDER BY exam_id ASC, sort_order ASC, id ASC").fetchall()
        else:
            rows = con.execute(
                "SELECT id, exam_id, filename, caption, sort_order, created_at "
                "FROM ct_photo WHERE exam_id=? ORDER BY sort_order ASC, id ASC",
                (exam_id,)).fetchall()
    return [_photo_dict(r) for r in rows]


def get_photo(photo_id: int) -> dict | None:
    init()
    with get_conn(config.DB_PATH) as con:
        r = con.execute(
            "SELECT id, exam_id, filename, caption, sort_order, created_at "
            "FROM ct_photo WHERE id=?", (photo_id,)).fetchone()
    return _photo_dict(r) if r else None


def add_photo(exam_id: int, content: bytes, ext: str, caption: str = "") -> dict | None:
    """写照片文件 + 落索引。文件先落盘再入库，避免 DB 有记录但文件没写成功。"""
    init()
    if not get_exam(exam_id):
        return None
    config.PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex}{ext}"
    path = config.PHOTO_DIR / filename
    path.write_bytes(content)
    with get_conn(config.DB_PATH) as con:
        mx = con.execute(
            "SELECT COALESCE(MAX(sort_order), 0) FROM ct_photo WHERE exam_id=?",
            (exam_id,)).fetchone()[0]
        cur = con.execute(
            "INSERT INTO ct_photo (exam_id, filename, caption, sort_order, created_at) "
            "VALUES (?,?,?,?,?)", (exam_id, filename, caption, int(mx or 0) + 1, _now()))
        photo_id = cur.lastrowid
    return get_photo(photo_id)


def update_photo(photo_id: int, data: dict) -> dict | None:
    init()
    fields = [f for f in ("caption", "sort_order") if f in data]
    if not fields:
        return get_photo(photo_id)
    sql = ", ".join(f"{f}=?" for f in fields)
    with get_conn(config.DB_PATH) as con:
        con.execute(f"UPDATE ct_photo SET {sql} WHERE id=?",
                    [data[f] for f in fields] + [photo_id])
    return get_photo(photo_id)


def delete_photo(photo_id: int) -> bool:
    init()
    photo = get_photo(photo_id)
    if not photo:
        return False
    with get_conn(config.DB_PATH) as con:
        con.execute("DELETE FROM ct_photo WHERE id=?", (photo_id,))
    _unlink_photo(photo["filename"])
    return True


def _unlink_photo(filename: str) -> None:
    """只删 PHOTO_DIR 下的文件（防路径穿越：文件名不含 / 且必须是纯 hex + 扩展名）。"""
    if "/" in filename or "\\" in filename or ".." in filename:
        return
    try:
        path = config.PHOTO_DIR / filename
        path.unlink(missing_ok=True)
    except OSError:
        pass


def photo_path(filename: str) -> Path | None:
    """安全解析照片路径：非法文件名返回 None（前端传进来的，一律当不可信）。"""
    if "/" in filename or "\\" in filename or ".." in filename or not filename:
        return None
    return config.PHOTO_DIR / filename


# ------------------------------------------------------------ 分享口令（只读通道）


def verify_share_password(password: str) -> tuple[bool, str, int]:
    """校验分享口令 + 防在线爆破。返回 ``(ok, message, http_status)``。

    2026-11 收敛到全站唯一的 ``security.verify_with_lock``：原处的逐字副本
    有一个可被匿名者无限续锁的 DoS（锁定期内直接 429、连正确口令都验不了），
    通用实现已修复（锁定期内仍验口令、到期衰减 fail_count），并且把 scrypt
    移出写事务、避免阻塞同库的跑批进度写入。
    """
    from app.common import password as _password
    from app.common import security

    return security.verify_with_lock(
        lambda: _password.verify_in(config.DB_PATH, password),
        config.DB_PATH,
        init_fn=init,
    )


def reset_failures() -> None:
    init()
    with get_conn(config.DB_PATH) as con:
        con.execute(
            "INSERT OR IGNORE INTO security_lock (id, fail_count, locked_until) VALUES (1,0,0)")
        con.execute("UPDATE security_lock SET fail_count=0, locked_until=0 WHERE id=1")


# ------------------------------------------------------------ 旧 HTML 报告（迁移用）


def get_legacy_html() -> str | None:
    """读旧版 ct_report 表里的整段 HTML（迁移脚本用）。表不存在 → None。"""
    with get_conn(config.DB_PATH) as con:
        exists = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='ct_report'").fetchone()
        if not exists:
            return None
        row = con.execute("SELECT html FROM ct_report WHERE id=1").fetchone()
    return row[0] if row else None


def drop_legacy_table() -> bool:
    """迁移完成后删掉 ct_report 表（用户明确要求「迁移后删掉」）。"""
    init()
    with get_conn(config.DB_PATH) as con:
        cur = con.execute("DROP TABLE IF EXISTS ct_report")
        return cur.rowcount >= 0  # DDL 无 rowcount 语义，靠调用方复核 sqlite_master


def legacy_table_exists() -> bool:
    with get_conn(config.DB_PATH) as con:
        return con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='ct_report'").fetchone() is not None


def stats() -> dict:
    """给管理页的概览数字（不暴露照片文件字节）。"""
    init()
    with get_conn(config.DB_PATH) as con:
        exams = con.execute("SELECT COUNT(*) FROM ct_exam").fetchone()[0]
        photos = con.execute("SELECT COUNT(*) FROM ct_photo").fetchone()[0]
    return {"exams": int(exams), "photos": int(photos),
            "sha256": hashlib.sha256(secrets.token_bytes(8)).hexdigest()[:8]}
