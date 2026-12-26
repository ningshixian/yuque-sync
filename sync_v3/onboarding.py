#!/usr/bin/env python3
"""
yuque-sync 新手开箱即用模块：
- setup : 交互式零手写配置向导（选单端/双端、自动装依赖、自动发现语雀库与飞书空间、自动建「已归档」节点、写别名）
- doctor: 只读一键体检排错（亮绿灯/红灯，给出明确修复指引，绝不打印明文凭证）
- cookie: 10 秒安全更新语雀 _yuque_session Cookie（先联网校验，成功再原子写回 .env.local）
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ".env.local"
RULES_FILE = "sync_rules.json"
DEFAULT_STATE_FILE = "sync_state.enc"
DEFAULT_SCRUB_KEYWORDS = ["求职", "离职", "备考", "面经", "投递简历"]
FEISHU_API_BASE = "https://open.feishu.cn/open-apis"

TARGET_LABELS = {
    "both": "双端（飞书 Wiki + GitHub 纯静态博客）",
    "pages": "仅 GitHub 纯静态博客（最轻量，无需飞书应用）",
    "feishu": "仅飞书 Wiki（无需 Node.js / VitePress）",
}


def normalize_yuque_cookie(raw: str) -> str:
    """兼容粘贴纯值、_yuque_session=xxx 或整段 Cookie 请求头，统一提取纯 session 值。"""
    text = str(raw or "").strip().strip('"').strip("'")
    if not text:
        return ""
    if text.lower().startswith("cookie:"):
        text = text.split(":", 1)[1].strip()
    m = re.search(r"(?:^|;\s*)_yuque_session=([^;\s]+)", text)
    if m:
        return m.group(1).strip()
    if ";" in text or "=" in text:
        for part in text.split(";"):
            part = part.strip()
            if part.startswith("_yuque_session="):
                return part.split("=", 1)[1].strip()
    return text.strip()


def parse_selection(raw: str, total: int, default_all: bool = True) -> list[int]:
    """解析序号选择：all / none / 1,3,5 / 1-4，返回去重排序后的 0-based 索引列表。"""
    if total <= 0:
        return []
    text = str(raw or "").strip().lower()
    if not text:
        return list(range(total)) if default_all else []
    if text in ("all", "*", "a"):
        return list(range(total))
    if text in ("none", "0", "n", "skip"):
        return []
    selected: set[int] = set()
    for token in re.split(r"[,，\s]+", text):
        if not token:
            continue
        if "-" in token:
            parts = token.split("-", 1)
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                start, end = int(parts[0]), int(parts[1])
                if start > end:
                    start, end = end, start
                for idx in range(start, end + 1):
                    if 1 <= idx <= total:
                        selected.add(idx - 1)
        elif token.isdigit():
            idx = int(token)
            if 1 <= idx <= total:
                selected.add(idx - 1)
    return sorted(selected)


def read_env_file(path: Path) -> dict[str, str]:
    """读取 .env.local 键值对（不修改 os.environ）。"""
    env: dict[str, str] = {}
    if not path.is_file():
        return env
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
            v = v[1:-1]
        if k:
            env[k] = v
    return env


def upsert_env_file(path: Path, updates: dict[str, str]) -> None:
    """原子更新 .env.local 指定键，保留原有注释与未提及键，并强制 chmod 600。"""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else []
    remaining = dict(updates)
    new_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        matched_key: Optional[str] = None
        if stripped and not stripped.startswith("#") and "=" in stripped:
            head = stripped[7:].strip() if stripped.startswith("export ") else stripped
            cand = head.split("=", 1)[0].strip()
            if cand in remaining:
                matched_key = cand
        if matched_key is not None:
            val = str(remaining.pop(matched_key)).replace('"', '\\"')
            new_lines.append(f'{matched_key}="{val}"')
        else:
            new_lines.append(line)

    for k, v in remaining.items():
        val = str(v).replace('"', '\\"')
        new_lines.append(f'{k}="{val}"')

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    tmp.write_text("\n".join(new_lines).rstrip("\n") + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def _norm_name(name: str) -> str:
    return re.sub(r"\s+", "", str(name or "").strip()).lower()


def match_feishu_space(book_name: str, spaces: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """按库名精确或忽略空格/大小写匹配飞书 Wiki 空间。"""
    if not book_name or not spaces:
        return None
    for sp in spaces:
        if str(sp.get("name") or "").strip() == book_name.strip():
            return sp
    target = _norm_name(book_name)
    for sp in spaces:
        if _norm_name(sp.get("name") or "") == target:
            return sp
    return None


def _mask(value: str) -> str:
    if not value:
        return "(未设置)"
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}...{value[-4:]}"


def _valid_fernet_key(key: str) -> bool:
    if not key:
        return False
    try:
        from cryptography.fernet import Fernet

        Fernet(key.encode("utf-8"))
        return True
    except Exception:
        return False


def _generate_fernet_key() -> str:
    from cryptography.fernet import Fernet

    return Fernet.generate_key().decode("utf-8")


def _fetch_yuque_books(token: str) -> list[dict[str, Any]]:
    import httpx

    headers = {
        "Cookie": f"_yuque_session={token}",
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
        "Accept": "application/json",
    }
    with httpx.Client(timeout=15.0, follow_redirects=True) as client:
        resp = client.get("https://www.yuque.com/api/books", headers=headers)
    if resp.status_code in (401, 403):
        raise RuntimeError(f"语雀返回 HTTP {resp.status_code}（Cookie 已失效或无权限）")
    if resp.status_code >= 400:
        raise RuntimeError(f"语雀返回 HTTP {resp.status_code}")
    try:
        body = resp.json()
    except Exception as exc:
        raise RuntimeError("语雀接口返回非 JSON（Cookie 失效或触发风控）") from exc
    raw_books = body.get("data") if isinstance(body, dict) else body
    if not isinstance(raw_books, list):
        raise RuntimeError("语雀 /api/books 响应格式异常")
    books: list[dict[str, Any]] = []
    for b in raw_books:
        books.append(
            {
                "id": b.get("id"),
                "name": str(b.get("name") or b.get("slug") or "").strip(),
                "slug": str(b.get("slug") or "").strip(),
                "docs_count": int(b.get("items_count") or b.get("docs_count") or 0),
            }
        )
    return books


def _get_feishu_tenant_token(app_id: str, app_secret: str) -> tuple[str, int]:
    import httpx

    with httpx.Client(timeout=15.0) as client:
        resp = client.post(
            f"{FEISHU_API_BASE}/auth/v3/tenant_access_token/internal",
            json={"app_id": app_id, "app_secret": app_secret},
        )
    data = resp.json()
    if resp.status_code >= 400 or data.get("code") != 0:
        raise RuntimeError(f"飞书鉴权失败: code={data.get('code')} msg={data.get('msg')}")
    return str(data["tenant_access_token"]), int(data.get("expire") or 0)


def _list_feishu_spaces(token: str) -> list[dict[str, Any]]:
    import httpx

    items: list[dict[str, Any]] = []
    page_token: Optional[str] = None
    with httpx.Client(timeout=20.0) as client:
        while True:
            params: dict[str, Any] = {"page_size": 50}
            if page_token:
                params["page_token"] = page_token
            resp = client.get(
                f"{FEISHU_API_BASE}/wiki/v2/spaces",
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
            data = resp.json()
            if resp.status_code >= 400 or data.get("code") != 0:
                raise RuntimeError(f"读取飞书空间列表失败: code={data.get('code')} msg={data.get('msg')}")
            body = data.get("data") or {}
            items.extend(body.get("items") or [])
            if not body.get("has_more"):
                break
            page_token = body.get("page_token")
    return items


def _list_space_root_nodes(token: str, space_id: str) -> list[dict[str, Any]]:
    import httpx

    nodes: list[dict[str, Any]] = []
    page_token: Optional[str] = None
    with httpx.Client(timeout=20.0) as client:
        while True:
            params: dict[str, Any] = {"page_size": 50}
            if page_token:
                params["page_token"] = page_token
            resp = client.get(
                f"{FEISHU_API_BASE}/wiki/v2/spaces/{space_id}/nodes",
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
            data = resp.json()
            if resp.status_code >= 400 or data.get("code") != 0:
                raise RuntimeError(f"读取空间节点失败: code={data.get('code')} msg={data.get('msg')}")
            body = data.get("data") or {}
            nodes.extend(body.get("items") or [])
            if not body.get("has_more"):
                break
            page_token = body.get("page_token")
    return nodes


def _create_archive_node(token: str, space_id: str, parent_node_token: str = "") -> str:
    import httpx

    payload: dict[str, Any] = {
        "obj_type": "docx",
        "node_type": "origin",
        "title": "已归档",
    }
    if parent_node_token:
        payload["parent_node_token"] = parent_node_token
    with httpx.Client(timeout=20.0) as client:
        resp = client.post(
            f"{FEISHU_API_BASE}/wiki/v2/spaces/{space_id}/nodes",
            json=payload,
            headers={"Authorization": f"Bearer {token}"},
        )
    data = resp.json()
    if resp.status_code >= 400 or data.get("code") != 0:
        raise RuntimeError(f"创建「已归档」节点失败: code={data.get('code')} msg={data.get('msg')}")
    node = (data.get("data") or {}).get("node") or {}
    return str(node.get("node_token") or "")


def _check_python_module(mod: str) -> bool:
    try:
        __import__(mod)
        return True
    except Exception:
        return False


def _detect_shell_rc() -> Path:
    shell = os.environ.get("SHELL", "")
    if "zsh" in shell or (Path.home() / ".zshrc").exists():
        return Path.home() / ".zshrc"
    return Path.home() / ".bashrc"


def _install_alias(repo_root: Path) -> Path:
    rc_path = _detect_shell_rc()
    entry = repo_root / "yuque-sync"
    alias_line = f'alias sync-yuque="{entry}"'
    text = rc_path.read_text(encoding="utf-8", errors="replace") if rc_path.exists() else ""
    if re.search(r"^alias sync-yuque=.*$", text, flags=re.M):
        text = re.sub(r"^alias sync-yuque=.*$", alias_line, text, flags=re.M)
    else:
        text = (text.rstrip("\n") + "\n" if text else "") + alias_line + "\n"
    rc_path.write_text(text, encoding="utf-8")
    return rc_path


def _prompt_yes(prompt: str, default: bool = True, input_fn: Callable[[str], str] = input) -> bool:
    hint = "Y/n" if default else "y/N"
    ans = input_fn(f"{prompt} [{hint}]: ").strip().lower()
    if not ans:
        return default
    return ans in ("y", "yes", "是", "1")


def _check_enc_state(enc_path: Path, key: str) -> tuple[bool, str]:
    try:
        from cryptography.fernet import Fernet

        raw = enc_path.read_bytes()
        data = json.loads(Fernet(key.encode("utf-8")).decrypt(raw).decode("utf-8"))
        docs = data.get("docs") or {}
        toc_data = data.get("__toc_snapshot__") or data.get("toc") or {}
        toc_entries = toc_data.get("entries") or []
        toc_docs = sum(1 for e in toc_entries if e.get("node_kind") == "doc")
        return True, f"解密正常（已跟踪飞书记录 {len(docs)} 篇，TOC 快照 {toc_docs} 篇）"
    except Exception as exc:
        return False, f"无法解密（请确认 FEISHU_TOKEN_KEY 与创建时一致）: {type(exc).__name__}"


def run_doctor(repo_root: Path, print_fn: Callable[[str], None] = print, offline: bool = False) -> int:
    """只读一键体检，返回 0 表示无阻塞项，1 表示存在阻塞项。"""
    ok_cnt = 0
    warn_cnt = 0
    fail_cnt = 0

    def ok(msg: str) -> None:
        nonlocal ok_cnt
        ok_cnt += 1
        print_fn(f"  ✓ {msg}")

    def warn(msg: str, fix: str = "") -> None:
        nonlocal warn_cnt
        warn_cnt += 1
        print_fn(f"  ⚠ {msg}" + (f"\n      修复: {fix}" if fix else ""))

    def fail(msg: str, fix: str = "") -> None:
        nonlocal fail_cnt
        fail_cnt += 1
        print_fn(f"  ✗ {msg}" + (f"\n      修复: {fix}" if fix else ""))

    print_fn("=== yuque-sync 一键体检 ===")
    env_path = repo_root / ENV_FILE
    rules_path = repo_root / RULES_FILE
    env = read_env_file(env_path)
    targets = env.get("SYNC_TARGETS", "both").strip().lower() or "both"
    if targets not in TARGET_LABELS:
        targets = "both"
    use_feishu = targets in ("both", "feishu")
    use_pages = targets in ("both", "pages")
    print_fn(f"当前同步模式: {TARGET_LABELS[targets]} (SYNC_TARGETS={targets})")

    print_fn("\n[1/4] 本地环境与依赖")
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    if sys.version_info >= (3, 10):
        ok(f"Python {py_ver}")
    else:
        fail(f"Python 版本过低 ({py_ver}，需要 3.10+)", "请安装 Python 3.11+")

    missing_py = [pkg for mod, pkg in (("httpx", "httpx[http2]"), ("aiofiles", "aiofiles"), ("cryptography", "cryptography"), ("PIL", "Pillow")) if not _check_python_module(mod)]
    if not missing_py:
        ok("Python 依赖已齐全（httpx / aiofiles / cryptography / Pillow）")
    else:
        fail(f"缺少 Python 依赖: {', '.join(missing_py)}", "pip3 install -r requirements.txt")

    if use_pages:
        if shutil.which("node"):
            ok(f"Node.js 已安装 ({shutil.which('node')})")
        else:
            fail("未找到 Node.js（构建 GitHub 博客需要）", "brew install node  或安装 Node 20+")
        if (repo_root / "site" / "node_modules" / "vitepress").exists():
            ok("VitePress 本地依赖已就绪 (site/node_modules)")
        else:
            fail("缺少 site/node_modules（VitePress 未安装）", "(cd site && npm install)")
    if use_feishu:
        if shutil.which("pandoc"):
            ok(f"Pandoc 已安装 ({shutil.which('pandoc')})")
        else:
            warn("未找到 Pandoc（含图文档导入飞书需要，纯文本不受影响）", "brew install pandoc")

    print_fn("\n[2/4] 本地配置文件")
    if env_path.is_file():
        mode = oct(env_path.stat().st_mode & 0o777)
        if mode == "0o600":
            ok(f".env.local 存在且权限安全 ({mode})")
        else:
            warn(f".env.local 权限偏宽 ({mode})", "chmod 600 .env.local")
    else:
        fail("缺少 .env.local", "运行 ./yuque-sync setup 自动生成")

    token_key = env.get("FEISHU_TOKEN_KEY", "")
    if _valid_fernet_key(token_key):
        ok(f"FEISHU_TOKEN_KEY 格式有效 ({_mask(token_key)})")
    else:
        fail("FEISHU_TOKEN_KEY 缺失或无效", "运行 ./yuque-sync setup 自动生成")

    rules_cfg: dict[str, Any] = {}
    if rules_path.is_file():
        try:
            rules_cfg = json.loads(rules_path.read_text(encoding="utf-8"))
            ok("sync_rules.json 格式有效")
        except Exception as exc:
            fail(f"sync_rules.json 解析失败: {exc}", "运行 ./yuque-sync setup 重新生成")
    else:
        fail("缺少 sync_rules.json", "运行 ./yuque-sync setup 自动生成")

    enc_path = repo_root / DEFAULT_STATE_FILE
    if enc_path.is_file() and _valid_fernet_key(token_key):
        state_ok, state_msg = _check_enc_state(enc_path, token_key)
        if state_ok:
            ok(f"sync_state.enc {state_msg}")
        else:
            fail(f"sync_state.enc {state_msg}")

    print_fn("\n[3/4] 远端连通性")
    yuque_token = normalize_yuque_cookie(env.get("YUQUE_TOKEN", ""))
    if not yuque_token:
        fail("缺少 YUQUE_TOKEN（语雀 Cookie）", "运行 ./yuque-sync cookie 安全录入")
    elif offline:
        warn("已跳过语雀联网检测（--offline）")
    else:
        try:
            y_books = _fetch_yuque_books(yuque_token)
            ok(f"语雀连通正常（可访问 {len(y_books)} 个知识库）")
        except Exception as exc:
            fail(f"语雀连通失败: {exc}", "运行 ./yuque-sync cookie 更新 _yuque_session")

    if use_feishu:
        app_id = env.get("FEISHU_APP_ID", "")
        app_secret = env.get("FEISHU_APP_SECRET", "")
        auth_mode = env.get("FEISHU_AUTH_MODE", "tenant")
        book_targets = ((rules_cfg.get("feishu") or {}).get("book_targets")) or {}
        if not app_id or not app_secret:
            fail("缺少 FEISHU_APP_ID 或 FEISHU_APP_SECRET", "运行 ./yuque-sync setup 配置飞书")
        elif offline:
            warn("已跳过飞书联网检测（--offline）")
        elif auth_mode == "tenant":
            try:
                f_token, expire = _get_feishu_tenant_token(app_id, app_secret)
                ok(f"飞书 tenant 鉴权正常（App ID: {_mask(app_id)}，有效期约 {expire}s）")
                if book_targets:
                    spaces = _list_feishu_spaces(f_token)
                    space_ids = {str(s.get("space_id")) for s in spaces}
                    accessible = sum(1 for cfg in book_targets.values() if isinstance(cfg, dict) and str(cfg.get("space_id", "")) in space_ids)
                    if accessible == len(book_targets):
                        ok(f"飞书目标空间全部可访问（{accessible}/{len(book_targets)} 个）")
                    else:
                        warn(
                            f"部分飞书目标空间未在授权列表中（可访问 {accessible}/{len(book_targets)} 个）",
                            "确认自建应用已加为对应 Wiki 空间管理员",
                        )
                elif not env.get("FEISHU_SPACE_ID"):
                    warn("尚未配置飞书目标空间（book_targets 与 FEISHU_SPACE_ID 均为空）", "运行 ./yuque-sync setup 自动绑定空间")
            except Exception as exc:
                fail(f"飞书连通失败: {exc}", "检查 FEISHU_APP_ID/SECRET 及应用发布状态")
        else:
            ok(f"飞书当前为 {auth_mode} 模式（App ID: {_mask(app_id)}）")

    if use_pages:
        print_fn("\n[4/4] GitHub 博客仓库")
        raw_blog = env.get("GITHUB_PAGES_REPO_DIR", "").strip()
        if not raw_blog:
            fail("缺少 GITHUB_PAGES_REPO_DIR", "运行 ./yuque-sync setup 指定本地博客仓路径")
        else:
            blog_path = Path(raw_blog).expanduser().resolve()
            if not blog_path.is_dir():
                fail(f"博客仓目录不存在: {blog_path}", "运行 ./yuque-sync setup 重新设置或克隆")
            elif not (blog_path / ".git").exists():
                fail(f"博客仓目录缺少 .git: {blog_path}", "请确认它是一个 Git 仓库")
            elif blog_path == repo_root.resolve():
                fail("博客仓不能与 yuque-sync 工具仓是同一目录")
            else:
                ok(f"纯静态博客仓就绪: {blog_path}")
    else:
        print_fn("\n[4/4] GitHub 博客仓库\n  - 当前模式未启用 GitHub 博客，跳过检查。")

    print_fn(f"\n体检汇总: 通过 {ok_cnt} · 警告 {warn_cnt} · 阻塞 {fail_cnt}")
    if fail_cnt == 0:
        print_fn("状态健康！直接运行 sync-yuque（或 ./yuque-sync）即可增量同步。")
        return 0
    return 1


def run_cookie_update(
    repo_root: Path,
    getpass_fn: Callable[[str], str] = getpass.getpass,
    print_fn: Callable[[str], None] = print,
) -> int:
    """安全更新 .env.local 中的 YUQUE_TOKEN（先联网校验通过再落盘）。"""
    print_fn("=== 更新语雀 _yuque_session Cookie ===")
    print_fn("获取步骤：浏览器登录 yuque.com → F12 → Application → Cookies → 复制 _yuque_session 的值。")
    raw = getpass_fn("请粘贴新的 _yuque_session（输入隐藏，直接回车取消）: ")
    token = normalize_yuque_cookie(raw)
    if not token:
        print_fn("已取消，未修改 .env.local。")
        return 0
    print_fn("正在联网校验语雀 Cookie...")
    try:
        books = _fetch_yuque_books(token)
    except Exception as exc:
        print_fn(f"✗ 校验失败，未修改 .env.local：{exc}")
        return 1
    upsert_env_file(repo_root / ENV_FILE, {"YUQUE_TOKEN": token})
    print_fn(f"✓ 校验成功（可访问 {len(books)} 个知识库），已安全更新 .env.local。")
    return 0


def run_setup(repo_root: Path) -> int:
    """交互式零手写配置向导。"""
    print("=== 欢迎使用 yuque-sync 新手配置向导 ===")
    print("全程自动发现语雀知识库与飞书空间，所有密钥仅存本地 .env.local (chmod 600)。\n")

    env_path = repo_root / ENV_FILE
    rules_path = repo_root / RULES_FILE
    existing_env = read_env_file(env_path)
    existing_rules: dict[str, Any] = {}
    if rules_path.is_file():
        try:
            existing_rules = json.loads(rules_path.read_text(encoding="utf-8"))
        except Exception:
            existing_rules = {}

    # 1. 选择同步目标
    print("[1/6] 请选择同步目标：")
    print("  1) 双端：飞书 Wiki + GitHub 纯静态博客（默认）")
    print("  2) 仅 GitHub 纯静态博客（最轻量，无需飞书应用和 Pandoc）")
    print("  3) 仅飞书 Wiki（无需 Node.js / VitePress）")
    t_choice = input("输入编号 [1]: ").strip() or "1"
    targets = {"1": "both", "2": "pages", "3": "feishu"}.get(t_choice, "both")
    use_feishu = targets in ("both", "feishu")
    use_pages = targets in ("both", "pages")
    print(f"已选择：{TARGET_LABELS[targets]}\n")

    # 2. 检测并按需安装依赖
    print("[2/6] 检查本地依赖...")
    missing_py = [mod for mod in ("httpx", "aiofiles", "cryptography", "PIL") if not _check_python_module(mod)]
    if missing_py:
        print(f"  检测到缺少 Python 包: {', '.join(missing_py)}")
        if _prompt_yes("  是否立即自动执行 pip3 install -r requirements.txt？", default=True):
            rc = subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(repo_root / "requirements.txt")]).returncode
            if rc != 0:
                print("✗ pip 安装失败，请手动执行 pip3 install -r requirements.txt 后重试。")
                return 1
    else:
        print("  ✓ Python 依赖已就绪")

    if use_pages:
        if not shutil.which("node"):
            print("  ✗ 未检测到 Node.js（构建静态博客需要 Node 20+），请先安装后重试。")
            return 1
        if not (repo_root / "site" / "node_modules" / "vitepress").exists():
            if _prompt_yes("  是否立即自动执行 (cd site && npm install)？", default=True):
                rc = subprocess.run(["npm", "install"], cwd=str(repo_root / "site")).returncode
                if rc != 0:
                    print("✗ npm install 失败，请手动执行 (cd site && npm install) 后重试。")
                    return 1
        else:
            print("  ✓ VitePress 依赖已就绪")

    if use_feishu and not shutil.which("pandoc"):
        print("  ⚠ 未检测到 pandoc（含图文档导入飞书需要，macOS 可用 brew install pandoc）")

    # 3. 加密密钥（保留既有）
    token_key = existing_env.get("FEISHU_TOKEN_KEY", "")
    if _valid_fernet_key(token_key):
        print(f"\n[3/6] 复用现有加密密钥 FEISHU_TOKEN_KEY ({_mask(token_key)})")
    else:
        token_key = _generate_fernet_key()
        print("\n[3/6] 已自动生成本地加密密钥 FEISHU_TOKEN_KEY（用于加密 sync_state.enc）")

    # 4. 语雀 Cookie 与自动发现知识库
    print("\n[4/6] 连接语雀知识库...")
    yuque_token = normalize_yuque_cookie(existing_env.get("YUQUE_TOKEN", ""))
    yuque_books: list[dict[str, Any]] = []
    if yuque_token:
        try:
            yuque_books = _fetch_yuque_books(yuque_token)
            print(f"  ✓ 复用现有 Cookie 成功，发现 {len(yuque_books)} 个语雀知识库。")
        except Exception:
            print("  现有 Cookie 已失效，请重新粘贴。")
            yuque_token = ""

    while not yuque_books:
        print("  获取方式：浏览器登录 yuque.com → F12 → Application → Cookies → 复制 _yuque_session")
        raw_ck = getpass.getpass("  请粘贴 _yuque_session（输入隐藏）: ")
        cand = normalize_yuque_cookie(raw_ck)
        if not cand:
            print("  不能为空，请重试。")
            continue
        try:
            yuque_books = _fetch_yuque_books(cand)
            yuque_token = cand
            print(f"  ✓ 连接成功！共发现 {len(yuque_books)} 个语雀知识库：")
        except Exception as exc:
            print(f"  ✗ 连接失败：{exc}，请重新检查 Cookie。")

    for idx, b in enumerate(yuque_books, 1):
        print(f"    {idx:2d}. {b['name']}（{b['docs_count']} 篇）")

    env_updates: dict[str, str] = {
        "SYNC_TARGETS": targets,
        "YUQUE_BOOK_URL": "auto",
        "YUQUE_TOKEN": yuque_token,
        "FEISHU_TOKEN_KEY": token_key,
    }

    rules_cfg = dict(existing_rules)
    rules_cfg.setdefault("feishu", {})
    rules_cfg.setdefault("github", {})
    rules_cfg.setdefault("guard", {"expected_docs_total": 0, "min_formal_ratio": 0.9, "max_root_items": 50})

    # 5. 飞书自动绑定（按需）
    if use_feishu:
        print("\n[5/6] 配置飞书 Wiki（自动发现空间并创建/复用「已归档」节点）...")
        sel_raw = input("  请选择要同步到飞书的知识库编号（如 1,2,3 或 all）[all]: ")
        f_indices = parse_selection(sel_raw, len(yuque_books), default_all=True)
        feishu_selected = [yuque_books[i] for i in f_indices]
        exclude_books = [b["name"] for i, b in enumerate(yuque_books) if i not in f_indices]
        rules_cfg["feishu"]["exclude_books"] = exclude_books

        default_app_id = existing_env.get("FEISHU_APP_ID", "")
        app_id = input(f"  FEISHU_APP_ID [{_mask(default_app_id) if default_app_id else '必填'}]: ").strip() or default_app_id
        default_secret = existing_env.get("FEISHU_APP_SECRET", "")
        raw_secret = getpass.getpass("  FEISHU_APP_SECRET（输入隐藏，回车保留现有）: ").strip()
        app_secret = raw_secret or default_secret

        env_updates["FEISHU_AUTH_MODE"] = "tenant"
        env_updates["FEISHU_APP_ID"] = app_id
        env_updates["FEISHU_APP_SECRET"] = app_secret

        f_token, _ = _get_feishu_tenant_token(app_id, app_secret)
        spaces = _list_feishu_spaces(f_token)
        print(f"  ✓ 飞书鉴权成功！已发现 {len(spaces)} 个已授权空间：")
        for i, sp in enumerate(spaces, 1):
            print(f"    {i:2d}. {sp.get('name')} ({sp.get('space_id')})")

        book_targets: dict[str, Any] = dict(rules_cfg["feishu"].get("book_targets") or {})
        for b in feishu_selected:
            bname = b["name"]
            if bname in book_targets and book_targets[bname].get("space_id"):
                print(f"    · {bname}: 保留现有绑定 ({book_targets[bname]['space_id']})")
                continue
            matched = match_feishu_space(bname, spaces)
            if not matched and spaces:
                pick = input(f"    未找到与「{bname}」同名的飞书空间，请输入对应空间编号（回车跳过）: ").strip()
                if pick.isdigit() and 1 <= int(pick) <= len(spaces):
                    matched = spaces[int(pick) - 1]
            if not matched:
                print(f"    ⚠ 跳过「{bname}」（稍后建好空间并授权给应用后，重跑 setup 即可补齐）")
                continue
            sid = str(matched["space_id"])
            roots = _list_space_root_nodes(f_token, sid)
            archive_tok = ""
            parent_tok = ""
            for n in roots:
                if str(n.get("title") or "").strip() == "已归档":
                    archive_tok = str(n.get("node_token") or "")
                elif not parent_tok:
                    parent_tok = str(n.get("node_token") or "")
            if not archive_tok and _prompt_yes(f"    空间「{matched.get('name')}」下尚无「已归档」节点，是否自动创建？", default=True):
                archive_tok = _create_archive_node(f_token, sid)
                print(f"    ✓ 已自动创建「已归档」节点 ({archive_tok})")
            book_targets[bname] = {
                "space_id": sid,
                "parent_node_token": parent_tok,
                "archive_node_token": archive_tok,
                "skip_book_root_folder": True,
            }
            print(f"    ✓ 已绑定「{bname}」→ 飞书空间「{matched.get('name')}」")

        rules_cfg["feishu"]["book_targets"] = book_targets
        rules_cfg["guard"]["expected_docs_total"] = sum(b["docs_count"] for b in feishu_selected if b["name"] in book_targets)
    else:
        print("\n[5/6] 当前模式未启用飞书，跳过飞书配置。")

    # 6. GitHub 博客仓（按需）
    if use_pages:
        print("\n[6/6] 配置 GitHub 纯静态博客仓库...")
        sel_raw = input("  请选择要公开到博客的知识库编号（如 1,2,3 或 all）[all]: ")
        p_indices = parse_selection(sel_raw, len(yuque_books), default_all=True)
        gh_cfg = rules_cfg["github"]
        gh_cfg["include_books"] = [yuque_books[i]["name"] for i in p_indices]
        gh_cfg.setdefault("book_only_year", {})
        gh_cfg.setdefault("book_only_titles", {})
        gh_cfg.setdefault("exclude_titles", [])
        gh_cfg.setdefault("exclude_title_contains", ["面试"])
        gh_cfg.setdefault("exclude_flagged", True)
        gh_cfg.setdefault("scrub_keywords", list(DEFAULT_SCRUB_KEYWORDS))
        gh_cfg.setdefault("block_yuque_links", True)
        gh_cfg.setdefault("sort_order", "created_desc")

        default_blog = existing_env.get("GITHUB_PAGES_REPO_DIR", str(repo_root.parent / "blog.github.io"))
        blog_input = input(f"  本地博客仓路径（或 GitHub 克隆地址）[{default_blog}]: ").strip() or default_blog
        if blog_input.startswith(("https://", "git@")):
            repo_name = blog_input.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
            dest = repo_root.parent / repo_name
            if not dest.exists():
                if _prompt_yes(f"  是否自动克隆到 {dest}？", default=True):
                    rc = subprocess.run(["git", "clone", blog_input, str(dest)]).returncode
                    if rc != 0:
                        print("✗ git clone 失败，请手动克隆后重跑 setup。")
                        return 1
            blog_input = str(dest)
        env_updates["GITHUB_PAGES_REPO_DIR"] = str(Path(blog_input).expanduser().resolve())
    else:
        print("\n[6/6] 当前模式未启用 GitHub 博客，跳过博客仓配置。")

    upsert_env_file(env_path, env_updates)
    rules_path.write_text(json.dumps(rules_cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("\n✓ 已写入 .env.local (chmod 600) 与 sync_rules.json！")

    if _prompt_yes("是否将全局快捷命令 sync-yuque 写入 shell 配置？", default=True):
        rc_path = _install_alias(repo_root)
        print(f"✓ 已写入 {rc_path}（新开终端或运行 source {rc_path} 生效）。")

    print("\n🎉 配置完成！下一步只需：")
    print("  1. ./yuque-sync doctor   # 一键体检确认全绿灯")
    print("  2. sync-yuque            # 启动首次同步（以后每次写完语雀敲这一句即可）")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="yuque-sync 新手向导、体检与 Cookie 工具")
    parser.add_argument("--repo-root", default=str(REPO_ROOT), help="工具仓库根目录")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup", help="交互式零手写配置向导")
    d = sub.add_parser("doctor", help="只读一键体检排错")
    d.add_argument("--offline", action="store_true", help="跳过联网检测")
    sub.add_parser("cookie", help="10 秒安全更新语雀 _yuque_session Cookie")
    args = parser.parse_args(argv)

    repo_root = Path(args.repo_root).resolve()
    try:
        if args.cmd == "setup":
            return run_setup(repo_root)
        if args.cmd == "doctor":
            return run_doctor(repo_root, offline=args.offline)
        if args.cmd == "cookie":
            return run_cookie_update(repo_root)
        return 2
    except KeyboardInterrupt:
        print("\n已取消。")
        return 130
    except Exception as exc:
        print(f"✗ 执行失败: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
