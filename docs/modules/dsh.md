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
- 建表统一走 `app.common.db.init_schema`，在 `main.py` 的 `lifespan` 中调用 `dsh_store.init()`，路径取自 `app.common.paths.db_path("dsh")`。

## 调度与并发

- `dsh_scheduler.start()` 在 lifespan 拉起 `_loop` 与 `_watchdog`，`stop()` 优雅取消。
- 首轮立即执行，之后每隔 `CHECK_INTERVAL_SECONDS`（默认 3600s，可由 `LOTTERY_DSH_INTERVAL_SECONDS` 覆盖）跑一轮。
- 自动轮用非阻塞文件 flock（`DB_PATH.parent / "dsh_fetch.lock"`）抢执行权，避免两个 gunicorn worker 重复抓取；手动轮跳过 flock，由 `POST /api/dsh/check` 按 `source="manual"` 的最近记录做 60 秒冷却。
- 心跳每 ≤60s 更新一次，看门狗每 60s 巡检，任务结束或心跳停滞超 180s 即重启并计数，`/api/dsh/releases` 的 `scheduler` 字段暴露 `alive / watchdog_alive / last_round / restarts`。

## 前后端落点

- 后端：`backend/app/dsh/{config,store,crawler,scheduler,router}.py`；`main.py` 注册路由与 lifespan；`access/config.py` 补 `/dsh` 与 `/api/dsh` 的审计映射。
- 前端：`frontend/src/dsh/{api.ts,Releases.tsx}`；`App.tsx` 懒加载路由，`common/apps.ts` 追加公开产品项（导航由 `Nav.tsx` 从该注册表自动推导）。
- 页面不直连外网，只读 `/api/dsh/releases` 缓存；「立即检查」调用 `POST /api/dsh/check` 后刷新。颜色全部复用已做夜间映射的 `paper-*` / `rose-400/10` / `emerald-500/10` / `amber-100` 等类。

## 自检

`backend/scripts/selftest.py` 的 `case_dsh_crawler_roundtrip` 用离线 fixture 真跑两轮调度，覆盖版本解析、新版本判定、SQLite 落库与公开接口；不依赖外网。另跑 `audit_style.py`、`audit-ui.mjs`、`npm test`、`tsc --noEmit`、`npm run build`。
