"""DeepSeek Harness 版本发布公开接口。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException

from app.dsh import scheduler, store
from app.dsh.config import (
    CHECK_INTERVAL_SECONDS,
    MANUAL_COOLDOWN_SECONDS,
    OFFICIAL_SITE,
    RELEASES_PAGE,
)

router = APIRouter(prefix="/api/dsh", tags=["dsh"])


def _cooldown_left(last_manual: dict[str, Any] | None) -> int:
    if not last_manual:
        return 0
    try:
        when = datetime.strptime(last_manual["checked_at"], "%Y-%m-%d %H:%M:%S")
    except (ValueError, KeyError, TypeError):
        return 0
    return max(0, int(MANUAL_COOLDOWN_SECONDS - (datetime.now() - when).total_seconds()))


@router.get("/releases")
def get_releases() -> dict[str, Any]:
    """最新版本、发布清单、巡检记录与调度状态（全公开，只读缓存）。"""
    releases = store.list_releases(30)
    checks = store.list_checks(12)
    new_check = store.recent_new_check(24)
    return {
        "latest": releases[0] if releases else None,
        "releases": releases,
        "checks": checks,
        "last_check": checks[0] if checks else None,
        "new_detected": bool(new_check),
        "new_check": new_check,
        "scheduler": scheduler.status(),
        "sources": {
            "official_site": OFFICIAL_SITE,
            "releases_page": RELEASES_PAGE,
            "interval_seconds": CHECK_INTERVAL_SECONDS,
        },
    }


@router.post("/check")
async def check_now() -> dict[str, Any]:
    """手动触发一次巡检（公开，60 秒冷却防刷）。"""
    last_manual = store.last_check(source="manual")
    if last_manual:
        wait = _cooldown_left(last_manual)
        if wait > 0:
            raise HTTPException(
                status_code=429,
                detail=f"检查太频繁，请 {wait + 1} 秒后再试",
            )
    return await scheduler.run_round(manual=True)
