#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

if [ ! -f ".env.local" ]; then
  echo "[sync_yuque] 未找到 .env.local，请先运行 ./yuque-sync setup 自动生成配置。" >&2
  exit 1
fi

set -a
# shellcheck source=/dev/null
source .env.local
set +a

SYNC_TARGETS="${SYNC_TARGETS:-both}"
case "$SYNC_TARGETS" in
  pages)
    DO_FEISHU=false
    DO_PAGES=true
    ;;
  feishu)
    DO_FEISHU=true
    DO_PAGES=false
    ;;
  *)
    DO_FEISHU=true
    DO_PAGES=true
    ;;
esac
FORCE_PAGES=false
FORCE_FEISHU=false
NO_PUSH=false

for arg in "$@"; do
  case "$arg" in
    --feishu-only)
      DO_FEISHU=true
      DO_PAGES=false
      ;;
    --pages-only)
      DO_FEISHU=false
      DO_PAGES=true
      ;;
    --force-pages)
      FORCE_PAGES=true
      ;;
    --force-feishu)
      FORCE_FEISHU=true
      ;;
    --no-push)
      NO_PUSH=true
      ;;
    -h|--help)
      cat <<'EOF'
用法: scripts/sync_yuque.sh [选项]

选项:
  --feishu-only   仅增量同步语雀至飞书私有知识库
  --pages-only    仅导出公开子集并构建/发布纯静态 GitHub Pages
  --force-pages   即使语雀无变更，也强制重新构建并发布纯静态博客
  --force-feishu  即使语雀无变更，也强制执行一轮飞书增量对账
  --no-push       仅镜像静态产物到本地博客目录，不执行 git commit/push
EOF
      exit 0
      ;;
    *)
      echo "[sync_yuque] 未知参数: $arg（使用 --help 查看用法）" >&2
      exit 2
      ;;
  esac
done

# 1. 元数据门控 + 并发增量拉取 + 双口径导出公开子集至 site/docs/
if [ "$FORCE_PAGES" = true ] && [ "$DO_FEISHU" = false ]; then
  if [ -f ".sync_runtime/toc_full.json" ]; then
    echo "[sync_yuque] --pages-only --force-pages：基于本地 toc_full.json 重导公开子集。"
    python3 sync_v3/sync_rules.py --reexport
  else
    echo "[sync_yuque] --pages-only --force-pages：跳过语雀拉取，直接使用当前 site/docs/ 重建。"
  fi
else
  set +e
  python3 sync_v3/toc_gate.py --direct-only --local-exit-on-empty
  GATE_EXIT=$?
  set -e

  if [ "$GATE_EXIT" -eq 10 ]; then
    if [ "$FORCE_PAGES" = false ] && [ "$FORCE_FEISHU" = false ]; then
      echo "[sync_yuque] 语雀无新变更，已秒退。"
      exit 0
    fi
    echo "[sync_yuque] 语雀无新变更，按参数强制执行后续步骤。"
  elif [ "$GATE_EXIT" -ne 0 ]; then
    echo "[sync_yuque] 门控拉取或脱敏门禁失败（退出码 $GATE_EXIT）。" >&2
    echo "[sync_yuque] 提示：若语雀 Cookie 已过期，运行 sync-yuque cookie 可 10 秒更新；或运行 sync-yuque doctor 一键体检。" >&2
    exit "$GATE_EXIT"
  fi
fi

# 2. 按需预处理公开 Markdown（保护 VitePress mtime 缓存与公式 + 脱敏硬门禁）
if [ "$DO_PAGES" = true ]; then
  node sync_v3/prepare_vitepress.mjs
fi

# 3. 执行飞书增量同步 & 本地 VitePress 构建（同时开启时并行跑）
STATUS_FEISHU=0
STATUS_VITE=0

if [ "$DO_FEISHU" = true ] && [ "$DO_PAGES" = true ]; then
  python3 sync_v3/sync_feishu.py &
  PID_FEISHU=$!

  (cd site && npx --no-install vitepress build docs) &
  PID_VITE=$!

  wait "$PID_FEISHU" || STATUS_FEISHU=$?
  wait "$PID_VITE" || STATUS_VITE=$?
elif [ "$DO_FEISHU" = true ]; then
  python3 sync_v3/sync_feishu.py || STATUS_FEISHU=$?
elif [ "$DO_PAGES" = true ]; then
  (cd site && npx --no-install vitepress build docs) || STATUS_VITE=$?
fi

# 4. 产物脱敏硬门禁 + 纯静态镜像推送至 GitHub Pages 仓库
if [ "$DO_PAGES" = true ] && [ "$STATUS_VITE" -eq 0 ]; then
  PUB_ARGS=()
  if [ "$NO_PUSH" = true ]; then
    PUB_ARGS+=(--no-push)
  fi
  python3 sync_v3/publish_pages.py ${PUB_ARGS[@]+"${PUB_ARGS[@]}"}
fi

if [ "$STATUS_FEISHU" -ne 0 ] || [ "$STATUS_VITE" -ne 0 ]; then
  echo "[sync_yuque] 存在失败项 (feishu=$STATUS_FEISHU, vitepress=$STATUS_VITE)，进度已保存在加密 sync_state.enc。" >&2
  exit 1
fi

echo "[sync_yuque] 同步完成。"
