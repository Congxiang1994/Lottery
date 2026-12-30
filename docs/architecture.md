# 架构设计 · 整体技术框架

> 本文讲**全站架构**：请求链路、技术栈、目录结构、**新增功能的标准做法**。
> 产品功能见 [README.md](../README.md) 与各模块分册；部署上线见 [deployment.md](./deployment.md)；
> 前端样式/交互规范见 [frontend-standards.md](./frontend-standards.md)。

## 请求链路

```
┌──────────────┐   HTTPS (Cloudflare Tunnel, 免备案)   ┌──────────────────────────────┐
│  浏览器 / 用户 │ ───────────────────────────────────▶ │  Nginx :8081 (静态 SPA + 反代) │
└──────────────┘                                       └──────────────┬───────────────┘
                                                                     │ /api  →  127.0.0.1:8000
                                                        ┌─────────────┴───────────────────────────┐
                                                        │  FastAPI (gunicorn 2 worker, 13 个功能域) │
                                                        │  ├─ lottery 域     (/api/v1，89 算法/12 分类) │
                                                        │  ├─ hanzi / pinzi  (/api/hanzi, /api/pinzi) │
                                                        │  ├─ babysong       (/api/babysong)            │
                                                        │  ├─ story          (/api/story，含对外 v1)   │
                                                        │  ├─ smzdm          (/api/deals)              │
                                                        │  ├─ trigger        (/api/trigger)            │
                                                        │  ├─ stats          (/api/stats)              │
                                                        │  ├─ access 中间件+域 (/api/access)            │
                                                        │  ├─ ctshare        (/api/ct，照片鉴权中转)   │
                                                        │  ├─ workbuddy      (/api/workbuddy)          │
                                                        │  ├─ dsh            (/api/dsh)                │
                                                        │  ├─ dsh_qa_mode    (/api/dsh-qa-mode)        │
                                                        │  └─ SQLite + 密钥文件: /data/lottery/        │
                                                        └───────────────────────────────────────────┘
                                                        /hanzi/*       →  Nginx alias /data/hanzi/
                                                        /pinzi/*       →  Nginx alias /data/pinzi/
                                                        /song/*        →  Nginx alias /data/song/
                                                        /song-covers/* →  dist 静态资源（儿歌封面）
```

- **前端**：React 18 + Vite + TailwindCSS + Recharts。单 SPA，首屏是聚合门户，各功能一个路由模块（`src/<domain>/`）。
- **后端**：FastAPI（纯 CPU 推理，numpy + scikit-learn，不依赖 torch/GPU）。按功能域拆包：
  `app/common/`（跨域共享）+ `app/<domain>/`（自包含）。
- **数据**：开奖数据由爬虫落盘 JSON 缓存；各域持久化在 `/data/lottery/*.db`、
  `/data/lottery/ct_photos/` 与签名密钥文件（独立于部署目录，重部署不丢）。
- **大文件静态服务**：课程视频走 Nginx `alias` + Range，儿歌封面随 `frontend/dist` 静态服务；
  唯一例外是 CT 报告照片（`/api/ct/photo/*`），因需鉴权由 FastAPI `FileResponse` 中转。
- **域名访问**：国内云未备案域名 80/443 被拦截，用 **Cloudflare Tunnel** 穿透。

## 技术栈

| 层 | 技术 |
|---|---|
| 前端框架 | React 18.3.1 + React Router 6.26 + TypeScript 5.5 |
| 前端构建 | Vite 5.4 + TailwindCSS 3.4 + Recharts 2.12（本地 Node 构建，服务器不装 Node） |
| 后端 | Python 3.14.5 + FastAPI 0.141 + gunicorn 26（2 worker）+ uvicorn |
| 算法/数据 | numpy 2.5 / scikit-learn 1.9（业务直接用 `math.erfc`，不依赖 scipy）；SQLite（标准库 sqlite3，WAL） |
| 网关 | Nginx 1.24（:8081）+ cloudflared Tunnel |
| 进程管理 | systemd（`lottery.service` + `lottery-algos.timer` + `babysong-bili.timer`） |

> 表中为生产 / 本地实测版本；`backend/requirements.txt` 使用 `>=` 下限约束，不锁死补丁版本。
> Cloudflare Tunnel 为服务器预先手工配置的外部基础设施，不属于 `deploy/install.sh` 的安装范围。

---

## 后端分层（标准架构）

```
backend/app/
├── main.py                  # 唯一入口：lifespan（建表/起后台任务）+ include_router + SPA 回退
├── common/                  # ★ 跨域基础设施，任何新功能都从这里取能力
│   ├── paths.py             #   持久化路径唯一真源：DB_DIR / db_path("xxx") / geo_dir()
│   ├── db.py                #   get_conn（WAL 连接）+ init_lock / init_schema（flock 建表）
│   ├── admin.py             #   管理会话：login / require / session_state / logout（签名 cookie）
│   ├── security.py          #   操作密码校验 + 防爆破递增锁定（全站唯一实现）
│   └── password.py          #   密码哈希存储（scrypt，兼容历史 SHA-256）
├── <domain>/                # 功能域（自包含，域间不互相 import 业务代码）
│   ├── __init__.py          #   域说明（边界、挂载点）
│   ├── config.py            #   域内常量（按需建）：库路径、TTL、字段上限、阈值、词表
│   ├── router.py            #   只有 HTTP 边界：参数校验 + 调 service + 返回
│   ├── store.py             #   SQLite 读写（可选；无持久化的域不要建文件）
│   ├── scheduler.py         #   后台循环（可选；必须多 worker 安全）
│   └── services/            #   纯业务逻辑（可选；lottery 用）
├── lottery/  hanzi/  pinzi/  babysong/  story/  trigger/  smzdm/  stats/  access/
├── ctshare/  workbuddy/  dsh/  dsh_qa_mode/
```

`backend/scripts/` 存放爬取 / 定时跑批 / 自检脚本（不进 FastAPI 进程）。
`audit_style.py` 只强制每个域有 `router.py`，`config.py` / `store.py` / `scheduler.py` 按域实际需要创建。

### 三条硬性分层规则

1. **`app.common` 不许 import 任何 `app.<domain>`。**
   历史反转案例：会话签名曾住在 `trigger.config`、密码流控曾住在 `lottery.services.results_store`，
   导致另外 5 个域反向依赖这两个业务域。现在两者都在 `common/`。
2. **功能域之间不互相 import 业务代码。** 需要共享的，上移到 `common/`。
   （唯一的例外是 `access` 的中间件 —— 它本来就是横切关注点，注册在 `main.py` 最外层。）
3. **`router.py` 只做 HTTP 边界。** 参数校验、状态码、异常翻译在这一层；SQL 在 `store.py`；
   纯计算在 `services/`。不要出现「路由函数里写 20 行 SQL」。

### 建表与迁移（统一入口，别自己撸 flock）

```python
from app.common.db import init_schema
from app.common.paths import db_path

DB_PATH = db_path("mydomain")          # → /data/lottery/mydomain.db（LOTTERY_DB_DIR 可覆盖）

SCHEMA = """
CREATE TABLE IF NOT EXISTS my_items (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    title   TEXT NOT NULL,
    created TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

#: 兼容旧库的补列 DDL。单条失败 = 列已存在，自动跳过。
#: 🔴 依赖新列的 CREATE INDEX 一律放这里，**不能**写进 SCHEMA。
MIGRATIONS = (
    "ALTER TABLE my_items ADD COLUMN note TEXT NOT NULL DEFAULT ''",
)

def init() -> None:
    init_schema(DB_PATH, SCHEMA, migrations=MIGRATIONS)
```

三条被线上事故验证过的规则：

- **必须在 `lifespan` 里调用 `init()`。** gunicorn `-w 2` 下两个 worker 同时建库，
  没有 flock 时其中一个必抛 `database is locked`，启动钩子异常 → 整个 master 退出。
  `init_schema` 已内置锁，前提是**用它**而不是自己 `executescript`。
- **依赖新列的索引不能写进 `SCHEMA`。** 旧库上 `CREATE TABLE IF NOT EXISTS` 不会补列，
  紧接着建索引就抛 `no such column` → 启动失败（线上全站 502，2026-11-06 踩过）。
- **一次性数据迁移要抢标记行**（`INSERT OR IGNORE ... rowcount == 1`），否则两个 worker 各扫一遍全表。

### 私有功能的鉴权（统一三件套）

```python
# app/<domain>/config.py
COOKIE_NAME = "mydomain_session"
SESSION_TTL_SECONDS = 12 * 3600

# app/<domain>/router.py
from app.common import admin

_require_session = admin.require          # 401 文案全站一致

@router.post("/admin/auth")
def admin_auth(payload: dict, response: Response):
    return admin.login(payload, response, COOKIE_NAME, SESSION_TTL_SECONDS)

@router.get("/admin/session")
def admin_session(mydomain_session: str | None = Cookie(default=None)):
    return admin.session_state(mydomain_session)

@router.post("/admin/logout")
def admin_logout(response: Response):
    return admin.logout(response, COOKIE_NAME)
```

- 所有私有域**共用同一把操作密码、同一把签名密钥**（`<DB_DIR>/trigger_session_secret`），
  但 **cookie 名各自独立** —— 单独退出某个功能不影响其它功能。
  例外：`/ct` 分享页使用独立分享口令（哈希存 `ctshare.db`），`/ct-admin` 才用全站操作密码。
- 密码校验自带防爆破：连续失败 5 次后按 30s→60s→120s→300s→900s 递增锁定，期间返回 429。
- **操作密码**永不进源码：`app.common.password`（scrypt）存库，首次由 `LOTTERY_RUN_PASSWORD` 环境变量引导；
  签名密钥则是随机生成落盘的 `<DB_DIR>/trigger_session_secret`。

### 一致性自检（重构后必跑）

```bash
cd backend && .venv/bin/python scripts/audit_style.py     # 架构/风格审计（重构后手动执行，修复后再提交）
cd backend && .venv/bin/python scripts/selftest.py        # 17 项关键回归（不依赖网络/pytest，publish.sh 门禁）
```

`audit_style.py` 用 AST 检查五条硬性条款，失败非 0 退出。它**不在** `publish.sh` 的自动门禁内，
需开发时手动执行；当前 `workbuddy/router.py` 仍有 17 处位置参数 `HTTPException` 待清理：

| # | 规则 | 为什么 |
|---|---|---|
| 1 | import 时不许建目录/建表/连库 | 工具一 import 就写盘；测试无法隔离 |
| 1a | `common/admin.py` 的签名密钥加载是已登记例外 | 模块 import 时会创建 `DB_DIR` 并写随机密钥文件；审计规则未覆盖间接调用 |
| 2 | 域之间不许 import 对方 `router` | 会把 HTTP 层拖进存储层（`access` 曾直接依赖 `stats.router`） |
| 3 | `HTTPException` 必须带 `status_code=` | 缺省 500，把业务校验错变成服务端故障 |
| 4 | 运行时不许裸 `print` | 生产里只进 stdout，和 logging 的级别/结构化混在一起 |
| 5 | 每个域必须有 `router.py` | 目录结构可预测 |

`selftest.py` 共 17 项，覆盖：模块可导入 / 路由已注册 / 私有接口 401 / 密码门往返 /
smzdm 单轮抓取 / 访问统计口径 / 密码失败锁定 / 库路径单一真源 /
CT 分享与照片隔离（4 项）/ DSH 巡检与邮件（2 项）/ dsh-qa-mode 巡检与重试（2 项）/ 看门狗。
其中「smzdm 单轮抓取」是 2026-11-06 那次 NameError 事故的回归守卫 ——
**每个新增的后台任务都应该有一条「真的跑一轮」的用例**。

### 后台任务（进程内循环）规范

- 启动入口统一 `def start()`，由 `main.py` 的 `lifespan` 调用；`async def stop()` 负责优雅退出。
- **多 worker 必须互斥**：用 SQLite 租约（推荐，崩溃自愈）或文件 flock（非阻塞），
  绝不允许两个 worker 各跑一份导致重复执行。
- 必须有**看门狗**（巡检循环任务存活 + 心跳时间戳）和**补发窗口**（错过的时间点可补），
  并把 `alive / last_tick / restarts` 暴露到状态接口 —— 静默停摆是最难查的故障。
  现有 `dsh` 与 `dsh_qa_mode` 已实现看门狗；`trigger` 与 `smzdm` 为历史实现，待逐步补齐。

### API 约定

| 约定 | 说明 |
|---|---|
| 前缀 | `/api/<domain>`（lottery 历史原因是 `/api/v1`） |
| 错误体 | FastAPI 默认 `{"detail": "中文说明"}`，**前端直接展示 detail**，不要塞英文堆栈 |
| 状态码 | 400 参数错 / 401 未认证 / 404 不存在 / 409 冲突或已在运行 / 422 校验失败 / 429 锁定中 / 503 数据未就绪 |
| 密码保护 | 写操作走 `admin.login` 的会话 cookie；一次性运维接口可收 `{password}` 现验 |
| 公开/私有 | 公开读接口在 SQL 层硬过滤（如 `published=1`、`picked=1`），不靠前端藏 |

---

## 前端分层（标准架构）

```
frontend/src/
├── App.tsx                  # 路由表（lazy）+ 主题/彩票上下文 + 页面入场
├── index.css               # 设计 token、交互基线、夜间映射、动画
├── common/                 # ★ 全站基础设施，新页面一律复用
│   ├── apps.ts             #   APPS 产品注册表（全站唯一产品清单，导航从中推导）
│   ├── http.ts             #   ApiError + request/createApi/query（唯一请求出口）
│   ├── State.tsx           #   Loading / Empty / ErrorBlock / RouteFallback / errText
│   ├── PageHeader.tsx      #   三档页面头部 + PrivateBadge
│   ├── AdminGate.tsx       #   密码门 + 会话探测 + 401 回门（所有私有页）
│   ├── AppModal.tsx        #   弹窗壳 + ConfirmDialog（遮罩/层级/滚动/Esc）
│   ├── Modal.tsx           #   Portal + ExitPresence（出场动画）
│   ├── useModalHistory.ts  #   浏览器返回键只关弹窗
│   ├── useTheme.ts         #   亮/暗两档
│   ├── ui.ts / Reveal.tsx / Footer.tsx / useEscapeClose.ts / qrUrl.ts / qrImage.ts
│   └── visitor.ts / usePageTrack.ts / useVisitCount.ts   # 访问统计
├── portal/                 # 聚合门户（消费 common/apps.ts 的 APPS 注册表）
└── <domain>/               # 功能域：页面 + api.ts + 组件内聚
```

### 新增功能 URL 一致性（别自己发明写法）

| 用途 | 写法 |
|---|---|
| 请求 | `createApi("/api/<domain>")` → `.get(name, query)` / `.post` / `.put` / `.del` |
| 错误提示 | `errText(e)`，或直接 `<ErrorBlock message={...} onRetry={...} />` |
| 加载态 | `<Loading />`（不要手写 `Loader2 + 加载中…`） |
| 空态 | `<Empty text hint />`（必须能给就给出「为什么空」） |
| 私有页 | `<AdminGate title subtitle desc probe login logout accent>` |
| 页面标题 | `<PageHeader size="hero\|page\|compact" title icon actions>` |
| 弹窗 | `<AppModal>` / `<ConfirmDialog>`，不要手写 `anim-overlay` + `anim-panel` |
| 入场动画 | 路由容器已统一 `anim-page-in`，页面内不要自己再加整页 fade |

细节与反例见 [frontend-standards.md](./frontend-standards.md)。

---

## 仓库目录结构

```
.
├── backend/                 # FastAPI 后端（按功能域拆分模块）
│   ├── app/
│   │   ├── main.py
│   │   ├── common/          # 公共基础设施（见上）
│   │   ├── lottery/         # 彩票数据服务（/api/v1）
│   │   ├── hanzi/           # 汉字课视频列表（/api/hanzi）
│   │   ├── pinzi/           # 汉字拼读课视频列表（/api/pinzi）
│   │   ├── babysong/        # 儿歌列表 + 本地下载管理（/api/babysong）
│   │   ├── story/           # 睡前故事（/api/story，含对外 API）
│   │   ├── trigger/         # API 用量触发器（/api/trigger）
│   │   ├── smzdm/           # 捡漏（/api/deals）
│   │   ├── stats/           # 访问统计（/api/stats）
│   │   └── access/          # 访问审计（中间件 + /api/access）
│   ├── scripts/             # 爬取 / 定时跑批脚本
│   └── requirements.txt
├── frontend/                # React 前端（单 SPA，与后端功能域一一对应）
│   ├── src/common/          # 公共 UI 与 hooks
│   ├── src/portal/          # 聚合门户
│   └── src/<domain>/        # 各功能域页面 + api.ts
├── tools/                   # 无前端页面的工具脚本
├── deploy/                  # install.sh / nginx.conf / *.service / *.timer
└── docs/                    # 设计文档（本文 + 部署 + 前端规范 + 各功能设计稿）
```

> 视频文件不在仓库内：`/data/hanzi/`、`/data/pinzi/`、`/data/song/` 独立于部署目录，rsync 重部署不会触碰。

---

## 扩展新功能：三步 + 自检清单

### 1) 后端（纯前端功能可跳过）

- [ ] `backend/app/<feature>/__init__.py` 写清**域边界**（读写哪些表、碰不碰外部站点）
- [ ] `config.py` 放常量；路径用 `app.common.paths.db_path("xxx")`，**不要**再读 `LOTTERY_DB_DIR`
- [ ] `store.py` 有库就建：`init_schema(DB_PATH, SCHEMA, migrations=...)`，在 `lifespan` 里 `init()`
- [ ] 私有功能用 `app.common.admin` 三件套（不需要自己签 cookie）
- [ ] `main.py` 里 `app.include_router(<feature>_router.router)`
- [ ] 后台任务放 `scheduler.py`，`start()` 在 lifespan 调用，多 worker 有互斥 + 看门狗
- [ ] 需要新固定服务/端口时才在 `deploy/` 加 unit（重跑 `install.sh` 会自动注册）

### 2) 前端

- [ ] `frontend/src/<feature>/` 建页面 + `api.ts`（`createApi("/api/<feature>")`）
- [ ] `App.tsx` 加 `<Route>`，**一律 `React.lazy`**（Portal 与 Deals 例外，见文件内注释）
- [ ] `frontend/src/common/apps.ts` 的 `APPS` 追加一项（`status: "live"`；`isPrivate: true` 归入私有区，
      `tint` 选卡片配色）；`Nav.tsx` 从 `APPS` 自动推导导航，无需再改
- [ ] 私有页用 `<AdminGate>`；标题用 `<PageHeader>` 并在 `access/config.py` 的
      `PAGE_FEATURES` / `API_FEATURES` / `FEATURE_LABELS` / `PRIVATE_PREFIXES` / `SESSION_COOKIES` 补映射
- [ ] 新增语义色 / 半透明底色要回 `index.css` 的 `.site-night` 段补暗色映射（白名单式）

### 3) 部署

**强制规矩：新功能改完即自动发布**（见仓库根 [AGENTS.md](../AGENTS.md)）。
自检全过后执行 `./scripts/publish.sh "feat(<feature>): 一句话说明"`，
脚本会先清理开发缓存垃圾（`scripts/clean-cache.sh`），再自动完成提交推送 `origin/main` →
同步生产 → 重启 `lottery` → `/api/health` 验收。开发完必须及时提交，不留缓存垃圾。
详见 [deployment.md](./deployment.md)。

> 设计约定：**单 SPA + 单 FastAPI 应用**即可承载多数模块；只有某模块需要独立进程/端口时，
> 才单独起服务并在 `deploy/` 放 unit、在 `nginx.conf` 加 `location /api/<feature>/` 反代。
> 大文件静态资源一律交给 Nginx（`alias` + Range），不要让 FastAPI 经手。

---

## 历史记录：2026-11-06 架构统一重构（可按需回看）

> 目的：功能是逐个上线的，前后端都留下了大量「同一件事多种写法」。
> 这轮不是加功能，是把**结构**统一，并留下能防止再次漂移的检查。
> 下表与验收规模均为**当时快照**，当前目录和模块清单以上文为准。

### 后端

| 问题 | 改法 |
|---|---|
| 会话签名住在 `trigger.config`、密码流控住在 `lottery.services.results_store`，**5 个域反向依赖业务域** | 上移到 `app/common/admin.py` 与 `app/common/security.py`，域内各缩成一行 |
| 8 处重复 `Path(os.environ.get("LOTTERY_DB_DIR", ...))` | `app/common/paths.py` 唯一真源 |
| 5 处手写 flock 建表（story / access / smzdm / stats / trigger） | `app/common/db.init_schema()`，并把「依赖新列的索引不能进 SCHEMA」写成参数注释 |
| `stats` 的 SQL 全在 router、`babysong` 每次连接都执行 DDL、`results_store` **import 时**建表、`access` 跨域 import `stats.router` | 统一成 `config/store/router` 三层；建表集中在 `lifespan`；审计规则 1、2、5 固化 |
| `lottery/router.py` 内联 110 行 numpy 计票 | `services/history_matrix.py`；router 335 行、只有 HTTP |
| `smzdm/router.py` 内联 138 行 cURL 解析/配置校验 | `smzdm/credentials.py`；router 366 → 230 行 |
| `smzdm` **每轮抓取都抛 NameError**（清理判定链时漏删 `"notes": notes`），页面无任何症状 | 修复 + `selftest.py` 加「真的跑一轮」的回归守卫 |
| 域文档/目录结构不一致 | 8 个域统一为 `config / store / router`（有调度/爬虫的再加 `scheduler`/`crawler`） |

### 前端

| 问题 | 改法 |
|---|---|
| 5 份 `PasswordGate`（错误文案/loading 各写一套，babysong 连卡片都不一样） | `common/AdminGate.tsx`（含会话探测中的 Loading，避免空卡片） |
| 5 份 `fetch` 封装（401 判定与错误体解析已漂移） | `common/http.ts`（`ApiError` + `createApi` + `query`） |
| 12 处手写弹窗（遮罩 5 种透明度、圆角混用、Esc 监听散落 8 处） | `common/AppModal.tsx` + `ConfirmDialog` |
| 14 个页面各写 `<h1>`（字号 2xl/3xl/4xl 三档乱跳） | `common/PageHeader.tsx`（hero/page/compact 三档）+ `PrivateBadge` |
| 主按钮 2 套渐变、输入框 6 份类名 | `common/ui.ts`（`BTN_PRIMARY` / `INPUT` / `CARD` …），金色降级为强调色 |
| 加载/空态手写 8 处、文案与字号不一 | `common/State.tsx` 的 `Loading` / `Empty` / `ErrorBlock` |
| 入场动画只有彩票页有 `Reveal`，其它页各写各的 | `common/Reveal.tsx` 上移为通用件 |
| 页内直接 `fetch` / 缺 api 层（hanzi、babysong、babysong-admin） | 补齐 `hanzi/api.ts`、`babysong/api.ts` |

### 验证方式（可复跑）

```bash
# 后端
cd backend
.venv/bin/python scripts/audit_style.py      # 当时 0 问题（当前见上文审计说明）
.venv/bin/python scripts/selftest.py         # 当时 8/8（当前 17/17）
# 前端
cd frontend && env -u NODE_OPTIONS npx tsc --noEmit && env -u NODE_OPTIONS npm run build
```

生产端到端（2026-11-06 当时 15 个页面、5 个私有域）：逐页断言标题档位 / 私有页密码门 /
暗色切换 / JS 零报错；私有域断言「错密码停留 + 正确密码进入 + 刷新保持 + 退出回门 + 外观一致」；
弹窗断言两处遮罩色/模糊/层级/圆角逐项相同。
