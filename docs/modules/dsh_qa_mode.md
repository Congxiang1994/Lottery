# dsh-qa-mode 索引源监控 · 实现细节

> 功能门牌见 [README_dsh_qa_mode.md](../../README_dsh_qa_mode.md)。

## 数据源与判定口径

| 目标 | URL | 作用 |
|---|---|---|
| npm 版本真源 | `https://registry.npmjs.org/dsh-qa-mode` | `dist-tags.latest`、`time[latest]`、版本总数 |
| npm 下载真源 | `https://api.npmjs.org/downloads/point/last-{month,week}/dsh-qa-mode` | 近 30 天 / 近 7 天下载量与统计区间 |
| 12 个索引源 | 见 `backend/app/dsh_qa_mode/config.py` 的 `SOURCES` | 基于 `dsh-qa-mode/docs/index-sources.md` 与 `scripts/check-indexes.mjs` 精选，保留上游编号 |

- 索引源清单基于 `2026-12-28` 上游全量核查（`docs/index-sources.md` 与 `scripts/check-indexes.mjs`）精选：**仅监控 12 个会收录外部插件的源**（保留上游 id 1–11、13，不重编号），移除 KUN-NNN mirror（0.2.x 版本过滤）、Sher-ryKarl（前 120 截断）、gougou1993 / tacyzo / 18620015382（个人精选、不对外收录）。仅 pyre-z 为 `optional`。
- `SOURCES` 的 `kind` / `optional` 沿用上游口径（`manual-review` / `topic-auto` / `manual-pr` 等），并附 `note` 字段记录根因，由 `store.latest_sources()` 注入快照，无需改库表；`store.cleanup()` 会定期清理已移除源的旧快照与条件请求缓存。
- `crawler.find_entry()` 按 `name / alias / id / title / slug` 匹配 `dsh-qa-mode`、`*/dsh-qa-mode` 或 `dsh-qa-mode-congxiang1994`。
- `crawler.pick_version()` 用 `version_key()` 取最高 SemVer（正式版高于同版本预发布），再回退 `install` 命令中的 `dsh-qa-mode@x.y.z` 与 `version` 字段，不受上游数组排序影响。
- 单源状态：`listed`（与 npm latest 一致）/ `outdated`（版本落后或版本字段缺失）/ `absent`（未收录）/ `unreachable`（HTTP、超时或 JSON 解析失败）。
- 索引自带下载量按 `metadata.sortKeys.downloads_30d` / `downloads` / `npmDownloads.month` / `downloads` 依次提取，另记 `metadata.labels` 中的 `downloads-*`（如 `downloads-5k`）与 stars。各源口径不同，页面明确标注仅作参考。
- npm registry 是硬依赖，失败则整轮记为 `failed` 并保留上一轮缓存；下载量接口与各索引源失败只影响对应字段，不拖垮整轮。

## 稳定性与重试兜底

- **限并发**：`MAX_CONCURRENT_FETCHES = 4`（单源总时限 40s，连接 8s / 读取 12s），避免小机器同时下载 8~49MB 的多个大 JSON 把带宽打满。
- **重试**：`_get_json()` 对超时、5xx、网络抖动与 JSON 解析失败最多尝试 3 次，退避 0.6s / 1.5s；4xx 视为不可恢复，直接记为单源失败。大 JSON 解析走 `asyncio.to_thread`，不阻塞事件循环和看门狗心跳。
- **304 条件请求**：`qa_http_cache` 表按 URL 保存 `etag` / `last_modified` 与本插件条目的精简 JSON（源索引未变时返回 304，无需重新下载与解析全文，且仍按最新 npm latest 重新判定版本状态）；实测冷轮 ~16s、热轮 ~1.4s。
- **上次成功快照兜底**：单轮某源仍不可达时，`store.latest_sources()` 从最近一次成功快照回填版本与下载量，并设 `stale=True` / `last_ok_at`，页面明确标注「本轮不可达，沿用 HH:MM 数据」，避免偶发抖动造成整行空白。

## 表结构（`/data/lottery/dsh_qa_mode.db`）

- `qa_round`：每轮一条，含 `checked_at / status / npm_latest / npm_published_at / npm_versions_count / npm_downloads_week / npm_downloads_month / npm_downloads_start / npm_downloads_end / listed_count / outdated_count / absent_count / unreachable_count / elapsed_ms / error / source`，保留最近 100 轮。
- `qa_snapshot`：`(round_id, source_id)` 主键，保存每个源的 `status / version / downloads / downloads_label / stars / error`。
- 建表统一走 `app.common.db.init_schema`，在 `main.py` 的 `lifespan` 中调用 `dsh_qa_mode_store.init()`，路径取自 `app.common.paths.db_path("dsh_qa_mode")`。

## 调度与并发

- `dsh_qa_mode_scheduler.start()` 在 lifespan 拉起 `_loop` 与 `_watchdog`，`stop()` 优雅取消。
- 首轮立即执行，之后每隔 `CHECK_INTERVAL_SECONDS`（默认 3600s，可由 `LOTTERY_DSH_QA_INTERVAL_SECONDS` 覆盖）跑一轮。
- 自动轮用非阻塞文件 flock（`DB_PATH.parent / "dsh_qa_mode_fetch.lock"`）抢执行权，避免两个 gunicorn worker 重复抓取；手动轮跳过 flock，由 `POST /api/dsh-qa-mode/check` 按 `source="manual"` 的最近记录做 60 秒冷却。
- 心跳每 ≤60s 更新一次，看门狗每 60s 巡检，任务结束或心跳停滞超 180s 即重启并计数，`/api/dsh-qa-mode/overview` 的 `scheduler` 字段暴露 `alive / watchdog_alive / last_round / restarts`。

## 前后端落点

- 后端：`backend/app/dsh_qa_mode/{config,store,crawler,scheduler,router}.py`；`main.py` 注册路由与 lifespan；`access/config.py` 补 `/dsh-qa-mode` 与 `/api/dsh-qa-mode` 的审计映射。
- 前端：`frontend/src/dsh_qa_mode/{api.ts,QaModeIndexes.tsx}`；`App.tsx` 懒加载路由，`common/apps.ts` 追加公开产品项（导航由 `Nav.tsx` 从该注册表自动推导）。
- 页面不直连外网，只读 `/api/dsh-qa-mode/overview` 缓存；「立即刷新」调用 `POST /api/dsh-qa-mode/check` 后刷新。颜色全部复用已做夜间映射的 `paper-*` / `emerald-*` / `amber-*` / `rose-*` 等类。

## 自检

`backend/scripts/selftest.py` 的 `case_dsh_qa_mode_roundtrip` 用离线 fixture 真跑两轮调度，覆盖无序版本解析、install 命令提取、下载量/stars 解析、状态统计、SQLite 落库与公开接口；不依赖外网。另跑 `audit_style.py`、`audit-ui.mjs`、`npm test`、`tsc --noEmit`、`npm run build`。
