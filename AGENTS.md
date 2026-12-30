# 项目规矩（Agent 必读）

本仓库是生产站点 `https://doudoutech.cloud/` 的代码源。除常规开发规范（见
[docs/architecture.md](./docs/architecture.md)、[docs/frontend-standards.md](./docs/frontend-standards.md)）
外，另有以下**强制规矩**：

## 新功能改完即自动发布

每次完成一个新功能或功能改动，在自检通过后**必须自动执行**：

```bash
./scripts/publish.sh "feat(<feature>): 一句话说明"
```

这条命令会依次完成：

1. **门禁**：后端 `selftest.py` + 前端 `audit-ui.mjs` / `npm test` / `tsc --noEmit` / `npm run build`；
   任一失败就先修复，**绝不跳过门禁推送或部署**。
2. **远程**：`git add -A` → `git commit` → `git push origin main`（GitHub 仓库 `Congxiang1994/Lottery`）。
3. **生产**：`rsync` 同步仓库根（含 `frontend/dist`）到 `lottery` 的 `/opt/lottery`，
   校准 `.py` 权限为 644 → `sudo systemctl restart lottery` → 等待 `/api/health` 通过。

约定：

- 只在 `main` 分支发布；脚本支持 `LOTTERY_PROD_HOST` / `LOTTERY_PROD_DIR` 覆盖目标。
- 推送/部署失败时如实报告失败环节与原因，**不要**假装已上线；生产 502 时先查
  `journalctl -u lottery -n 50` 与文件权限。
- 数据库在 `/data/lottery`，不与代码同步；rsync 排除本地库、`.venv`、`node_modules`、`.workbuddy`。
- 用户明确要求「只改本地 / 先别推」时以用户当次指令为准，不自动发布。

## 开发完即提交代码 + 清理缓存垃圾

每次开发（新功能、缺陷修复、文档或配置改动）完成后，**必须及时提交到代码仓，并清理开发过程产生的缓存垃圾**，
不要积攒未提交改动，也不要把缓存垃圾留在工作区：

1. **提交**：自检通过后执行 `./scripts/publish.sh "<type>(<scope>): 一句话说明"`
   （`type` 用 `feat` / `fix` / `docs` / `chore` 等），由它完成 `git add -A` → `commit` → `push origin main`。
   用户当次明确要求「只改本地 / 先别推」时，至少本地 `git commit`，不 push、不部署。
2. **清理**：提交前必须清理缓存垃圾；`publish.sh` 会在门禁之后、提交之前自动调用
   `./scripts/clean-cache.sh`。也可以单独运行：

   ```bash
   ./scripts/clean-cache.sh            # 立即清理
   ./scripts/clean-cache.sh --dry-run  # 先看会删哪些条目，不删除
   ```

   清理范围（可再生的缓存 / 系统垃圾）：`__pycache__/`、`*.pyc` / `*.pyo`、`.pytest_cache/`、
   `.mypy_cache/`、`.ruff_cache/`、`.DS_Store`、`*.tsbuildinfo`、`frontend/vite.config.ts.timestamp-*.mjs`。
   **绝不清理**：`node_modules/`、`backend/.venv/`、`frontend/dist/`（部署产物）、
   `backend/app/lottery/data/`（本地测试数据）、`backend/.geo/`（离线 IP 库）、`.workbuddy/`（会话/记忆元数据）。
3. **验收**：提交后 `git status` 应干净（无未提交改动、无未被忽略的缓存垃圾）；
   推送或部署失败时如实报告失败环节与原因，**不要**假装已完成。

详细运维说明见 [docs/deployment.md](./docs/deployment.md)。
