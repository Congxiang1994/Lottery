"""DeepSeek Harness 官网与官方 Releases 抓取解析。

纯网络 + 解析，不碰数据库；便于离线用固定 payload 写回归用例。
"""
from __future__ import annotations

import html
import re
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

import httpx

from app.dsh.config import (
    HTTP_TIMEOUT_SECONDS,
    OFFICIAL_SITE,
    RELEASES_API,
    RELEASES_PAGE,
    USER_AGENT,
)


class CrawlError(Exception):
    """抓取或解析失败（由 scheduler 记为一次 failed 巡检）。"""


@dataclass
class Release:
    tag: str
    version: str
    title: str
    published_at: str
    html_url: str
    prerelease: int
    notes: str

    def to_row(self) -> dict[str, Any]:
        return asdict(self)


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_version(tag: str) -> str:
    """``dsh-v0.4.0-alpha.1`` → ``0.4.0-alpha.1``。"""
    return re.sub(r"^(?:dsh-)?v", "", tag.strip(), flags=re.I)


def extract_notes(body: str) -> str:
    """从 Release 正文提取中文更新摘要（优先 cn- 段，最多 8 行 / 600 字）。"""
    if not body:
        return ""
    m = re.search(
        r'<h3[^>]*id="cn-[^"]*"[^>]*>(.*?)</h3>(.*?)(?=<h3[^>]*id="en-|$)',
        body, re.S | re.I,
    )
    chunk = m.group(2) if m else body
    chunk = re.sub(r"<br\s*/?>", "\n", chunk, flags=re.I)
    chunk = re.sub(r"</(p|div|li|h[1-6]|tr)>", "\n", chunk, flags=re.I)
    chunk = re.sub(r"<[^>]+>", "", chunk)
    chunk = html.unescape(chunk)
    lines = [re.sub(r"^\s*[-*]\s*", "• ", ln.strip(), flags=re.M) for ln in chunk.splitlines()]
    lines = [ln.strip() for ln in lines if ln.strip() and not ln.startswith("Full Changelog")]
    return "\n".join(lines[:8])[:600]


def parse_releases(payload: Any) -> list[Release]:
    """解析 GitHub Releases JSON，按发布时间倒序。"""
    if not isinstance(payload, list):
        raise CrawlError("官方 Releases 接口返回格式异常")
    out: list[Release] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        tag = str(item.get("tag_name") or "").strip()
        if not tag:
            continue
        out.append(Release(
            tag=tag,
            version=parse_version(tag),
            title=str(item.get("name") or tag).strip(),
            published_at=str(item.get("published_at") or item.get("created_at") or ""),
            html_url=str(item.get("html_url") or RELEASES_PAGE).strip(),
            prerelease=1 if item.get("prerelease") else 0,
            notes=extract_notes(str(item.get("body") or "")),
        ))
    out.sort(key=lambda r: r.published_at, reverse=True)
    return out


def parse_harness_page(text: str) -> dict[str, bool]:
    """确认抓到的是官网 Harness 页，且它确实指向官方开源仓库。"""
    return {
        "official_page_ok": "DeepSeek Harness" in text,
        "repo_linked": bool(re.search(r"github\.com/deepseek-ai/deepseek-harness", text, re.I)),
    }


async def fetch_releases() -> tuple[list[Release], dict[str, Any]]:
    """巡检一轮：官网入口 + 官方 Releases 清单。

    官网只做可用性确认；即使官网短暂异常，只要官方 Releases 可达仍算本轮成功。
    """
    meta: dict[str, Any] = {
        "official_site_ok": False,
        "repo_linked": False,
        "site_error": "",
        "source": RELEASES_API,
    }
    headers = {"User-Agent": USER_AGENT}
    async with httpx.AsyncClient(
        timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=True, headers=headers,
    ) as client:
        try:
            resp = await client.get(OFFICIAL_SITE)
            if resp.status_code == 200:
                meta.update(parse_harness_page(resp.text))
            else:
                meta["site_error"] = f"官网 HTTP {resp.status_code}"
        except httpx.HTTPError as exc:
            meta["site_error"] = f"官网抓取失败：{type(exc).__name__}"

        try:
            resp = await client.get(
                RELEASES_API, headers={"Accept": "application/vnd.github+json"},
            )
        except httpx.HTTPError as exc:
            raise CrawlError(f"官方 Releases 请求失败：{type(exc).__name__}: {exc}") from exc
        if resp.status_code != 200:
            raise CrawlError(f"官方 Releases 接口返回 HTTP {resp.status_code}")
        try:
            payload = resp.json()
        except ValueError as exc:
            raise CrawlError("官方 Releases 接口返回非 JSON") from exc

    releases = parse_releases(payload)
    if not releases:
        raise CrawlError("官方 Releases 列表为空")
    return releases, meta
