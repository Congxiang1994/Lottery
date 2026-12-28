"""dsh-qa-mode 索引源监控公开接口。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException

from app.dsh_qa_mode import scheduler, store
from app.dsh_qa_mode.config import (
    CHECK_INTERVAL_SECONDS,
    GUIDE_URL,
    MANUAL_COOLDOWN_SECONDS,
    NPM_DOWNLOADS_MONTH,
    NPM_PAGE,
    PACKAGE,
    SOURCES,
)

router = APIRouter(prefix="/api/dsh-qa-mode", tags=["dsh-qa-mode"])


def _cooldown_left(last_manual: dict[str, Any] | None) -> int:
    if not last_manual:
        return 0
    try:
        when = datetime.strptime(last_manual["checked_at"], "%Y-%m-%d %H:%M:%S")
    except (ValueError, KeyError, TypeError):
        return 0
    return max(0, int(MANUAL_COOLDOWN_SECONDS - (datetime.now() - when).total_seconds()))


@router.get("/overview")
def get_overview() -> dict[str, Any]:
    """npm 真源、各索引源版本/下载量、巡检记录与调度状态（全公开，只读缓存）。"""
    rounds = store.list_rounds(12)
    last = rounds[0] if rounds else None
    return {
        "package": PACKAGE,
        "last_round": last,
        "sources": store.latest_sources(last["id"] if last else None),
        "rounds": rounds,
        "scheduler": scheduler.status(),
        "catalog": [
            {"id": sid, "name": name, "url": url, "kind": kind, "optional": optional, "note": note}
            for sid, name, url, kind, optional, note in SOURCES
        ],
        "links": {
            "npm": NPM_PAGE,
            "downloads": NPM_DOWNLOADS_MONTH,
            "guide": GUIDE_URL,
            "interval_seconds": CHECK_INTERVAL_SECONDS,
        },
    }


@router.post("/check")
async def check_now() -> dict[str, Any]:
    """手动触发一次索引源刷新（公开，60 秒冷却防刷）。"""
    last_manual = store.last_round(source="manual")
    if last_manual:
        wait = _cooldown_left(last_manual)
        if wait > 0:
            raise HTTPException(
                status_code=429,
                detail=f"刷新太频繁，请 {wait + 1} 秒后再试",
            )
    return await scheduler.run_round(manual=True)
