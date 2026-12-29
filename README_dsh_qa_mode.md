# 📦 dsh-qa-mode 索引源监控 · 插件在多市场中的版本与下载量巡检

> 每小时巡检 npm 真源与 12 个 DSH 插件索引源，展示 `dsh-qa-mode` 的收录版本、下载量与同步滞后情况。
> 全站总览见 [README.md](./README.md)。

## 速览

| 项 | 值 |
|---|---|
| 入口 | `/dsh-qa-mode` · [在线访问](https://doudoutech.cloud/dsh-qa-mode) |
| 前端 | `frontend/src/dsh_qa_mode/`（`api.ts` + `QaModeIndexes.tsx`） |
| 后端 | `backend/app/dsh_qa_mode/`（`config` / `store` / `crawler` / `scheduler` / `router`） |
| 数据 | `/data/lottery/dsh_qa_mode.db`（巡检轮次 + 各源快照） |
| 鉴权 | 公开（手动刷新有 60 秒冷却防刷） |
| 外部依赖 | `registry.npmjs.org`、`api.npmjs.org` 与 [索引源清单](https://github.com/Congxiang1994/dsh-qa-mode/blob/main/docs/index-sources.md) 中精选的 12 个 JSON 地址 |

## 要点

- **npm latest 是唯一真源**：版本是否发布成功只看 `dist-tags.latest`；索引源滞后属同步周期差异，不算发布失败。
- **12 个有效源精选**：基于 `2026-12-28` 版 `dsh-qa-mode/scripts/check-indexes.mjs`，已移除 KUN-NNN、Sher-ryKarl、gougou1993、tacyzo、18620015382 这 5 个按设计过滤或个人精选、不收录外部插件的源；仅 pyre-z 保留 `optional`，页面「说明」列逐源标注未收录与滞后的根因。
- **版本判定不依赖数组顺序**：取 `versions[]` 中最高 SemVer，其次解析 `install` 命令，与上游脚本口径一致。
- **下载量两套口径**：页头展示 npm 官方近 30 天 / 近 7 天下载量；表格「索引下载量」取自各源自带的下载/热度字段，仅供分布参考。
- **每小时一轮 + 看门狗**：进程内 `asyncio` 调度，启动即跑首轮，文件 flock 防 gunicorn 多 worker 重复抓，心跳停滞自动重启循环。
- **抗抖动**：4 路限并发、超时/5xx 退避重试（最多 3 次）、`ETag`/`Last-Modified` 304 条件请求（未变更零下载），单轮偶发不可达时沿用上次成功快照兜底并标明时间。

## 接口速查

| Method | Path | 说明 |
|---|---|---|
| GET | `/api/dsh-qa-mode/overview` | npm 真源、12 个索引源快照、巡检记录与调度状态 |
| POST | `/api/dsh-qa-mode/check` | 手动触发一次刷新（60 秒冷却，超限 429） |

## 深入阅读

- `实现细节（完整版）` → [docs/modules/dsh_qa_mode.md](./docs/modules/dsh_qa_mode.md)：数据源、表结构、调度与自检
- `架构规范` → [docs/architecture.md](./docs/architecture.md) · `前端规范` → [docs/frontend-standards.md](./docs/frontend-standards.md)
