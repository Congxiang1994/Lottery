"""DeepSeek Harness 版本发布接口：公开只读 + 私密邮件通知管理。"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Cookie, HTTPException, Response

from app.common import admin
from app.dsh import crawler, mailer, scheduler, store
from app.dsh.config import (
    CHECK_INTERVAL_SECONDS,
    COOKIE_NAME,
    DEFAULT_SMTP_HOST,
    DEFAULT_SMTP_PORT,
    DEFAULT_SMTP_USE_SSL,
    MANUAL_COOLDOWN_SECONDS,
    MAX_RECIPIENTS,
    OFFICIAL_SITE,
    RELEASES_PAGE,
    SESSION_TTL_SECONDS,
)

router = APIRouter(prefix="/api/dsh", tags=["dsh"])
_require_session = admin.require

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _validate_email(value: str) -> str:
    email = value.strip()
    if not _EMAIL_RE.match(email) or len(email) > 120:
        raise HTTPException(status_code=422, detail=f"邮箱格式不正确：{value}")
    return email


def _cooldown_left(last_manual: dict[str, Any] | None) -> int:
    if not last_manual:
        return 0
    try:
        when = datetime.strptime(last_manual["checked_at"], "%Y-%m-%d %H:%M:%S")
    except (ValueError, KeyError, TypeError):
        return 0
    return max(0, int(MANUAL_COOLDOWN_SECONDS - (datetime.now() - when).total_seconds()))


# ------------------------------------------------------------ 公开接口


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
        "mail_enabled": store.mail_configured(),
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


# ------------------------------------------------------------ 私有管理：鉴权三件套


@router.post("/admin/auth")
def admin_auth(payload: dict, response: Response):
    return admin.login(payload, response, COOKIE_NAME, SESSION_TTL_SECONDS)


@router.get("/admin/session")
def admin_session(dsh_admin_session: str | None = Cookie(default=None)):
    return admin.session_state(dsh_admin_session)


@router.post("/admin/logout")
def admin_logout(response: Response):
    return admin.logout(response, COOKIE_NAME)


# ------------------------------------------------------------ 私有管理：配置与日志


@router.get("/admin/config")
def admin_config(dsh_admin_session: str | None = Cookie(default=None)) -> dict[str, Any]:
    _require_session(dsh_admin_session)
    return {
        "sender": store.public_sender(),
        "recipients": store.list_recipients(),
        "logs": store.list_mail_logs(30),
        "mail_enabled": store.mail_configured(),
        "latest_version": (store.latest_release() or {}).get("version", ""),
        "defaults": {
            "host": DEFAULT_SMTP_HOST,
            "port": DEFAULT_SMTP_PORT,
            "use_ssl": DEFAULT_SMTP_USE_SSL,
        },
    }


@router.put("/admin/recipients")
def admin_set_recipients(
    payload: dict, dsh_admin_session: str | None = Cookie(default=None),
) -> dict[str, Any]:
    _require_session(dsh_admin_session)
    raw = payload.get("items")
    if raw is None:
        raw = [{"email": e} for e in (payload.get("emails") or [])]
    if not isinstance(raw, list):
        raise HTTPException(status_code=422, detail="收件人列表格式不正确")

    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in raw:
        email = _validate_email(str((entry or {}).get("email", "") if isinstance(entry, dict) else entry))
        key = email.lower()
        if key in seen:
            continue
        seen.add(key)
        items.append({
            "email": email,
            "enabled": bool(entry.get("enabled", True)) if isinstance(entry, dict) else True,
        })
    if len(items) > MAX_RECIPIENTS:
        raise HTTPException(status_code=422, detail=f"收件人最多 {MAX_RECIPIENTS} 个")
    count = store.set_recipients(items, crawler.now_str())
    return {"ok": True, "count": count, "recipients": store.list_recipients()}


@router.put("/admin/sender")
def admin_set_sender(
    payload: dict, dsh_admin_session: str | None = Cookie(default=None),
) -> dict[str, Any]:
    _require_session(dsh_admin_session)
    host = str(payload.get("host") or "").strip()
    user = _validate_email(str(payload.get("user") or ""))
    password = str(payload.get("password") or "").strip()
    if not host or len(host) > 120 or any(c.isspace() for c in host):
        raise HTTPException(status_code=422, detail="SMTP 服务器地址不正确")
    try:
        port = int(payload.get("port") or DEFAULT_SMTP_PORT)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail="SMTP 端口必须是数字") from exc
    if not (1 <= port <= 65535):
        raise HTTPException(status_code=422, detail="SMTP 端口需在 1–65535 之间")
    if not password and not (store.get_sender() or {}).get("password"):
        raise HTTPException(status_code=422, detail="请填写 SMTP 授权码/密码")

    store.save_sender(
        host=host,
        port=port,
        user=user,
        password=password,
        use_ssl=bool(payload.get("use_ssl", DEFAULT_SMTP_USE_SSL)),
        enabled=bool(payload.get("enabled", True)),
        updated_at=crawler.now_str(),
    )
    return {"ok": True, "sender": store.public_sender()}


@router.post("/admin/test")
async def admin_test_mail(
    payload: dict | None = None, dsh_admin_session: str | None = Cookie(default=None),
) -> dict[str, Any]:
    _require_session(dsh_admin_session)
    sender = store.get_sender()
    if not (sender and sender["enabled"] and sender["user"] and sender["password"]):
        raise HTTPException(status_code=400, detail="发件人尚未配置或已停用，请先保存 SMTP 配置")

    body_payload = payload or {}
    target = body_payload.get("to")
    recipients = (
        [_validate_email(str(target))]
        if target else store.enabled_recipients()
    )
    if not recipients:
        raise HTTPException(status_code=400, detail="没有启用的收件人，请先添加邮箱")

    subject = "[测试] DeepSeek Harness 版本通知"
    body = "这是一封来自家庭站点的测试邮件。\n若收到说明 SMTP 发件人配置正常，新版本发布时会自动通知。"

    results = await asyncio.to_thread(
        _send_mails, sender, recipients, subject, body, "-", "test",
    )
    return {"ok": all(r["ok"] for r in results), "results": results}


@router.post("/admin/notify")
async def admin_notify_latest(
    payload: dict | None = None, dsh_admin_session: str | None = Cookie(default=None),
) -> dict[str, Any]:
    """手动把当前最新版本发给全部启用收件人，或 ``{"to": "..."}`` 指定单个收件人。"""
    _require_session(dsh_admin_session)
    sender = store.get_sender()
    if not (sender and sender["enabled"] and sender["user"] and sender["password"]):
        raise HTTPException(status_code=400, detail="发件人尚未配置或已停用，请先保存 SMTP 配置")
    latest = store.latest_release()
    if not latest:
        raise HTTPException(status_code=503, detail="暂无版本数据，请先执行一次巡检")

    target = (payload or {}).get("to")
    recipients = (
        [_validate_email(str(target))]
        if target else store.enabled_recipients()
    )
    if not recipients:
        raise HTTPException(status_code=400, detail="没有启用的收件人，请先添加邮箱")

    version = latest["version"]
    subject = mailer.release_subject(version)
    body = mailer.release_body(
        version, latest.get("published_at", ""),
        latest.get("html_url", ""), latest.get("notes", ""),
    )
    results = await asyncio.to_thread(
        _send_mails, sender, recipients, subject, body, version, "manual",
    )
    return {
        "ok": all(r["ok"] for r in results),
        "version": version,
        "results": results,
    }


def _send_mails(
    sender: dict[str, Any], recipients: list[str], subject: str,
    body: str, version: str, kind: str,
) -> list[dict[str, Any]]:
    """阻塞 SMTP 发送 + 写投递日志（由 asyncio.to_thread 调用）。"""
    results: list[dict[str, Any]] = []
    sent_at = crawler.now_str()
    for to in recipients:
        ok, err = mailer.send_mail(sender, to, subject, body)
        store.log_mail(
            sent_at=sent_at, recipient=to, version=version, kind=kind,
            status="ok" if ok else "failed", error=err,
        )
        results.append({"recipient": to, "ok": ok, "error": err})
    return results
