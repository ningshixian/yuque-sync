#!/usr/bin/env python3
"""
将本地 VitePress 编译后的纯静态产物（dist）安全镜像至 GitHub Pages 仓库。

设计原则：
- 博客仓库只保留纯静态 HTML/CSS/JS/图片 + .nojekyll，零脚本、零 Secrets、零构建配置。
- 四重安全防线：目标仓合法性校验、最小 HTML 数校验、禁代码/敏感文件校验、脱敏硬门禁。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from sync_rules import DEFAULT_DOCS_SUBDIR, PublicGateError, TargetRules, assert_public_clean, load_rules

FORBIDDEN_EXTS = {".py", ".sh", ".mjs", ".cjs"}
FORBIDDEN_NAMES = {
    "package.json",
    "package-lock.json",
    "requirements.txt",
    "sync_state.enc",
    "sync_rules.json",
    "feishu_token.enc",
    ".github",
    "docker",
    ".sync_runtime",
}
MIN_HTML_COUNT = 10
PRESERVED_ROOT_NAMES = {".git", "README.md", "CNAME"}


def _validate_target(repo_root: Path, target_repo: Path) -> None:
    if not target_repo.exists() or not target_repo.is_dir():
        raise PublicGateError(f"目标博客仓库不存在: {target_repo}")
    if not (target_repo / ".git").exists():
        raise PublicGateError(f"目标目录不是 Git 仓库（缺少 .git）: {target_repo}")
    if target_repo.resolve() == repo_root.resolve():
        raise PublicGateError("目标博客仓库不能与工具仓库相同！")


def _validate_dist(dist_dir: Path) -> int:
    if not dist_dir.exists() or not (dist_dir / "index.html").is_file():
        raise PublicGateError(f"VitePress 产物不完整（缺少 index.html）: {dist_dir}")
    html_files = list(dist_dir.rglob("*.html"))
    if len(html_files) < MIN_HTML_COUNT:
        raise PublicGateError(
            f"VitePress 产物 HTML 数量异常偏少（{len(html_files)} < {MIN_HTML_COUNT}），已中止以防误清空博客。"
        )
    bad: list[str] = []
    for p in dist_dir.rglob("*"):
        name = p.name
        if name in FORBIDDEN_NAMES or name.startswith(".env"):
            bad.append(p.relative_to(dist_dir).as_posix())
        elif p.is_file() and p.suffix.lower() in FORBIDDEN_EXTS:
            bad.append(p.relative_to(dist_dir).as_posix())
    if bad:
        sample = ", ".join(bad[:10])
        raise PublicGateError(f"产物中发现禁止发布的非静态/敏感文件: {sample}")
    return len(html_files)


def _mirror_dist_to_repo(dist_dir: Path, target_repo: Path) -> None:
    for item in list(target_repo.iterdir()):
        if item.name in PRESERVED_ROOT_NAMES:
            continue
        if item.is_dir() and not item.is_symlink():
            shutil.rmtree(item)
        else:
            item.unlink(missing_ok=True)

    for item in dist_dir.iterdir():
        if item.name in PRESERVED_ROOT_NAMES:
            continue
        dst = target_repo / item.name
        if item.is_dir():
            shutil.copytree(item, dst, symlinks=False)
        else:
            shutil.copy2(item, dst)

    (target_repo / ".nojekyll").write_text("", encoding="utf-8")


def _run_git(target_repo: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(target_repo),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="安全发布纯静态 VitePress 产物至 GitHub Pages 仓库")
    parser.add_argument("--repo-root", default=str(Path(__file__).resolve().parent.parent), help="工具仓库根目录")
    parser.add_argument("--dist-dir", default="", help="VitePress 构建产物目录（默认 <repo-root>/site/docs/.vitepress/dist）")
    parser.add_argument("--target-repo", default="", help="GitHub Pages 仓库本地路径（默认读 GITHUB_PAGES_REPO_DIR）")
    parser.add_argument("--branch", default="main", help="推送分支（默认 main）")
    parser.add_argument("--no-push", action="store_true", help="仅镜像并本地提交（或更新工作区），不推送远端")
    parser.add_argument("--message", default="chore(site): sync static blog from yuque", help="Git 提交说明")
    parser.add_argument("--docs-subdir", default=DEFAULT_DOCS_SUBDIR, help="公开文档子目录（默认 site/docs）")
    args = parser.parse_args()

    repo_root = Path(args.repo_root).resolve()
    dist_dir = Path(args.dist_dir).resolve() if args.dist_dir else (repo_root / args.docs_subdir / ".vitepress" / "dist")
    raw_target = args.target_repo or os.environ.get("GITHUB_PAGES_REPO_DIR", "").strip()
    if not raw_target:
        print("[publish_pages] 缺少目标仓库路径：请在 .env.local 设置 GITHUB_PAGES_REPO_DIR 或传 --target-repo", file=sys.stderr)
        return 1
    target_repo = Path(raw_target).expanduser().resolve()

    try:
        _validate_target(repo_root, target_repo)
        html_count = _validate_dist(dist_dir)
        rules_cfg = load_rules(repo_root)
        gh_rules = TargetRules(rules_cfg.get("github"))
        stats = assert_public_clean(repo_root, gh_rules, check_dist=True, docs_subdir=args.docs_subdir)
        print(
            f"[publish_pages] 安全校验通过：HTML {html_count} 页，脱敏扫描 Markdown {stats['scanned_md']} 篇 / HTML {stats['scanned_html']} 页。"
        )
    except Exception as exc:
        print(f"[publish_pages] 拦截（未改动目标博客仓库）: {exc}", file=sys.stderr)
        return 1

    _mirror_dist_to_repo(dist_dir, target_repo)
    print(f"[publish_pages] 已纯净镜像静态产物至: {target_repo}")

    if args.no_push:
        print("[publish_pages] 已指定 --no-push，未执行 git commit/push。")
        return 0

    add_res = _run_git(target_repo, ["add", "-A"])
    if add_res.returncode != 0:
        print(f"[publish_pages] git add 失败: {add_res.stderr.strip()}", file=sys.stderr)
        return 1

    diff_res = _run_git(target_repo, ["diff", "--cached", "--quiet"])
    if diff_res.returncode == 0:
        print("[publish_pages] 博客静态产物无变更，跳过提交与推送。")
        return 0

    commit_res = _run_git(target_repo, ["commit", "-m", args.message])
    if commit_res.returncode != 0:
        print(f"[publish_pages] git commit 失败: {commit_res.stderr.strip() or commit_res.stdout.strip()}", file=sys.stderr)
        return 1
    print(f"[publish_pages] 已提交: {args.message}")

    push_res = _run_git(target_repo, ["-c", "pack.useSparse=false", "push", "origin", args.branch])
    if push_res.returncode != 0:
        print(f"[publish_pages] git push 失败: {push_res.stderr.strip()}", file=sys.stderr)
        return 1
    print(f"[publish_pages] 已推送至 origin/{args.branch}，GitHub Pages 将自动发布。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
