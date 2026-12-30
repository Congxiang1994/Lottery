#!/usr/bin/env bash
# Lottery · 清理开发过程产生的缓存垃圾文件
#
# 规矩见仓库根 AGENTS.md「开发完即提交代码 + 清理缓存垃圾」。
# 可单独运行，也会被 scripts/publish.sh 在门禁之后、提交之前自动调用。
#
# 用法：
#   ./scripts/clean-cache.sh            # 立即清理
#   ./scripts/clean-cache.sh --dry-run  # 只列出将删除的条目，不删除
#
# 原则：只删可再生的缓存 / 系统垃圾；依赖、部署产物、本地数据、工作区元数据一律不碰。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

DRY_RUN=0
case "${1:-}" in
  --dry-run) DRY_RUN=1 ;;
  "") ;;
  *)
    echo "用法: ./scripts/clean-cache.sh [--dry-run]" >&2
    exit 2
    ;;
esac

# 绝不进入的目录：依赖 / 部署产物 / 本地数据 / 工作区元数据
PRUNE_PATHS=(
  "./.git"
  "./frontend/node_modules"
  "./backend/.venv"
  "./frontend/dist"
  "./backend/app/lottery/data"
  "./backend/.geo"
  "./.workbuddy"
)

prune_expr=()
for p in "${PRUNE_PATHS[@]}"; do
  prune_expr+=(-path "$p" -prune -o)
done

LIST="$(mktemp "${TMPDIR:-/tmp}/lottery-clean-cache.XXXXXX")"
trap 'rm -f "$LIST"' EXIT

# 目录型缓存整目录删除；文件型垃圾逐个删除。只输出 NUL 分隔的路径。
find . \
  "${prune_expr[@]}" \
  \( -type d \( -name __pycache__ -o -name .pytest_cache -o -name .mypy_cache -o -name .ruff_cache \) -prune -print0 \
     -o -type f \( -name '*.pyc' -o -name '*.pyo' -o -name '.DS_Store' -o -name '*.tsbuildinfo' \
                   -o -name 'vite.config.ts.timestamp-*.mjs' \) -print0 \) \
  > "$LIST"

count=0
size_kb=0
while IFS= read -r -d '' entry; do
  count=$((count + 1))
  sz="$(du -sk "$entry" 2>/dev/null | awk '{print $1}' || true)"
  size_kb=$((size_kb + ${sz:-0}))
  if [ "$DRY_RUN" = 1 ]; then
    echo "  [dry-run] $entry"
  else
    rm -rf "$entry"
  fi
done < "$LIST"

if [ "$count" -eq 0 ]; then
  echo "✓ 没有发现缓存垃圾"
elif [ "$DRY_RUN" = 1 ]; then
  echo "（dry-run）共发现 $count 项缓存垃圾，约 ${size_kb} KB；去掉 --dry-run 即清理"
else
  echo "✓ 已清理 $count 项缓存垃圾，释放约 ${size_kb} KB"
fi
