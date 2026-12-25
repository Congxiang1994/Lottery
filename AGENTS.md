# 项目规矩（Agent 必读）

本仓库是生产站点 `https://doudoutech.cloud/` 的代码源。除常规开发规范（见
[docs/architecture.md](./docs/architecture.md)、[docs/frontend-standards.md](./docs/frontend-standards.md)）
外，新增一条**强制规矩**：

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

详细运维说明见 [docs/deployment.md](./docs/deployment.md)。
