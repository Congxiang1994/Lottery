"""dsh-qa-mode 插件索引源巡检域配置。

索引源清单来自 ``dsh-qa-mode/docs/index-sources.md`` 与
``dsh-qa-mode/scripts/check-indexes.mjs``（17 个活跃源，其中部分为 optional）。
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

HTTP_TIMEOUT_SECONDS = 10
# 单源总时限（含重试与 JSON 解析），防止慢源把整轮拖过看门狗心跳阈值
SOURCE_DEADLINE_SECONDS = 22
# 每小时巡检一次；可通过环境变量覆盖（自检/调试用）
CHECK_INTERVAL_SECONDS = max(60, int(os.environ.get("LOTTERY_DSH_QA_INTERVAL_SECONDS", "3600")))
# 公开手动刷新的冷却时间，防止被刷接口
MANUAL_COOLDOWN_SECONDS = 60
KEEP_ROUNDS = 100

# (id, name, url, kind, optional) —— 顺序与 check-indexes.mjs 完全一致
SOURCES: tuple[tuple[int, str, str, str, bool], ...] = (
    (1, "cdn.dsh.so/market", "https://cdn.dsh.so/market/index.json", "auto", False),
    (2, "cdn.dsh.so/market/top-rank", "https://cdn.dsh.so/market/top-rank.json", "auto", False),
    (3, "cdn.dsh.so/plugins-index", "https://cdn.dsh.so/plugins-index.json", "feed", False),
    (4, "dshopen.org", "https://dshopen.org/index.json", "registered", False),
    (5, "api.dshfind.com", "https://api.dshfind.com/market/dsh-index.json", "pr#96", False),
    (6, "xivie-a.github.io", "https://xivie-a.github.io/dsh-market/index.json", "issue#1", False),
    (7, "awesome-dsh-plugin", "https://awesome-dsh-plugin.com/index.json", "upstream", False),
    (8, "dshmarket.com", "https://dshmarket.com/index.json", "mirror", False),
    (9, "dsh.works", "https://dsh.works/awesome-dsh-plugins/market/index.json", "mirror", False),
    (10, "pyre-z/dsh-plugin-catalog", "https://cdn.jsdelivr.net/gh/pyre-z/dsh-plugin-catalog@main/index.json", "mirror", True),
    (11, "dsh-plugin-catalog (npm)", "https://cdn.jsdelivr.net/npm/dsh-plugin-catalog/index.json", "mirror", False),
    (12, "KUN-NNN mirror", "https://kun-nnn.github.io/dsh-plugin-market-index/index.json", "mirror", False),
    (13, "dpharness.com", "https://dpharness.com/market/index.json", "auto", False),
    (14, "Sher-ryKarl/dsh-market-index", "https://gcore.jsdelivr.net/gh/Sher-ryKarl/dsh-market-index@main/market-index.json", "auto", True),
    (15, "gougou1993", "https://gougou1993.github.io/gougou1993-dsh-plugin-index-repo/index.json", "manual", True),
    (16, "tacyzo/dsh-plugins", "https://raw.githubusercontent.com/tacyzo/dsh-plugins/main/index.json", "manual", True),
    (17, "18620015382/dsh-plugin-index", "https://cdn.jsdelivr.net/gh/18620015382/dsh-plugin-index@main/index.json", "manual", True),
)
