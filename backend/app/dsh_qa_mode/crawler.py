"""dsh-qa-mode 的 npm 真源与各索引源抓取解析。

纯网络 + 解析，不碰数据库；便于离线用固定 payload 写回归用例。
判定逻辑对齐 ``dsh-qa-mode/scripts/check-indexes.mjs``：
版本取 ``versions[]`` 中的最高 SemVer（不依赖数组顺序），
其次从 ``install`` 命令提取，最后回退 ``version`` 字段。
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime
from typing import Any

import httpx

from app.dsh_qa_mode.config import (
    HTTP_TIMEOUT_SECONDS,
    NPM_DOWNLOADS_MONTH,
    NPM_DOWNLOADS_WEEK,
    NPM_REGISTRY,
    PACKAGE,
    SOURCES,
    SOURCE_DEADLINE_SECONDS,
    USER_AGENT,
)

SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?", re.I)
INSTALL_VERSION_RE = re.compile(
    rf"{re.escape(PACKAGE)}@(\d+\.\d+\.\d+[^\s\"']*)", re.I
)
DOWNLOADS_LABEL_RE = re.compile(r"^downloads-(.+)$", re.I)


class CrawlError(Exception):
    """抓取或解析失败（由 scheduler 记为一次 failed 巡检）。"""


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def version_key(version: str) -> tuple[Any, ...] | None:
    """把 SemVer 转成可比较元组；正式版高于同版本预发布。"""
    m = SEMVER_RE.match(str(version or "").strip())
    if not m:
        return None
    core = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    pre = m.group(4)
    if not pre:
        return (*core, 1, ())
    parts = tuple(
        (0, int(p)) if p.isdigit() else (1, p)
        for p in pre.split(".")
    )
    return (*core, 0, parts)


def pick_version(entry: dict[str, Any]) -> str | None:
    """取 ``versions`` 里的最高 SemVer，避免依赖上游排序。"""
    v = entry.get("versions")
    if v is None:
        return None
    if isinstance(v, dict):
        values = [str(k) for k in v.keys()]
    elif isinstance(v, list):
        values = []
        for item in v:
            if isinstance(item, str):
                values.append(item)
            elif isinstance(item, dict) and item.get("version"):
                values.append(str(item["version"]))
    else:
        return None
    valid = [x for x in values if version_key(x) is not None]
    if not valid:
        return values[0] if values else None
    return max(valid, key=lambda x: version_key(x) or ())


def version_of(entry: dict[str, Any] | None) -> str | None:
    if not isinstance(entry, dict):
        return None
    from_versions = pick_version(entry)
    if from_versions:
        return from_versions
    install = entry.get("install")
    if isinstance(install, str):
        m = INSTALL_VERSION_RE.search(install)
        if m:
            return m.group(1)
    ver = entry.get("version")
    return str(ver) if isinstance(ver, str) and ver.strip() else None


def find_entry(data: Any) -> dict[str, Any] | None:
    """从任意索引 JSON（format 1 或 dsh.so 检索 feed）里定位本插件条目。"""
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        for key in ("plugins", "items", "entries"):
            if isinstance(data.get(key), list):
                items = data[key]
                break
        else:
            return None
    else:
        return None
    for item in items:
        if not isinstance(item, dict):
            continue
        names = [
            str(item.get(k)).lower()
            for k in ("name", "alias", "id", "title", "slug")
            if isinstance(item.get(k), str)
        ]
        if any(
            n == PACKAGE
            or n.endswith(f"/{PACKAGE}")
            or n.startswith(f"{PACKAGE}-congxiang1994")
            for n in names
        ):
            return item
    return None


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def extract_downloads(entry: dict[str, Any]) -> tuple[int | None, str]:
    """提取索引自带的下载量（各源口径不同）与标签文案。"""
    meta = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
    sort_keys = meta.get("sortKeys") if isinstance(meta.get("sortKeys"), dict) else {}
    npm_dl = entry.get("npmDownloads") if isinstance(entry.get("npmDownloads"), dict) else {}
    candidates = [
        sort_keys.get("downloads_30d"),
        sort_keys.get("downloads30d"),
        sort_keys.get("downloads"),
        npm_dl.get("month"),
        npm_dl.get("total"),
        entry.get("downloads_30d"),
        entry.get("downloads"),
    ]
    for raw in candidates:
        n = _as_int(raw)
        if n is not None:
            return n, ""
        if isinstance(raw, dict):
            for k in ("month", "total", "last_month", "value"):
                n = _as_int(raw.get(k))
                if n is not None:
                    return n, ""
    labels = meta.get("labels") if isinstance(meta.get("labels"), list) else []
    for label in labels:
        if isinstance(label, str):
            m = DOWNLOADS_LABEL_RE.match(label.strip())
            if m:
                return None, m.group(1)
    return None, ""


def extract_stars(entry: dict[str, Any]) -> int | None:
    meta = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
    sort_keys = meta.get("sortKeys") if isinstance(meta.get("sortKeys"), dict) else {}
    for raw in (
        sort_keys.get("github_stars"),
        sort_keys.get("github-stars"),
        sort_keys.get("stars"),
        entry.get("stars"),
    ):
        n = _as_int(raw)
        if n is not None:
            return n
    return None


def classify(entry: dict[str, Any] | None, latest: str | None) -> tuple[str, str | None, int | None, str, int | None]:
    """返回 ``(status, version, downloads, downloads_label, stars)``。"""
    if not isinstance(entry, dict):
        return "absent", None, None, "", None
    version = version_of(entry)
    downloads, downloads_label = extract_downloads(entry)
    stars = extract_stars(entry)
    if not version:
        return "unknown_version", None, downloads, downloads_label, stars
    if latest and version != latest:
        return "outdated", version, downloads, downloads_label, stars
    return "listed", version, downloads, downloads_label, stars


def parse_npm_registry(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise CrawlError("npm registry 返回格式异常")
    latest = (payload.get("dist-tags") or {}).get("latest")
    if not isinstance(latest, str) or not latest.strip():
        raise CrawlError("npm registry 缺少 dist-tags.latest")
    published_at = (payload.get("time") or {}).get(latest, "")
    versions = payload.get("versions")
    return {
        "latest": latest.strip(),
        "published_at": str(published_at or ""),
        "versions_count": len(versions) if isinstance(versions, dict) else 0,
    }


def parse_npm_downloads(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    return {
        "downloads": _as_int(payload.get("downloads")),
        "start": str(payload.get("start") or ""),
        "end": str(payload.get("end") or ""),
    }


async def _get_json(client: httpx.AsyncClient, url: str) -> Any:
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            resp = await client.get(url)
            if resp.status_code != 200:
                raise CrawlError(f"HTTP {resp.status_code}")
            return resp.json()
        except httpx.TimeoutException:
            # 慢源不重试：重试只会把单轮拖得更长，记为 unreachable 即可
            raise
        except (httpx.HTTPError, ValueError, CrawlError) as exc:
            last_error = exc
            if attempt == 0:
                await asyncio.sleep(0.5)
    raise last_error or CrawlError("未知抓取错误")


async def fetch_round() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """并发拉取 npm 真源与全部索引源，返回 ``(npm_info, source_results)``。"""
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    async with httpx.AsyncClient(
        timeout=HTTP_TIMEOUT_SECONDS,
        follow_redirects=True,
        headers=headers,
        limits=httpx.Limits(max_connections=8, max_keepalive_connections=8),
    ) as client:
        npm_raw, month_raw, week_raw = await asyncio.gather(
            _get_json(client, NPM_REGISTRY),
            _optional_json(client, NPM_DOWNLOADS_MONTH),
            _optional_json(client, NPM_DOWNLOADS_WEEK),
        )
        npm = parse_npm_registry(npm_raw)
        month = parse_npm_downloads(month_raw)
        week = parse_npm_downloads(week_raw)
        npm.update({
            "downloads_month": month.get("downloads"),
            "downloads_month_start": month.get("start", ""),
            "downloads_month_end": month.get("end", ""),
            "downloads_week": week.get("downloads"),
            "downloads_week_start": week.get("start", ""),
            "downloads_week_end": week.get("end", ""),
        })

        async def one(source: tuple[int, str, str, str, bool, str]) -> dict[str, Any]:
            sid, name, url, kind, optional, note = source
            base = {
                "source_id": sid,
                "name": name,
                "url": url,
                "kind": kind,
                "optional": int(optional),
                "note": note,
                "status": "unreachable",
                "version": None,
                "downloads": None,
                "downloads_label": "",
                "stars": None,
                "error": "",
            }
            try:
                data = await asyncio.wait_for(
                    _get_json(client, url), timeout=SOURCE_DEADLINE_SECONDS,
                )
                status, version, downloads, label, stars = classify(find_entry(data), npm["latest"])
                base.update({
                    "status": status,
                    "version": version,
                    "downloads": downloads,
                    "downloads_label": label,
                    "stars": stars,
                })
            except Exception as exc:  # noqa: BLE001 —— 单源失败必须如实记为 unreachable
                base["error"] = f"{type(exc).__name__}: {exc}"[:200]
            return base

        results = await asyncio.gather(*(one(s) for s in SOURCES))
    return npm, list(results)


async def _optional_json(client: httpx.AsyncClient, url: str) -> Any:
    """下载量接口失败不拖垮整轮巡检。"""
    try:
        return await _get_json(client, url)
    except Exception:  # noqa: BLE001
        return None
