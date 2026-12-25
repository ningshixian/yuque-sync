"""同步规则层：同一数据源、不同目标、不同口径。

规则来自真实实践（语雀 → GitHub 主页公开子集 / 飞书私有镜像）：
- 整库进 / 按年挑 / 标题排除 / 精确标题排除
- 敏感扫描标记：命中不直接删，产出 flagged 清单供人拍板；
  GitHub 发布默认排除标记篇，飞书导入由 config flag 决定
"""
import os
import re

# 敏感扫描：(类别, 正则)。只标记不删除，证据片段截断展示。
SENSITIVE_PATTERNS = [
    ("手机号", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
    ("邮箱", re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")),
    ("身份证号", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")),
    ("求职备考", re.compile(r"求职|离职|备考|面试经验|面经|投递简历|跳槽")),
    ("代理/VPN", re.compile(r"科学上网|梯子|翻墙|Clash|Proxifier|VPN\s*配置|代理配置", re.I)),
    ("内网飞书链接", re.compile(r"https?://[\w.-]*\.feishu\.cn/\S+")),
    ("疑似凭据", re.compile(
        r"(api[_-]?key|secret|password|passwd|token)\s*[:=]\s*['\"]?[\w\-]{16,}", re.I)),
    ("家庭住址", re.compile(r"(住址|家庭地址|收货地址)\s*[:：]")),
]


class Rules:
    """单目标规则。raw 为 config.rules.<target> 字典。"""

    def __init__(self, raw=None):
        raw = raw or {}
        self.include_books = raw.get("include_books", "all")  # "all" | [slug...]
        self.exclude_books = list(raw.get("exclude_books") or [])
        # {slug: {"only_year": 2026} 或 {"since_year": 2025}}
        self.book_years = raw.get("book_years") or {}
        self.exclude_title_contains = list(raw.get("exclude_title_contains") or [])
        self.exclude_titles = list(raw.get("exclude_titles") or [])
        self.include_titles = list(raw.get("include_titles") or [])  # 白名单例外
        self.exclude_flagged = bool(raw.get("exclude_flagged", True))
        self.scrub_keywords = list(raw.get("scrub_keywords") or [])

    def book_included(self, slug):
        if slug in self.exclude_books:
            return False
        if self.include_books == "all":
            return True
        return slug in (self.include_books or [])

    def doc_included(self, book_slug, title, date=None):
        """date: 'YYYY-MM-DD' 或 None。无日期时年份过滤不拦（宁可多不可误删，
        无日期篇目会在清单里单独标注）。"""
        if title in self.include_titles:
            return True
        if not self.book_included(book_slug):
            return False
        if title in self.exclude_titles:
            return False
        if any(k and k in title for k in self.exclude_title_contains):
            return False
        yf = self.book_years.get(book_slug) or {}
        if date and yf:
            year = int(date[:4])
            if "only_year" in yf and year != int(yf["only_year"]):
                return False
            if "since_year" in yf and year < int(yf["since_year"]):
                return False
        return True


def sensitive_scan(title, text):
    """返回 [(类别, 证据片段)]，无命中返回 []。代码块内示例凭据也会命中，
    这是故意的：标记供人拍板，不自动删除。"""
    hits = []
    for cat, pat in SENSITIVE_PATTERNS:
        m = pat.search(text or "")
        if m:
            s = max(0, m.start() - 20)
            hits.append((cat, (text[s:m.end() + 20]).replace("\n", " ")[:80]))
    return hits


_SLUG_SUFFIX = re.compile(r"_([A-Za-z0-9_-]{6,})$")


def doc_title_and_slug(path, text):
    """yuque-dl 命名 title_slug.md / 父文档为目录/index.md。
    标题优先取首个 H1，其次文件名去 slug 后缀。"""
    m = re.search(r"^#\s+(.+)$", text or "", re.M)
    title = re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else ""
    base = os.path.basename(path)
    stem = base[:-3] if base.endswith(".md") else base
    slug = None
    if stem == "index":
        parent = os.path.basename(os.path.dirname(path))
        mm = _SLUG_SUFFIX.search(parent)
        if mm:
            slug, stem = mm.group(1), parent[:mm.start()]
    else:
        mm = _SLUG_SUFFIX.search(stem)
        if mm:
            slug, stem = mm.group(1), stem[:mm.start()]
    return (title or stem), slug


def scan_export_books(export_dir, books, dates_by_slug=None):
    """扫描导出目录，返回文档清单：
    [{book, title, slug, date, path, text}]，跳过 attachments/ 与根目录 toc。"""
    dates_by_slug = dates_by_slug or {}
    docs = []
    for b in books:
        slug = b["slug"] if isinstance(b, dict) else b
        root = os.path.join(export_dir, slug)
        if not os.path.isdir(root):
            continue
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d != "attachments"]
            for fn in sorted(files):
                if not fn.endswith(".md"):
                    continue
                path = os.path.join(dirpath, fn)
                if fn == "index.md" and os.path.abspath(dirpath) == os.path.abspath(root):
                    continue  # 库根 index.md 是 yuque-dl 生成的目录页，不是文档
                text = open(path, encoding="utf-8", errors="replace").read()
                title, dslug = doc_title_and_slug(path, text)
                docs.append({"book": slug, "title": title, "slug": dslug,
                             "date": dates_by_slug.get(dslug), "path": path,
                             "text": text})
    return docs


def apply_rules(docs, rules):
    """返回 (included, excluded, flagged)。
    flagged = 通过规则但敏感扫描命中的篇目（带 hits）。"""
    included, excluded, flagged = [], [], []
    for d in docs:
        if not rules.doc_included(d["book"], d["title"], d.get("date")):
            excluded.append(d)
            continue
        hits = sensitive_scan(d["title"], d["text"])
        if hits:
            d = dict(d, hits=hits)
            flagged.append(d)
            if rules.exclude_flagged:
                continue
        included.append(d)
    return included, excluded, flagged


def flagged_manifest(flagged):
    return [{"book": d["book"], "title": d["title"], "slug": d.get("slug"),
             "date": d.get("date"),
             "hits": [{"category": c, "evidence": e} for c, e in d["hits"]]}
            for d in flagged]
