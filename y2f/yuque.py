"""语雀侧：内部 API 盘点（只读）+ yuque-dl 导出后端。

凭据纪律：cookie 只从环境变量 YUQUE_SESSION 或终端隐藏输入读取，
永不写 config / 日志 / manifest；日志里出现的命令一律脱敏。
用完提醒登出重登轮换 cookie。官方 PAT 需语雀会员，故走 cookie。
"""
import getpass
import json
import os
import shutil
import subprocess
import urllib.request

API_BASE = "https://www.yuque.com/api"
COOKIE_ENV = "YUQUE_SESSION"
ROTATE_HINT = ("提醒：cookie 用完请退出语雀重新登录，旧 cookie 立即失效；"
               "不要把 cookie 发给任何人或写进文件。")


class YuqueError(Exception):
    pass


def get_cookie(env=None, prompt=True):
    env = os.environ if env is None else env
    tok = (env.get(COOKIE_ENV) or "").strip()
    if not tok and prompt:
        try:
            tok = getpass.getpass("语雀 _yuque_session cookie（不回显）: ").strip()
        except (EOFError, KeyboardInterrupt):
            tok = ""
    if not tok:
        raise YuqueError(
            f"没有语雀 cookie：设置环境变量 {COOKIE_ENV}（用 read -s 避免进 shell 历史）"
            "或在提示时粘贴。获取方法：浏览器登录语雀 → F12 → Application → "
            "Cookies → www.yuque.com → _yuque_session 的值。")
    return tok


def redact(text, token):
    return text.replace(token, "<yuque_cookie>") if token else text


class YuqueClient:
    """内部 API 只读客户端。opener 可注入，测试零联网。"""

    def __init__(self, cookie, opener=None, base=API_BASE):
        self.cookie = cookie
        self.base = base.rstrip("/")
        self._opener = opener or self._default_opener

    def _default_opener(self, url, headers):
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8")

    def _get(self, path):
        headers = {"Cookie": f"_yuque_session={self.cookie}",
                   "User-Agent": "Mozilla/5.0 yuque-to-feishu"}
        try:
            raw = self._opener(self.base + path, headers)
        except Exception as e:
            raise YuqueError(f"语雀 API 请求失败 {path}: {e}（cookie 可能已失效，"
                             "重新登录语雀后取新 cookie）")
        try:
            data = json.loads(raw)
        except ValueError:
            raise YuqueError(f"语雀 API 返回非 JSON {path}（cookie 失效或被风控）")
        return data.get("data", data) if isinstance(data, dict) else data

    def list_books(self):
        books = self._get("/books")
        return [{"id": b.get("id"), "slug": b.get("slug"), "name": b.get("name"),
                 "count": b.get("items_count") or b.get("docs_count") or 0}
                for b in books]

    def list_docs(self, book_id, page=20):
        docs, offset = [], 0
        while True:
            batch = self._get(f"/books/{book_id}/docs?limit={page}&offset={offset}")
            if not batch:
                break
            for d in batch:
                docs.append({"slug": d.get("slug"), "title": d.get("title"),
                             "created_at": (d.get("created_at") or "")[:10],
                             "updated_at": (d.get("updated_at") or "")[:10]})
            if len(batch) < page:
                break
            offset += page
        return docs

    def list_recycles(self, book_id):
        try:
            items = self._get(f"/books/{book_id}/recycles")
        except YuqueError:
            return []
        return [{"slug": d.get("slug"), "title": d.get("title"),
                 "deleted_at": (d.get("deleted_at") or d.get("updated_at") or "")[:10]}
                for d in (items or [])]


def inventory(client, configured_books=None):
    """盘点全部库 + 配置库的文档日期。返回 dict，可直接落 state/inventory.json
    （不含 cookie）。configured_books: config.books 列表（按 yuque_url 末段匹配 slug）。"""
    books = client.list_books()
    by_slug = {b["slug"]: b for b in books}
    result = {"books": books, "docs": {}, "dates_by_slug": {}, "warnings": []}
    for cb in configured_books or []:
        url = (cb.get("yuque_url") or "").rstrip("/")
        yslug = url.rsplit("/", 1)[-1] if url else cb.get("slug")
        book = by_slug.get(yslug)
        if not book:
            result["warnings"].append(
                f"{cb.get('slug')}: 语雀账号下找不到库 {yslug}（URL 写错或无权限）")
            continue
        docs = client.list_docs(book["id"])
        result["docs"][cb["slug"]] = docs
        for d in docs:
            if d["slug"] and d["created_at"]:
                result["dates_by_slug"][d["slug"]] = d["created_at"]
        exp = cb.get("expected_docs") or 0
        if exp and exp != len(docs):
            result["warnings"].append(
                f"{cb['slug']}: expected_docs={exp} 与语雀实际 {len(docs)} 篇不一致"
                "（隐藏文档不进列表接口，差额小可忽略；差额大请更新 config）")
        elif not exp:
            result["warnings"].append(
                f"{cb['slug']}: expected_docs 未填，语雀实际 {len(docs)} 篇，"
                "建议填上作为删除熔断基准")
    return result


def detect_deleted(prev_slugs, current_docs, recycles):
    """上次见过、本次消失的 slug：区分进回收站（已删除）与未知消失。"""
    current = {d["slug"] for d in current_docs}
    recycled = {r["slug"]: r for r in recycles}
    gone = [s for s in prev_slugs if s not in current]
    return [{"slug": s, "in_recycle": s in recycled,
             "title": (recycled.get(s) or {}).get("title"),
             "deleted_at": (recycled.get(s) or {}).get("deleted_at")} for s in gone]


# ---------------- yuque-dl 后端 ----------------

def find_yuque_dl(cfg_cmd=""):
    """返回命令前缀列表。优先 config 指定，其次 PATH 里的 yuque-dl，
    最后 npx yuque-dl。找不到返回 None。"""
    if cfg_cmd:
        return cfg_cmd.split()
    if shutil.which("yuque-dl"):
        return ["yuque-dl"]
    if shutil.which("npx"):
        return ["npx", "-y", "yuque-dl"]
    return None


def build_yuque_dl_cmd(prefix, book_url, out_dir, token,
                       ignore_img=True, hide_footer=True, ignore_attachments=False):
    cmd = list(prefix) + [book_url, "-t", token, "-d", out_dir]
    if ignore_img:
        cmd.append("--ignoreImg")
    if hide_footer:
        cmd.append("--hideFooter")
    if ignore_attachments:
        cmd.append("--ignoreAttachments")
    return cmd


def normalize_yuque_dl_output(book_dir):
    """yuque-dl -d <dir> 会在 dir 下再建一层以库名命名的目录；
    拍平一层，使布局与 wandao 导出一致（export_dir/<slug>/...）。
    父文档子目录 index.md 保留（那是文档本身），attachments/ 保留但
    后续阶段排除。返回拍平后的 md 计数。"""
    if not os.path.isdir(book_dir):
        return 0
    entries = [e for e in os.listdir(book_dir) if not e.startswith(".")]
    subdirs = [e for e in entries if os.path.isdir(os.path.join(book_dir, e))]
    top_md = [e for e in entries if e.endswith(".md")]
    if len(subdirs) == 1 and not top_md:
        inner = os.path.join(book_dir, subdirs[0])
        for e in os.listdir(inner):
            shutil.move(os.path.join(inner, e), os.path.join(book_dir, e))
        os.rmdir(inner)
    n = 0
    for dirpath, dirs, files in os.walk(book_dir):
        dirs[:] = [d for d in dirs if d != "attachments"]
        n += sum(1 for f in files if f.endswith(".md"))
    return n


def run_yuque_dl_export(cfg, token, runner=None):
    """逐库下载到 export_dir/<slug>。runner(cmd)->returncode 可注入测试。
    日志脱敏；返回 (results dict, failed list)。"""
    prefix = find_yuque_dl(getattr(cfg, "yuque_dl_cmd", ""))
    if not prefix:
        raise YuqueError(
            "未找到 yuque-dl / npx：先装 Node.js（https://nodejs.org），"
            "然后 npx -y yuque-dl --version 验证；或 npm i -g yuque-dl 后"
            "在 config.yuque_dl_cmd 指定命令。")
    runner = runner or (lambda cmd: subprocess.run(cmd).returncode)
    results = {}
    for b in cfg.books:
        out_dir = os.path.join(cfg.export_dir, b["slug"])
        os.makedirs(cfg.export_dir, exist_ok=True)
        cmd = build_yuque_dl_cmd(
            prefix, b.get("yuque_url", ""), out_dir, token,
            ignore_img=cfg.yuque_dl_ignore_img,
            hide_footer=cfg.yuque_dl_hide_footer)
        print(f"  {b['slug']}: {redact(' '.join(cmd), token)}", flush=True)
        rc = runner(cmd)
        if rc == 0:
            n = normalize_yuque_dl_output(out_dir)
            # 根 index.md 是目录页，不算文档
            if os.path.exists(os.path.join(out_dir, "index.md")):
                n -= 1
            print(f"  {b['slug']}: 下载完成，Markdown 文档 {n} 篇")
            exp = b.get("expected_docs") or 0
            if exp and n and abs(n - exp) > max(2, exp * 0.1):
                print(f"    ⚠ 与 expected_docs={exp} 差额较大（隐藏文档/父文档计数口径"
                      "可能不同），以 inventory 盘点为准核对")
            if n == 0:
                rc = 1
                print(f"  {b['slug']}: 退出码 0 但没有 Markdown，不记完成（cookie 失效？）")
        results[b["slug"]] = rc
    print(ROTATE_HINT)
    return results, [s for s, rc in results.items() if rc != 0]
