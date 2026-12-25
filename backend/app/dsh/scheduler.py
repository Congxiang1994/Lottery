"""DeepSeek Harness 版本巡检调度循环（每小时一轮）。

多 worker 防重复：沿用 smzdm 的文件 flock（非阻塞）抢本轮执行权，
持有者进程崩溃后内核自动释放锁，天然自愈。
看门狗：每 60s 巡检循环任务存活与心跳，异常退出或心跳停滞则重启。
"""
from __future__ import annotations

import asyncio
import fcntl
import logging
import os
import time
from datetime import datetime
from typing import Any

from app.dsh import crawler, store
from app.dsh import mailer
from app.dsh.config import CHECK_INTERVAL_SECONDS, DB_PATH

_loop_task: asyncio.Task | None = None
_watchdog_task: asyncio.Task | None = None
_stopping = False
_logger = logging.getLogger("uvicorn.error")

_last_round_wall: str = ""
_last_round_mono: float = 0.0
_last_heartbeat_mono: float = 0.0
_last_result: dict[str, Any] = {}
_round_restarts: int = 0
_started_wall: str = ""

_LOCK_PATH = DB_PATH.parent / "dsh_fetch.lock"
_WATCHDOG_INTERVAL_SECONDS = 60
_STALL_SECONDS = 180


def _dispatch_release_mails(release: dict[str, Any]) -> tuple[int, int]:
    """给所有未通知过的启用收件人发新版邮件，返回 (成功数, 失败数)。"""
    sender = store.get_sender()
    if not (sender and sender["enabled"] and sender["user"] and sender["password"]):
        return 0, 0
    recipients = store.enabled_recipients()
    if not recipients:
        return 0, 0
    version = release["version"]
    todo = [r for r in recipients if r not in store.notified_recipients(version)]
    if not todo:
        return 0, 0
    subject = mailer.release_subject(version)
    body = mailer.release_body(
        version, release.get("published_at", ""),
        release.get("html_url", ""), release.get("notes", ""),
    )
    sent_at = crawler.now_str()
    sent = failed = 0
    for to in todo:
        ok, err = mailer.send_mail(sender, to, subject, body)
        store.log_mail(
            sent_at=sent_at, recipient=to, version=version, kind="release",
            status="ok" if ok else "failed", error=err,
        )
        if ok:
            sent += 1
        else:
            failed += 1
    return sent, failed


async def run_round(*, manual: bool = False) -> dict[str, Any]:
    """执行一轮巡检，返回摘要并写 dsh_check。

    manual=True 跳过 flock（页面「立即检查」必须真跑），由调用方做冷却限流。
    """
    lock_fd = -1
    if not manual:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        lock_fd = os.open(str(_LOCK_PATH), os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(lock_fd)
            return {"ok": False, "skipped": True, "reason": "其它 worker 正在巡检"}

    started = time.monotonic()
    checked_at = crawler.now_str()
    source = "manual" if manual else "scheduler"
    previous = store.latest_release()
    prev_version = previous["version"] if previous else ""
    mail_sent = mail_failed = 0

    try:
        releases, meta = await crawler.fetch_releases()
        rows = [r.to_row() for r in releases]
        store.upsert_releases(rows, checked_at)
        latest_version = rows[0]["version"]
        is_new = bool(prev_version) and latest_version != prev_version
        store.record_check(
            checked_at=checked_at,
            status="ok",
            latest_version=latest_version,
            previous_version=prev_version,
            is_new=is_new,
            releases_count=len(rows),
            elapsed_ms=round((time.monotonic() - started) * 1000),
            source=source,
        )
        store.cleanup()
        if is_new:
            # SMTP 是阻塞 IO，放线程池执行，失败不影响巡检成功状态
            mail_sent, mail_failed = await asyncio.to_thread(_dispatch_release_mails, rows[0])
        result = {
            "ok": True,
            "checked_at": checked_at,
            "latest_version": latest_version,
            "previous_version": prev_version,
            "is_new": is_new,
            "releases_count": len(rows),
            "elapsed_ms": round((time.monotonic() - started) * 1000),
            "error": "",
            "site_error": meta.get("site_error", ""),
            "source": source,
            "mail_sent": mail_sent,
            "mail_failed": mail_failed,
        }
        if is_new:
            _logger.info(
                "dsh 发现新版本：%s → %s（%s，通知邮件成功 %d / 失败 %d）",
                prev_version, latest_version, rows[0]["html_url"], mail_sent, mail_failed,
            )
        return result
    except Exception as exc:  # noqa: BLE001 —— 单轮失败必须留痕，不允许终止循环
        error = f"{type(exc).__name__}: {exc}"[:300]
        store.record_check(
            checked_at=checked_at,
            status="failed",
            latest_version=prev_version,
            previous_version=prev_version,
            elapsed_ms=round((time.monotonic() - started) * 1000),
            error=error,
            source=source,
        )
        _logger.warning("dsh 巡检单轮失败：%s", error)
        return {
            "ok": False,
            "checked_at": checked_at,
            "latest_version": prev_version,
            "previous_version": prev_version,
            "is_new": False,
            "releases_count": 0,
            "elapsed_ms": round((time.monotonic() - started) * 1000),
            "error": error,
            "source": source,
            "mail_sent": 0,
            "mail_failed": 0,
        }
    finally:
        if lock_fd >= 0:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)


async def _loop() -> None:
    global _last_round_wall, _last_round_mono, _last_heartbeat_mono, _last_result
    _logger.info("dsh 版本巡检循环启动（间隔 %d 秒）", CHECK_INTERVAL_SECONDS)
    while True:
        try:
            _last_heartbeat_mono = time.monotonic()
            _last_result = await run_round()
            if not _last_result.get("skipped"):
                _last_round_wall = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                _last_round_mono = time.monotonic()
        except asyncio.CancelledError:
            raise
        except Exception:
            _logger.exception("dsh 巡检循环单轮异常")
        # 分段 sleep：既能更新心跳供看门狗判活，也能在 stop() 时及时退出
        remaining = CHECK_INTERVAL_SECONDS
        while remaining > 0:
            step = min(_WATCHDOG_INTERVAL_SECONDS, remaining)
            try:
                await asyncio.sleep(step)
            except asyncio.CancelledError:
                raise
            except Exception:
                _logger.exception("dsh 巡检 sleep 异常")
            _last_heartbeat_mono = time.monotonic()
            remaining -= step


def _on_loop_done(task: asyncio.Task) -> None:
    if _stopping:
        return
    if task.cancelled():
        _logger.error("dsh 巡检循环被取消（看门狗将重启）")
        return
    exc = task.exception()
    if exc is not None:
        _logger.error("dsh 巡检循环异常终止：%r（看门狗将重启）", exc, exc_info=exc)
    else:
        _logger.error("dsh 巡检循环提前退出（看门狗将重启）")


async def _watchdog() -> None:
    global _loop_task, _round_restarts, _last_heartbeat_mono
    while True:
        try:
            await asyncio.sleep(_WATCHDOG_INTERVAL_SECONDS)
            dead = _loop_task is None or _loop_task.done()
            stalled = (
                bool(_last_heartbeat_mono)
                and (time.monotonic() - _last_heartbeat_mono) > _STALL_SECONDS
            )
            if not (dead or stalled):
                continue
            _round_restarts += 1
            _logger.error("dsh 巡检循环失活，看门狗第 %d 次重启", _round_restarts)
            old = _loop_task
            if old is not None and not old.done():
                old.cancel()
                try:
                    await old
                except asyncio.CancelledError:
                    pass
                except Exception:
                    pass
            _last_heartbeat_mono = 0.0
            _loop_task = asyncio.get_running_loop().create_task(_loop())
            _loop_task.add_done_callback(_on_loop_done)
        except asyncio.CancelledError:
            raise
        except Exception:
            _logger.exception("dsh 看门狗巡检异常")


def start() -> None:
    global _loop_task, _watchdog_task, _stopping, _started_wall
    store.init()
    if _loop_task is None or _loop_task.done():
        _loop_task = asyncio.get_running_loop().create_task(_loop())
        _loop_task.add_done_callback(_on_loop_done)
    if _watchdog_task is None or _watchdog_task.done():
        _watchdog_task = asyncio.get_running_loop().create_task(_watchdog())
    _stopping = False
    _started_wall = datetime.now().strftime("%Y-%m-%d %H:%M:%S")


async def stop() -> None:
    global _loop_task, _watchdog_task, _stopping
    _stopping = True
    for t in (_watchdog_task, _loop_task):
        if t is not None:
            t.cancel()
            try:
                await t
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
    _watchdog_task = None
    _loop_task = None


def status() -> dict[str, Any]:
    last_round = _last_round_wall
    age = round(time.monotonic() - _last_round_mono, 1) if _last_round_mono else None
    if not last_round:
        # 两个 worker 里只有一个抢到 flock 真跑，另一个跳过本轮；
        # 用库里最近一次成功巡检兜底，避免它报「从未巡检」。
        ok = store.last_check(status="ok")
        if ok:
            last_round = ok["checked_at"]
            try:
                age = (datetime.now() - datetime.strptime(last_round, "%Y-%m-%d %H:%M:%S")).total_seconds()
            except (ValueError, TypeError):
                age = None
    return {
        "alive": _loop_task is not None and not _loop_task.done(),
        "watchdog_alive": _watchdog_task is not None and not _watchdog_task.done(),
        "last_round": last_round,
        "round_age_seconds": age,
        "restarts": _round_restarts,
        "interval_seconds": CHECK_INTERVAL_SECONDS,
        "started_at": _started_wall or None,
        "last_result": _last_result,
    }
