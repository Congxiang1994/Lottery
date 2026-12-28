"""dsh-qa-mode 的 npm 真源与各索引源抓取解析。

纯网络 + 解析，不碰数据库；便于离线用固定 payload 写回归用例。
判定逻辑对齐 ``dsh-qa-mode/scripts/check-indexes.mjs``：
版本取 ``versions[]`` 中的最高 SemVer（不依赖数组顺序），
其次从 ``install`` 命令提取，最后回退 ``version`` 字段。
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime
from typing import Any

import httpx

from app.dsh_qa_mode.config import (
    HTTP_TIMEOUT_SECONDS,
    MAX_CONCURRENT_FETCHES,
    NPM_DOWNLOADS_MONTH,
    NPM_DOWNLOADS_WEEK,
    NPM_REGISTRY,
    PACKAGE,
    RETRY_BACKOFF_SECONDS,
    SOURCES,
    SOURCE_DEADLINE_SECONDS,
    SOURCE_MAX_ATTEMPTS,
    USER_AGENT,
)

SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?", re.I)
INSTALL_VERSION_RE = re.compile(
    rf"{re.escape(PACKAGE)}@(\d+\.\d+\.\d+[^\s\"']*)", re.I
)
DOWNLOADS_LABEL_RE = re.compile(r"^downloads-(.+)$", re.I)


class CrawlError(Exception):
    """抓取或解析失败（由 scheduler 记为一次 failed 巡检）。"""


class _FatalHttpError(CrawlError):
    """4xx 等客户端错误，重试不会变好，直接记为单源失败。"""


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


async def _request(
    client: httpx.AsyncClient, url: str, extra_headers: dict[str, str] | None = None,
) -> tuple[int, Any, httpx.Headers]:
    """发一次请求；304 直接返回，200 的 JSON 解析放到线程里避免阻塞事件循环。"""
    resp = await client.get(url, headers=extra_headers)
    if resp.status_code == 304:
        return 304, None, resp.headers
    if resp.status_code >= 500:
        raise CrawlError(f"HTTP {resp.status_code}")
    if resp.status_code != 200:
        raise _FatalHttpError(f"HTTP {resp.status_code}")
    payload = await asyncio.to_thread(resp.json)
    return 200, payload, resp.headers


async def _get_json(
    client: httpx.AsyncClient, url: str, extra_headers: dict[str, str] | None = None,
) -> tuple[int, Any, httpx.Headers]:
    """带退避重试的请求：超时 / 5xx / 网络抖动 / JSON 解析失败都会重试。"""
    last_error: Exception | None = None
    for attempt in range(SOURCE_MAX_ATTEMPTS):
        try:
            return await _request(client, url, extra_headers)
        except _FatalHttpError:
            raise
        except (httpx.HTTPError, ValueError, CrawlError) as exc:
            last_error = exc
            if attempt + 1 < SOURCE_MAX_ATTEMPTS:
                await asyncio.sleep(RETRY_BACKOFF_SECONDS[min(attempt, len(RETRY_BACKOFF_SECONDS) - 1)])
    raise last_error or CrawlError("未知抓取错误")


async def fetch_round(
    cache: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """并发拉取 npm 真源与全部索引源，返回 ``(npm_info, source_results, cache_updates)``。

    - ``cache``：按 URL 索引的 ETag / Last-Modified / 上次提取的插件条目；
      命中 304 时零下载、零大 JSON 解析，直接复用条目按最新 npm 版本重新判定。
    - 限制并发数，避免小机器带宽被打满造成随机超时。
    """
    cache = cache or {}
    cache_updates: list[dict[str, Any]] = []
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_FETCHES)
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(connect=8, read=HTTP_TIMEOUT_SECONDS, write=8, pool=HTTP_TIMEOUT_SECONDS),
        follow_redirects=True,
        headers=headers,
        limits=httpx.Limits(max_connections=10, max_keepalive_connections=10),
    ) as client:
        npm_raw, month_raw, week_raw = await asyncio.gather(
            _get_json(client, NPM_REGISTRY),
            _optional_json(client, NPM_DOWNLOADS_MONTH),
            _optional_json(client, NPM_DOWNLOADS_WEEK),
        )
        npm = parse_npm_registry(npm_raw[1])
        month = parse_npm_downloads(month_raw[1] if month_raw else None)
        week = parse_npm_downloads(week_raw[1] if week_raw else None)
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
            cached = cache.get(url) or {}
            conditional: dict[str, str] = {}
            if cached.get("etag"):
                conditional["If-None-Match"] = cached["etag"]
            if cached.get("last_modified"):
                conditional["If-Modified-Since"] = cached["last_modified"]
            async with semaphore:
                try:
                    code, payload, resp_headers = await asyncio.wait_for(
                        _get_json(client, url, conditional or None),
                        timeout=SOURCE_DEADLINE_SECONDS,
                    )
                    if code == 304:
                        entry = json.loads(cached.get("entry_json") or "null")
                    else:
                        entry = find_entry(payload)
                        cache_updates.append({
                            "url": url,
                            "etag": resp_headers.get("etag") or "",
                            "last_modified": resp_headers.get("last-modified") or "",
                            "entry_json": json.dumps(entry, ensure_ascii=False),
                            "checked_at": now_str(),
                        })
                    status, version, downloads, label, stars = classify(entry, npm["latest"])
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
    return npm, list(results), cache_updates


async def _optional_json(
    client: httpx.AsyncClient, url: str,
) -> tuple[int, Any, httpx.Headers] | None:
    """下载量接口失败不拖垮整轮巡检。"""
    try:
        return await _get_json(client, url)
    except Exception:  # noqa: BLE001
        return None
