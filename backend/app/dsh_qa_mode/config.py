"""dsh-qa-mode 插件索引源巡检域配置。

索引源清单与机制对齐 2026-12-28 版 ``dsh-qa-mode/docs/index-sources.md`` 与
``dsh-qa-mode/scripts/check-indexes.mjs``（17 个活跃源，其中 6 个 optional）。
``note`` 记录该源「未收录 / 版本滞后」的根因，随页面说明列展示。
版本真源是 npm registry 的 ``dist-tags.latest``；下载量真源是 npm downloads API，
各索引源自带的 ``downloads`` / ``downloads_30d`` / ``npmDownloads`` 也会一并展示。
"""
from __future__ import annotations

import os

from app.common.paths import db_path

DB_PATH = db_path("dsh_qa_mode")

PACKAGE = "dsh-qa-mode"
NPM_REGISTRY = f"https://registry.npmjs.org/{PACKAGE}"
NPM_DOWNLOADS_MONTH = f"https://api.npmjs.org/downloads/point/last-month/{PACKAGE}"
NPM_DOWNLOADS_WEEK = f"https://api.npmjs.org/downloads/point/last-week/{PACKAGE}"
NPM_PAGE = f"https://www.npmjs.com/package/{PACKAGE}"
GUIDE_URL = "https://github.com/Congxiang1994/dsh-qa-mode/blob/main/docs/index-sources.md"
USER_AGENT = "Mozilla/5.0 (compatible; LotterySite/1.0; +https://doudoutech.cloud/)"

HTTP_TIMEOUT_SECONDS = 12
# 单源总时限（含多次重试与 JSON 解析），留出慢源恢复空间；轮内心跳每 20s 保活
SOURCE_DEADLINE_SECONDS = 40
# 限制同时下载的大 JSON 条数，避免小机器带宽被打满导致随机超时
MAX_CONCURRENT_FETCHES = 4
# 单源最多 3 次尝试（首次 + 2 次重试），超时 / 5xx / 网络抖动都会重试
SOURCE_MAX_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = (0.6, 1.5)
# 每小时巡检一次；可通过环境变量覆盖（自检/调试用）
CHECK_INTERVAL_SECONDS = max(60, int(os.environ.get("LOTTERY_DSH_QA_INTERVAL_SECONDS", "3600")))
# 公开手动刷新的冷却时间，防止被刷接口
MANUAL_COOLDOWN_SECONDS = 60
KEEP_ROUNDS = 100

# (id, name, url, kind, optional, note) —— id/name/url/kind/optional 与 check-indexes.mjs 完全一致
SOURCES: tuple[tuple[int, str, str, str, bool, str], ...] = (
    (1, "cdn.dsh.so/market", "https://cdn.dsh.so/market/index.json", "auto", False,
     "2026-12-28 已改走官方 Submit 页重提 2.3.0（格式/安全 Pass），待复检重建；禁止直连 /api/submit"),
    (2, "cdn.dsh.so/market/top-rank", "https://cdn.dsh.so/market/top-rank.json", "auto", False,
     "六榜各前 200；当前 2 stars / 体量小，未进榜属正常，非提交失败"),
    (3, "cdn.dsh.so/plugins-index", "https://cdn.dsh.so/plugins-index.json", "feed", False,
     "已收录；install 里的版本是 dsh.so 最后安装验证版本（2.1.0），属验证流水线滞后"),
    (4, "dshopen.org", "https://dshopen.org/index.json", "manual-review", False,
     "人工逐版复核（#804）；2.3.0 已回复，等待维护者复核"),
    (5, "api.dshfind.com", "https://api.dshfind.com/market/dsh-index.json", "topic-auto", False,
     "每日自动同步 dsh-plugin topic；旧 PR #96 已关闭，无需逐版提交"),
    (6, "xivie-a.github.io", "https://xivie-a.github.io/dsh-market/index.json", "manual-pr", False,
     "人工审核停滞；已按仓库流程提 PR #3，合并后每 6 小时从 npm 重建"),
    (7, "awesome-dsh-plugin", "https://awesome-dsh-plugin.com/index.json", "upstream", False,
     "上游 YAML 自动重抓 npm 元数据重建；仅条目字段变化才提 PR"),
    (8, "dshmarket.com", "https://dshmarket.com/index.json", "mirror", False,
     "同步上游 YAML"),
    (9, "dsh.works", "https://dsh.works/awesome-dsh-plugins/market/index.json", "mirror", False,
     "同步上游；探测偶发超时，不代表未收录"),
    (10, "pyre-z/dsh-plugin-catalog", "https://cdn.jsdelivr.net/gh/pyre-z/dsh-plugin-catalog@main/index.json", "mirror", True,
     "同步上游；jsDelivr 偶发连接重置，optional"),
    (11, "dsh-plugin-catalog (npm)", "https://cdn.jsdelivr.net/npm/dsh-plugin-catalog/index.json", "mirror", False,
     "上游发 npm 包时重建"),
    (12, "KUN-NNN mirror", "https://kun-nnn.github.io/dsh-plugin-market-index/index.json", "mirror-0.2only", True,
     "镜像自带 0.2.x DSH 版本过滤，把 >=0.3.0-rc.4 的插件整条剔除；已提 Issue #1，修复前 optional"),
    (13, "dpharness.com", "https://dpharness.com/market/index.json", "mirror", False,
     "同步上游，重建/跟随滞后，复核即可"),
    (14, "Sher-ryKarl/dsh-market-index", "https://gcore.jsdelivr.net/gh/Sher-ryKarl/dsh-market-index@main/market-index.json", "top120-auto", True,
     "按 npm 流行度只取前 120 名，按设计截断、无提交入口；optional"),
    (15, "gougou1993", "https://gougou1993.github.io/gougou1993-dsh-plugin-index-repo/index.json", "manual", True,
     "个人精选（8 条），不对外征集；optional"),
    (16, "tacyzo/dsh-plugins", "https://raw.githubusercontent.com/tacyzo/dsh-plugins/main/index.json", "manual", True,
     "自建索引示例，仅收录作者定制版本，不对外收录；optional"),
    (17, "18620015382/dsh-plugin-index", "https://cdn.jsdelivr.net/gh/18620015382/dsh-plugin-index@main/index.json", "manual", True,
     "作者个人实测精选，无投稿入口；optional"),
)
