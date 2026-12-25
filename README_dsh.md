# 🚀 DeepSeek Harness 版本发布 · 官网与官方 Releases 自动巡检

> 每小时巡检 DeepSeek 官网 Harness 页与官方发布清单，展示最新版本、更新摘要与巡检记录。
> 全站总览见 [README.md](./README.md)。

## 速览

| 项 | 值 |
|---|---|
| 入口 | `/dsh`（公开）· `/dsh-admin`（私有，邮件通知设置） |
| 前端 | `frontend/src/dsh/`（看板 + `api.ts`） |
| 后端 | `backend/app/dsh/`（`config` / `store` / `crawler` / `mailer` / `scheduler` / `router`） |
| 数据 | `/data/lottery/dsh.db`（版本清单 + 巡检历史 + 发件人/收件人/投递日志） |
| 鉴权 | 看板公开（手动检查 60 秒冷却）；`/dsh-admin` 与 `/api/dsh/admin/*` 用全站操作密码 + 独立 cookie |
| 外部依赖 | `deepseek.com/harness/` + `api.github.com`（官方仓库 Releases）+ SMTP（默认 QQ 邮箱 465/SSL） |

## 要点

- **官网不列版本号**：`deepseek.com/harness/` 只给产品入口并链接官方开源仓库，版本发布真源是 `deepseek-ai/DeepSeek-Harness` 的 GitHub Releases；巡检同时确认官网入口可达。
- **每小时一轮**：进程内 `asyncio` 调度，启动即跑首轮，文件 flock（`/data/lottery/dsh_fetch.lock`）保证 gunicorn 多 worker 不重复抓；看门狗巡检存活与心跳，异常自动重启。
- **新版本可感知**：每轮把最新版本号与上一轮比对，写入 `is_new` 标记；页面 24 小时内显示「发现新版本」及旧→新版本。
- **失败不留白**：单轮网络失败记 `failed` 巡检并保留上次版本数据，页面显示错误原因，不抛 500。
- **私密邮件通知**：`/dsh-admin` 配置发件人（QQ 邮箱地址 + SMTP 授权码）、收件邮箱与启停；发现新版本时自动给启用收件人发信，按版本去重不重复发，SMTP 授权码永不回显；可发测试邮件并查看投递日志。
- **手动发送最新版本**：`/dsh-admin` 支持一键把最新版本发给全部启用收件人、按行单独发送，或指定单个邮箱发送；手动发送不受自动去重限制，日志标记为「手动发送」。
- **无需新增 systemd 单元**：调度随 `lottery.service` 启停，重部署自动生效。

## 接口速查

| Method | Path | 说明 |
|---|---|---|
| GET | `/api/dsh/releases` | 最新版本、发布清单、巡检记录、调度健康状态 |
| POST | `/api/dsh/check` | 手动触发一次巡检（60 秒冷却，超限 429） |
| POST / GET / POST | `/api/dsh/admin/auth` · `/session` · `/logout` | 私有管理会话（全站操作密码） |
| GET / PUT | `/api/dsh/admin/config` · `/recipients` · `/sender` | 读取脱敏配置 / 保存收件人 / 保存发件人 |
| POST | `/api/dsh/admin/test` | 给指定或全部启用收件人发测试邮件 |
| POST | `/api/dsh/admin/notify` | 发送最新版本：`{}` 给全部启用收件人，`{"to":"..."}` 给单个邮箱 |

## 深入阅读

- [实现细节（完整版）](./docs/modules/dsh.md) —— 数据源、表结构、调度与自检
- [架构规范](./docs/architecture.md) · [前端规范](./docs/frontend-standards.md) · [部署运维](./docs/deployment.md)
