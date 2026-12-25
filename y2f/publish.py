"""GitHub Pages 发布：导出 Markdown → 静态站（文章页 + 时间逆序索引 + 年份归档）。

实践要点（语雀 → 个人主页实战）：
- 全文站内阅读，不留语雀回链；文内语雀自链改站内链或去链
- 图片走语雀 CDN + referrerpolicy="no-referrer"（带 github.io 来源会被防盗链 403）
- 公式 KaTeX CDN 渲染，导出公式坑先经 formula.fix_tex
- 脱敏断言：scrub_keywords 命中直接构建失败，不推送
- 敏感标记篇默认不上站（rules.github.exclude_flagged）
- 推送分批提交（单批 ~1.2MB），避免请求过大被拒
零第三方依赖：Markdown 转换是够用的子集实现。
"""
import html
import os
import re
import subprocess

from . import formula, rules as rules_mod

KATEX = "https://cdn.jsdelivr.net/npm/katex@0.16.11/dist"

CSS = """
:root{--ink:#2b2b2b;--muted:#8a8f94;--navy:#12264a;--accent:#c24e08;--green:#5f9e33;--line:#d9dde1}
*{box-sizing:border-box}body{margin:0;background:#2b2f34;color:var(--ink);
font-family:"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
font-size:16px;line-height:1.85}
a{color:#1c5fa8;text-decoration:none}a:hover{color:var(--accent);text-decoration:underline}
.wrap{max-width:900px;margin:0 auto;background:#fff;min-height:100vh;
box-shadow:0 0 34px rgba(0,0,0,.5);padding:28px 42px 40px}
.site-title{font-size:30px;color:var(--navy);margin:0 0 4px}
.site-sub{color:var(--muted);margin:0 0 24px}
h1.title{font-size:27px;color:var(--navy);line-height:1.4;margin:10px 0 6px}
.meta{font-size:13px;color:var(--muted);border-bottom:2px solid var(--navy);
padding-bottom:12px;margin:0 0 20px}
.article h2{font-size:21px;color:var(--navy);border-bottom:1px solid var(--line);
padding-bottom:4px;margin:1.5em 0 .6em}
.article h3{font-size:18px;color:#1d3a6e;margin:1.3em 0 .5em}
.article blockquote{margin:1em 0;padding:10px 16px;background:#f4f6f8;
border-left:4px solid var(--green);color:#444}
.article code{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:.88em;
background:#f2f3f5;padding:1px 5px;border-radius:3px;color:#b03a5b}
.article pre{background:#1d2126;color:#e8edf5;padding:14px 16px;border-radius:6px;
overflow-x:auto;line-height:1.6}
.article pre code{background:none;color:inherit;padding:0;font-size:13.5px}
.article img{max-width:100%;height:auto;display:block;margin:12px auto;
border:1px solid var(--line);border-radius:6px}
.tablewrap{overflow-x:auto;margin:1em 0}
.article table{border-collapse:collapse;min-width:60%;font-size:14px}
.article th,.article td{border:1px solid var(--line);padding:6px 10px;text-align:left}
.article th{background:#f4f6f8;color:var(--navy)}
.article mark{background:#fbf5cb;padding:0 2px}
.math-display{overflow-x:auto;padding:8px 0;text-align:center}
.post-row{display:flex;gap:14px;padding:7px 0;border-bottom:1px dashed var(--line)}
.post-row .date{color:var(--muted);font-size:13px;flex:0 0 92px}
.post-row .book{color:var(--muted);font-size:13px}
.year-h{font-size:20px;color:var(--navy);margin:28px 0 6px}
.pn{display:flex;justify-content:space-between;gap:16px;border-top:1px dashed #c9ced4;
margin-top:36px;padding-top:16px;font-size:14px;flex-wrap:wrap}
footer{color:var(--muted);font-size:13px;text-align:center;margin-top:40px}
@media(max-width:700px){.wrap{padding:18px 20px 30px}h1.title{font-size:23px}}
"""


class PublishError(Exception):
    pass


def _inline(s, linkmap):
    s = html.escape(s)
    s = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)\)",
               r'<img referrerpolicy="no-referrer" loading="lazy" alt="\1" src="\2"/>', s)
    def link(m):
        label, url = m.group(1), html.unescape(m.group(2))
        if "yuque.com" in url:
            target = linkmap.get(url.split("#")[0].rstrip("/").rsplit("/", 1)[-1])
            return f'<a href="{target}">{label}</a>' if target else label
        return f'<a href="{html.escape(url, quote=True)}">{label}</a>'
    s = re.sub(r"\[([^\]]*)\]\(([^)\s]+)\)", link, s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", s)
    return s


def md_to_html(text, linkmap=None):
    linkmap = linkmap or {}
    t = re.sub(r"^\s*#\s+[^\n]*\n", "", text, count=1)  # 首个 H1 是标题，页面已展示
    stash, maths = [], []
    def keep(m):
        stash.append(m.group(0))
        return f"\x00{len(stash) - 1}\x00"
    t = re.sub(r"```.*?```", keep, t, flags=re.S)
    t = re.sub(r"`[^`\n]+`", keep, t)
    def math_keep(tex, disp):
        maths.append((formula.fix_tex(tex.strip(), display=disp), disp))
        return f"\x01{len(maths) - 1}\x01"
    t = re.sub(r"\$\$(.+?)\$\$", lambda m: math_keep(m.group(1), True), t, flags=re.S)
    t = re.sub(r"(?<![\w$])\$([^$\n]{1,300}?)\$(?![\w$])",
               lambda m: math_keep(m.group(1), False), t)
    t = re.sub(r"\[([^\]]*)\]\((?:\./)?attachments/[^)]*\)", r"\1（附件未随站发布）", t)
    t = re.sub(r"!\[([^\]]*)\]\((?:\./)?attachments/[^)]*\)", "（图片附件未随站发布）", t)
    t = re.sub(r"<font[^>]*background-color:[^>]*>(.*?)</font>", r"<mark>\1</mark>",
               t, flags=re.S)
    t = re.sub(r"</?font[^>]*>", "", t)

    out, lines, i = [], t.split("\n"), 0
    while i < len(lines):
        line = lines[i]
        if "\x00" in line and line.strip().startswith("\x00"):
            code = stash[int(re.search(r"\x00(\d+)\x00", line).group(1))]
            body = re.sub(r"^```[^\n]*\n?|```$", "", code)
            out.append(f"<pre><code>{html.escape(body)}</code></pre>")
            i += 1
            continue
        m = re.match(r"^(#{1,6})\s+(.+)$", line)
        if m:
            lvl = min(len(m.group(1)) + 1, 6)
            out.append(f"<h{lvl}>{_inline(m.group(2).strip(), linkmap)}</h{lvl}>")
            i += 1
            continue
        if re.match(r"^\s*([-*_])(\s*\1){2,}\s*$", line):
            out.append("<hr/>"); i += 1; continue
        if line.lstrip().startswith(">"):
            buf = []
            while i < len(lines) and lines[i].lstrip().startswith(">"):
                buf.append(re.sub(r"^\s*>\s?", "", lines[i])); i += 1
            out.append(f"<blockquote>{_inline(' '.join(buf), linkmap)}</blockquote>")
            continue
        if re.match(r"^\s*[-*+]\s+", line) or re.match(r"^\s*\d+[.)]\s+", line):
            ordered = bool(re.match(r"^\s*\d+[.)]\s+", line))
            buf = []
            while i < len(lines) and (re.match(r"^\s*[-*+]\s+", lines[i])
                                      or re.match(r"^\s*\d+[.)]\s+", lines[i])):
                buf.append(re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", lines[i])); i += 1
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>" + "".join(
                f"<li>{_inline(x, linkmap)}</li>" for x in buf) + f"</{tag}>")
            continue
        if "|" in line and i + 1 < len(lines) and re.match(r"^\s*\|?[\s:|-]+\|?\s*$", lines[i + 1]):
            head = [c.strip() for c in line.strip().strip("|").split("|")]
            i += 2
            rows = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            th = "".join(f"<th>{_inline(c, linkmap)}</th>" for c in head)
            trs = "".join("<tr>" + "".join(f"<td>{_inline(c, linkmap)}</td>"
                                           for c in r) + "</tr>" for r in rows)
            out.append(f'<div class="tablewrap"><table><tr>{th}</tr>{trs}</table></div>')
            continue
        if line.strip():
            buf = [line.strip()]
            i += 1
            while i < len(lines) and lines[i].strip() and not re.match(
                    r"^(#{1,6}\s|>|```|\s*[-*+]\s|\s*\d+[.)]\s)", lines[i]):
                buf.append(lines[i].strip()); i += 1
            out.append(f"<p>{_inline(' '.join(buf), linkmap)}</p>")
            continue
        i += 1
    body = "\n".join(out)
    body = re.sub(r"\x00(\d+)\x00",
                  lambda m: f"<code>{html.escape(stash[int(m.group(1))].strip('`'))}</code>",
                  body)
    def math_out(m):
        tex, disp = maths[int(m.group(1))]
        tex = html.escape(tex)
        return (f'<div class="math-display">\\[{tex}\\]</div>' if disp
                else f'<span class="math-inline">\\({tex}\\)</span>')
    return re.sub(r"\x01(\d+)\x01", math_out, body)


def _page(title, body, site_title):
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<link rel="icon" href="data:,"/><title>{html.escape(title)} · {html.escape(site_title)}</title>
<link rel="stylesheet" href="{KATEX}/katex.min.css"/>
<style>{CSS}</style></head><body><div class="wrap">
{body}
<footer>{html.escape(site_title)}</footer></div>
<script src="{KATEX}/katex.min.js"></script>
<script src="{KATEX}/contrib/auto-render.min.js"></script>
<script>renderMathInElement(document.body,{{delimiters:[
{{left:"\\\\[",right:"\\\\]",display:true}},
{{left:"\\\\(",right:"\\\\)",display:false}}],throwOnError:false}});</script>
</body></html>
"""


def build_site(cfg, docs, out_dir):
    """docs: rules.apply_rules 后的 included 清单。返回 (文章数, 文件列表)。
    scrub 断言命中抛 PublishError 且不写半成品索引。"""
    gh = cfg.github
    scrub = cfg.rules("github").scrub_keywords
    dated = sorted([d for d in docs if d.get("date")],
                   key=lambda d: d["date"], reverse=True)
    undated = [d for d in docs if not d.get("date")]
    ordered = dated + undated  # 时间逆序，无日期排最后
    for d in ordered:
        d["url"] = f"posts/{d['book']}/{(d.get('slug') or _hash(d['title']))}.html"
    linkmap = {d["slug"]: "../" + d["url"].split("/", 1)[1]
               for d in ordered if d.get("slug")}
    pages = {}
    for idx, d in enumerate(ordered):
        body_html = md_to_html(d["text"], linkmap)
        meta = " · ".join(x for x in [gh["author"], d.get("date") or "", d["book"]] if x)
        prev_d = ordered[idx - 1] if idx > 0 else None
        next_d = ordered[idx + 1] if idx + 1 < len(ordered) else None
        def pn(x, label):
            if not x:
                return "<span></span>"
            href = "../" + x["url"].split("/", 1)[1]
            return f'<span>{label}：<a href="{href}">{html.escape(x["title"])}</a></span>'
        body = (f'<p><a href="../../index.html">← 返回首页</a></p>'
                f'<h1 class="title">{html.escape(d["title"])}</h1>'
                f'<p class="meta">{html.escape(meta)}</p>'
                f'<article class="article">{body_html}</article>'
                f'<nav class="pn">{pn(prev_d, "← 上一篇")}{pn(next_d, "下一篇 →")}</nav>')
        pages[d["url"]] = _page(d["title"], body, gh["site_title"])
    # 索引：全部时间逆序 + 年份归档分组
    rows = []
    cur_year = None
    for d in ordered:
        year = (d.get("date") or "未注明日期")[:4]
        if year != cur_year:
            rows.append(f'<h2 class="year-h">{html.escape(year)}</h2>')
            cur_year = year
        rows.append(
            f'<div class="post-row"><span class="date">{html.escape(d.get("date") or "")}</span>'
            f'<span><a href="{d["url"]}">{html.escape(d["title"])}</a> '
            f'<span class="book">{html.escape(d["book"])}</span></span></div>')
    index_body = (f'<h1 class="site-title">{html.escape(gh["site_title"])}</h1>'
                  f'<p class="site-sub">共 {len(ordered)} 篇 · 按时间逆序</p>'
                  + "\n".join(rows))
    pages["index.html"] = _page(gh["site_title"], index_body, gh["site_title"])
    pages[".nojekyll"] = ""
    for path, content in pages.items():
        for kw in scrub:
            if kw and kw in content:
                raise PublishError(
                    f"脱敏断言命中：{path} 含关键词「{kw}」，构建中止，未写出站点。"
                    "检查该篇是否应排除（rules.github）或调整 scrub_keywords。")
        if "yuque.com" in content:
            raise PublishError(f"{path} 残留语雀链接，构建中止（全文站内阅读不回链语雀）")
    for path, content in pages.items():
        full = os.path.join(out_dir, path)
        os.makedirs(os.path.dirname(full) or out_dir, exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(content)
    return len(ordered), sorted(pages)


def _hash(s):
    import hashlib
    return hashlib.md5(s.encode("utf-8")).hexdigest()[:12]


def chunk_files(files_with_sizes, chunk_bytes):
    """按累计字节分批，单文件超限也独占一批。"""
    chunks, cur, size = [], [], 0
    for path, sz in files_with_sizes:
        if cur and size + sz > chunk_bytes:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(path)
        size += sz
    if cur:
        chunks.append(cur)
    return chunks


def git_push_chunks(repo_dir, out_dir, files, message, chunk_bytes, runner=None):
    """把 out_dir 内容同步进 repo_dir 并分批提交推送。runner(cmd,cwd)->rc 可注入。
    返回批次数。调用方负责确认 repo_dir 是目标仓库且已配 remote/凭证。"""
    import shutil
    runner = runner or (lambda cmd, cwd: subprocess.run(cmd, cwd=cwd).returncode)
    sized = []
    for rel in files:
        src = os.path.join(out_dir, rel)
        dst = os.path.join(repo_dir, rel)
        os.makedirs(os.path.dirname(dst) or repo_dir, exist_ok=True)
        shutil.copy2(src, dst)
        sized.append((rel, os.path.getsize(src)))
    chunks = chunk_files(sized, chunk_bytes)
    for i, chunk in enumerate(chunks, 1):
        if runner(["git", "add", "--"] + chunk, repo_dir) != 0:
            raise PublishError(f"git add 失败（第 {i}/{len(chunks)} 批）")
        msg = message if len(chunks) == 1 else f"{message} ({i}/{len(chunks)})"
        rc = runner(["git", "commit", "-m", msg], repo_dir)
        if rc != 0:
            continue  # 无变更时 commit 返回非 0，跳过
        if runner(["git", "push"], repo_dir) != 0:
            raise PublishError(f"git push 失败（第 {i}/{len(chunks)} 批），"
                               "已提交的批次保留，修好凭证/网络后重跑")
    return len(chunks)
