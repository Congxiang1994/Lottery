# 🛠 小鹅通视频课程下载器 · 批量下载 xet 店铺课程

> 批量下载小鹅通店铺视频课程，保存为按序号命名的 mp4。《汉字是画出来的》108 节实测 108/108 成功。
> 全站总览见 [README.md](../../README.md)。

## 速览

| 项 | 值 |
|---|---|
| 入口 | 命令行工具（`tools/xiaoe-downloader/`），无前端页面 |
| 脚本 | `download.py`（108 节动画课）/ `download_pinzi.py`（18 节长课）/ `enumerate_courses.py`（枚举目录） |
| 数据 | `courses.py`（课程映射，由枚举工具生成）+ `config.json`（登录态，不进仓库；`download_pinzi.py` 改用 `--cookie-file`） |
| 鉴权 | 小鹅通店铺 Cookie（自己账号，本地填 `config.json`） |
| 外部依赖 | ffmpeg（HLS 下载与解密合并）、Python 3.8+（仅标准库） |
| 产物 | `001-日.mp4` ~ `108-立.mp4`，约 195 MB |

## 要点

- **链路**：`detail_info` → `play_sign` → `getPlayUrl` → m3u8 → ffmpeg，全量下载支持断点续传与失败自动重试。
- **课程映射**由 `enumerate_courses.py` 分页拉取目录后重新生成 `courses.py`，课程变动时重跑即可。
- **Cookie 获取是关键**：config.json 需填登录态（从浏览器开发者工具复制），失效会导致签名接口返回空。
- ⚠️ `config.json` 与下载产物都在 `.gitignore` 里，**不要提交登录态**。
- **多课程支持**：`download.py` 产出 `/data/hanzi`（108 节短动画）；`download_pinzi.py` 产出 `/data/pinzi`（18 节长视频 + 封面 + `meta.json`），
  用 `course_order()` 重排课程顺序 —— 该接口传 `sort=asc` 实际返回**倒序**，直接按接口顺序编号会把「总结篇」编成 001。

## 命令速查

| 命令 | 说明 |
|---|---|
| `cp config.example.json config.json` | 生成配置（填入 Cookie） |
| `python3 download.py` | 全量下载（断点续传 / 自动重试） |
| `python3 enumerate_courses.py` | 重新枚举目录并生成 `courses.py` |
| `python3 download_pinzi.py --cookie-file /tmp/xiaoe_cookies.txt --outdir /data/pinzi` | 下载《汉字是拼出来的》（建议 cookie 文件设 600，脚本不强制校验） |

## 深入阅读

- [工作原理与踩坑记录（完整版）](../../docs/modules/xiaoe-downloader.md) —— 目录结构、Cookie 获取、链路细节、实测参数
- [视频点播模块](../../README_hanzi.md)（《汉字是画出来的》产物服务于该功能）· [汉字拼读课](../../README_pinzi.md)（《汉字是拼出来的》产物）· [全站文档导航](../../README.md)
