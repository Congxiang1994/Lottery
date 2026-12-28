"""dsh-qa-mode 索引源巡检调度循环（每小时一轮）。

多 worker 防重复：沿用 dsh 模块的文件 flock（非阻塞）抢本轮执行权，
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

from app.dsh_qa_mode import crawler, store
from app.dsh_qa_mode.config import CHECK_INTERVAL_SECONDS, DB_PATH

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

_LOCK_PATH = DB_PATH.parent / "dsh_qa_mode_fetch.lock"
_WATCHDOG_INTERVAL_SECONDS = 60
_STALL_SECONDS = 180


async def run_round(*, manual: bool = False) -> dict[str, Any]:
    """执行一轮索引源巡检并写 qa_round / qa_snapshot。

    manual=True 跳过 flock（页面「立即刷新」必须真跑），由调用方做冷却限流。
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
    previous = store.last_round()
    prev_version = previous["npm_latest"] if previous else ""

    try:
        cache = store.http_cache_map()
        npm, results, cache_updates = await crawler.fetch_round(cache=cache)
        elapsed_ms = round((time.monotonic() - started) * 1000)
        latest_version = npm["latest"]
        row = store.record_round(
            checked_at=checked_at,
            status="ok",
            npm=npm,
            results=results,
            cache_updates=cache_updates,
            elapsed_ms=elapsed_ms,
            source=source,
        )
        store.cleanup()
        result = {
            "ok": True,
            "checked_at": checked_at,
            "npm_latest": latest_version,
            "previous_version": prev_version,
            "is_new": bool(prev_version) and latest_version != prev_version,
            "listed_count": row["listed_count"],
            "outdated_count": row["outdated_count"],
            "absent_count": row["absent_count"],
            "unreachable_count": row["unreachable_count"],
            "elapsed_ms": elapsed_ms,
            "error": "",
            "source": source,
        }
        return result
    except Exception as exc:  # noqa: BLE001 —— 单轮失败必须留痕，不允许终止循环
        error = f"{type(exc).__name__}: {exc}"[:300]
        elapsed_ms = round((time.monotonic() - started) * 1000)
        store.record_round(
            checked_at=checked_at,
            status="failed",
            npm={"latest": prev_version} if prev_version else None,
            elapsed_ms=elapsed_ms,
            error=error,
            source=source,
        )
        _logger.warning("dsh-qa-mode 巡检单轮失败：%s", error)
        return {
            "ok": False,
            "checked_at": checked_at,
            "npm_latest": prev_version,
            "previous_version": prev_version,
            "is_new": False,
            "listed_count": 0,
            "outdated_count": 0,
            "absent_count": 0,
            "unreachable_count": 0,
            "elapsed_ms": elapsed_ms,
            "error": error,
            "source": source,
        }
    finally:
        if lock_fd >= 0:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)


async def _loop() -> None:
    global _last_round_wall, _last_round_mono, _last_heartbeat_mono, _last_result
    _logger.info("dsh-qa-mode 索引巡检循环启动（间隔 %d 秒）", CHECK_INTERVAL_SECONDS)

    async def _beat() -> None:
        global _last_heartbeat_mono
        while True:
            await asyncio.sleep(20)
            _last_heartbeat_mono = time.monotonic()

    while True:
        ticker = asyncio.create_task(_beat())
        try:
            _last_heartbeat_mono = time.monotonic()
            _last_result = await run_round()
            if not _last_result.get("skipped"):
                _last_round_wall = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                _last_round_mono = time.monotonic()
        except asyncio.CancelledError:
            ticker.cancel()
            raise
        except Exception:
            _logger.exception("dsh-qa-mode 巡检循环单轮异常")
        finally:
            ticker.cancel()
            try:
                await ticker
            except asyncio.CancelledError:
                pass
        remaining = CHECK_INTERVAL_SECONDS
        while remaining > 0:
            step = min(_WATCHDOG_INTERVAL_SECONDS, remaining)
            try:
                await asyncio.sleep(step)
            except asyncio.CancelledError:
                raise
            except Exception:
                _logger.exception("dsh-qa-mode 巡检 sleep 异常")
            _last_heartbeat_mono = time.monotonic()
            remaining -= step


def _on_loop_done(task: asyncio.Task) -> None:
    if _stopping:
        return
    if task.cancelled():
        _logger.error("dsh-qa-mode 巡检循环被取消（看门狗将重启）")
        return
    exc = task.exception()
    _logger.error("dsh-qa-mode 巡检循环异常终止：%r（看门狗将重启）", exc, exc_info=exc)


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
            _logger.error("dsh-qa-mode 巡检循环失活，看门狗第 %d 次重启", _round_restarts)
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
            _logger.exception("dsh-qa-mode 看门狗巡检异常")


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
        ok = store.last_round()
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
