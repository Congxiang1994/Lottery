"""DeepSeek Harness 版本通知邮件发送（纯 SMTP，不碰数据库）。"""
from __future__ import annotations

import logging
import smtplib
from email.header import Header
from email.message import EmailMessage
from email.utils import formataddr
from typing import Any

from app.dsh.config import SMTP_TIMEOUT_SECONDS

_logger = logging.getLogger("uvicorn.error")


def build_message(sender_user: str, to_addr: str, subject: str, body: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((str(Header("DeepSeek Harness 版本监控", "utf-8")), sender_user))
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg.set_content(body, charset="utf-8")
    return msg


def release_subject(version: str) -> str:
    return f"DeepSeek Harness 新版本 v{version} 发布"


def release_body(version: str, published_at: str, html_url: str, notes: str = "") -> str:
    lines = [
        "DeepSeek Harness 发现新版本：",
        "",
        f"版本号：v{version}",
        f"发布时间：{published_at}",
        f"发布说明：{html_url}",
    ]
    if notes:
        lines += ["", "更新摘要：", notes]
    lines += ["", "（由家庭站点自动巡检发送，每小时检查一次）"]
    return "\n".join(lines)


def send_mail(sender: dict[str, Any], to_addr: str, subject: str, body: str) -> tuple[bool, str]:
    """发送一封 SMTP 邮件，返回 (ok, error)。异常不外抛，交由调用方记日志。"""
    msg = build_message(str(sender["user"]), to_addr, subject, body)
    host = str(sender["host"])
    port = int(sender["port"])
    use_ssl = bool(sender["use_ssl"])
    smtp: smtplib.SMTP | None = None
    try:
        if use_ssl:
            smtp = smtplib.SMTP_SSL(host, port, timeout=SMTP_TIMEOUT_SECONDS)
        else:
            smtp = smtplib.SMTP(host, port, timeout=SMTP_TIMEOUT_SECONDS)
            smtp.ehlo()
            smtp.starttls()
            smtp.ehlo()
        smtp.login(str(sender["user"]), str(sender["password"]))
        smtp.send_message(msg)
        return True, ""
    except Exception as exc:  # noqa: BLE001 —— 发信失败必须转成可展示的错误
        err = f"{type(exc).__name__}: {exc}"[:300]
        _logger.warning("dsh 邮件发送失败（%s → %s）：%s", sender.get("user"), to_addr, err)
        return False, err
    finally:
        if smtp is not None:
            try:
                smtp.quit()
            except Exception:
                pass
