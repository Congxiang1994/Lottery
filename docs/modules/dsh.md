# DeepSeek Harness 版本发布 · 实现细节

> 功能门牌见 [README_dsh.md](../../README_dsh.md)。

## 数据源与抓取策略

| 目标 | URL | 作用 |
|---|---|---|
| 官网入口 | `https://www.deepseek.com/harness/` | 确认官网 Harness 页可达、且仍链接官方仓库 `deepseek-ai/deepseek-harness` |
| 官方发布清单 | `https://api.github.com/repos/deepseek-ai/DeepSeek-Harness/releases` | 取版本号（`tag_name`）、发布时间、预发布标记、发布说明与链接 |

- 官网只做可用性确认，不解析版本号；即使官网短暂异常，只要 Releases API 可达仍算成功，并在巡检记录里附 `site_error`。
- `crawler.parse_releases()` 按 `published_at` 倒序；`parse_version()` 去掉 `dsh-v` 前缀；`extract_notes()` 优先取中文段（`id="cn-*"` 到 `id="en-*"`），剥离 HTML 标签后留前 8 行 / 600 字。
- 生产机实测：`deepseek.com/harness/` 约 0.1s、`api.github.com` 约 0.9s；`github.com` 网页版会超时，因此不抓 HTML 页面作为主源。

## 表结构（`/data/lottery/dsh.db`）

- `dsh_release`：`tag` 主键，`version / title / published_at / html_url / prerelease / notes / fetched_at`，按发布时间倒序保留最近 100 条。
- `dsh_check`：每次巡检一条（成功/失败都记），含 `checked_at / status / latest_version / previous_version / is_new / releases_count / elapsed_ms / error / source`，保留最近 200 条。
- `dsh_mail_sender`（单行 `id=1`）：SMTP 主机 / 端口 / 发件人 / 授权码 / SSL 开关 / 启用开关；授权码只存 0600 库，接口只回 `password_set`。
- `dsh_recipient`：收件邮箱 + 启用开关，最多 20 个。
- `dsh_mail_log`：每次发信一条（含 `kind=release|manual|test`、`status`、`error`），自动通知去重只看 `kind=release`（`notified_recipients(version)`），手动发送 `kind=manual` 不受去重限制。
- 建表统一走 `app.common.db.init_schema`，在 `main.py` 的 `lifespan` 中调用 `dsh_store.init()`，路径取自 `app.common.paths.db_path("dsh")`。

## 私密邮件通知

- 鉴权复用 `app.common.admin` 三件套：cookie `dsh_admin_session`、全站操作密码与防爆破流控；管理接口全部 `_require_session`，401 文案全站一致。
- 发信在 `mailer.py`（纯 `smtplib`，默认 QQ 邮箱 `smtp.qq.com:465` SSL；取消 SSL 走 STARTTLS），由 `scheduler._dispatch_release_mails()` 仅在 `is_new=True` 时调用，且用 `asyncio.to_thread` 避免阻塞事件循环。
- 每个版本对每个启用收件人只成功发送一次（`dsh_mail_log` 去重）；SMTP 失败只记日志并返回 `mail_failed`，不影响巡检成功状态。
- `POST /api/dsh/admin/notify` 手动发送当前最新版本：`{"to": "..."}` 发给单个邮箱（允许名单外地址），`{}` 发给所有启用收件人；内容与自动通知一致（版本号、发布时间、中文更新摘要、发布说明链接），日志记为 `kind=manual`。
- 配置页 `/dsh-admin` 使用 `AdminGate` + `PageHeader` + `PrivateBadge`；公开看板 `/dsh` 只显示「邮件通知：已开启/未配置」，不泄露任何邮箱地址。

## 调度与并发

- `dsh_scheduler.start()` 在 lifespan 拉起 `_loop` 与 `_watchdog`，`stop()` 优雅取消。
- 首轮立即执行，之后每隔 `CHECK_INTERVAL_SECONDS`（默认 3600s，可由 `LOTTERY_DSH_INTERVAL_SECONDS` 覆盖）跑一轮。
- 自动轮用非阻塞文件 flock（`DB_PATH.parent / "dsh_fetch.lock"`）抢执行权，避免两个 gunicorn worker 重复抓取；手动轮跳过 flock，由 `POST /api/dsh/check` 按 `source="manual"` 的最近记录做 60 秒冷却。
- 心跳每 ≤60s 更新一次，看门狗每 60s 巡检，任务结束或心跳停滞超 180s 即重启并计数，`/api/dsh/releases` 的 `scheduler` 字段暴露 `alive / watchdog_alive / last_round / restarts`。

## 前后端落点

- 后端：`backend/app/dsh/{config,store,crawler,mailer,scheduler,router}.py`；`main.py` 注册路由与 lifespan；`access/config.py` 补 `/dsh`、`/dsh-admin`、`/api/dsh/admin` 的审计映射与 `dsh_admin_session` cookie 名。
- 前端：`frontend/src/dsh/{api.ts,Releases.tsx,DshAdmin.tsx}`；`App.tsx` 懒加载两个路由，`common/apps.ts` 追加公开 + 私有产品项（导航由 `Nav.tsx` 从该注册表自动推导）。
- 页面不直连外网，只读 `/api/dsh/releases` 缓存；「立即检查」调用 `POST /api/dsh/check` 后刷新。颜色全部复用已做夜间映射的 `paper-*` / `rose-400/10` / `emerald-500/10` / `amber-100` 等类。

## 自检

`backend/scripts/selftest.py` 的 `case_dsh_crawler_roundtrip` 用离线 fixture 真跑两轮调度，覆盖版本解析、新版本判定、SQLite 落库与公开接口；`case_dsh_mail_notifications` 覆盖密码门、脱敏配置、测试发信、新版自动发信与按版本去重。均不依赖外网。另跑 `audit_style.py`、`audit-ui.mjs`、`npm test`、`tsc --noEmit`、`npm run build`。
