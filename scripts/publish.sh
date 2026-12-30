#!/usr/bin/env bash
# Lottery · 新功能改完后的自动发布（CI 风格本地门禁 → 提交推送 → 同步生产 → 重启验收）
#
# 规矩见仓库根 AGENTS.md 与 docs/architecture.md §扩展新功能。
#
# 用法：
#   ./scripts/publish.sh "feat(xxx): 一句话说明"
#
# 流程：
#   1. 前置门禁：后端 selftest + 前端 UI 审计 / 单测 / tsc / build（任一失败立即中止，不推不部署）
#   2. 清理开发缓存垃圾（scripts/clean-cache.sh，只删可再生的 __pycache__/pyc/.DS_Store 等）
#   3. git add -A && commit && push origin main
#   4. rsync 同步仓库根（含 frontend/dist）到生产 /opt/lottery，排除依赖 / 本地库 / 元数据
#   5. 生产侧 chmod 644（防 0600 让 worker 起不来）→ systemctl restart lottery → /api/health 验收
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

MSG="${1:-}"
if [ -z "$MSG" ]; then
  echo "用法: ./scripts/publish.sh \"<commit message>\"" >&2
  exit 2
fi

BRANCH="$(git rev-parse --abbrev-ref HEAD)"
if [ "$BRANCH" != "main" ]; then
  echo "✗ 只允许在 main 分支发布（当前: $BRANCH）" >&2
  exit 1
fi

PROD_HOST="${LOTTERY_PROD_HOST:-lottery}"
PROD_DIR="${LOTTERY_PROD_DIR:-/opt/lottery}"

step() { echo -e "\n\033[36m==> $1\033[0m"; }

step "[1/5] 发布前门禁"
(
  cd "$ROOT/backend"
  .venv/bin/python scripts/selftest.py
)
(
  cd "$ROOT/frontend"
  node scripts/audit-ui.mjs
  npm test
  npx tsc --noEmit
  npm run build
)

step "[2/5] 清理开发缓存垃圾"
"$ROOT/scripts/clean-cache.sh"

step "[3/5] 提交并推送 origin/main"
git add -A
if git diff --cached --quiet; then
  echo "没有需要发布的变更，跳过提交与部署"
  exit 0
fi
git commit -m "$MSG"
git push origin main
COMMIT="$(git rev-parse --short HEAD)"
echo "已推送: $COMMIT"

step "[4/5] 同步代码到生产 $PROD_HOST:$PROD_DIR"
rsync -az \
  --exclude '.git' \
  --exclude 'node_modules' \
  --exclude 'backend/.venv' \
  --exclude 'backend/app/lottery/data' \
  --exclude 'backend/.geo' \
  --exclude '.workbuddy' \
  --exclude '__pycache__' \
  --exclude '*.pyc' \
  --exclude '*.log' \
  --exclude '.DS_Store' \
  ./ "$PROD_HOST:$PROD_DIR/"

step "[5/5] 生产权限校准 + 重启 + 健康检查"
ssh -o BatchMode=yes "$PROD_HOST" "set -e
  sudo find $PROD_DIR/backend -name '*.py' -not -path '*/.venv/*' -exec chmod 644 {} +
  sudo systemctl restart lottery
  ok=0
  for i in \$(seq 1 20); do
    if curl -sf -m 3 http://127.0.0.1:8081/api/health >/dev/null; then ok=1; break; fi
    sleep 1
  done
  if [ \"\$ok\" != 1 ]; then
    echo '✗ 生产健康检查失败，请查看: journalctl -u lottery -n 50' >&2
    exit 1
  fi
  echo -n 'health: '; curl -sf -m 5 http://127.0.0.1:8081/api/health; echo
  echo -n 'service: '; systemctl is-active lottery
"

echo -e "\n\033[32m✓ 发布完成\033[0m  commit=$COMMIT  https://github.com/Congxiang1994/Lottery/commit/$COMMIT"
