"""DeepSeek Harness 版本发布监控域配置。

数据源说明
----------
官网 ``https://www.deepseek.com/harness/`` 只展示产品入口，不列版本号；
它直达的官方仓库 ``deepseek-ai/DeepSeek-Harness`` 的 Releases 才是版本发布真源。
巡检时先抓官网确认入口与仓库链接，再抓官方 Releases 接口取版本清单。
"""
from __future__ import annotations

import os

from app.common.paths import db_path

DB_PATH = db_path("dsh")

OFFICIAL_SITE = "https://www.deepseek.com/harness/"
RELEASES_API = "https://api.github.com/repos/deepseek-ai/DeepSeek-Harness/releases"
RELEASES_PAGE = "https://github.com/deepseek-ai/DeepSeek-Harness/releases"
USER_AGENT = "Mozilla/5.0 (compatible; LotterySite/1.0; +https://doudoutech.cloud/)"

HTTP_TIMEOUT_SECONDS = 12
# 每小时巡检一次；可通过环境变量覆盖（自检/调试用）
CHECK_INTERVAL_SECONDS = max(60, int(os.environ.get("LOTTERY_DSH_INTERVAL_SECONDS", "3600")))
# 公开手动检查的冷却时间，防止被刷接口
MANUAL_COOLDOWN_SECONDS = 60
KEEP_CHECKS = 200
KEEP_RELEASES = 100

# ------------------------------------------------------------ 私有邮件通知

COOKIE_NAME = "dsh_admin_session"
SESSION_TTL_SECONDS = 12 * 3600
MAX_RECIPIENTS = 20
DEFAULT_SMTP_HOST = "smtp.qq.com"
DEFAULT_SMTP_PORT = 465
DEFAULT_SMTP_USE_SSL = True
SMTP_TIMEOUT_SECONDS = 15
