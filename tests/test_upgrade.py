"""升级 B 测试：yuque-dl 后端 / inventory / 规则 / 敏感扫描 / 公式 / 发布。零联网。"""
import json
import os
import tempfile
import unittest

from y2f import formula, publish, rules as rules_mod, yuque
from y2f.config import Config


def make_cfg(tmp, extra=None):
    raw = {"feishu": {"app_id": "cli_x"},
           "books": [{"slug": "llm", "yuque_url": "https://www.yuque.com/u/llm",
                      "wiki_root_token": "tok1", "expected_docs": 2}],
           "paths": {"export_dir": os.path.join(tmp, "export"),
                     "processed_dir": os.path.join(tmp, "processed"),
                     "state_dir": os.path.join(tmp, "state")}}
    raw.update(extra or {})
    return Config(raw, base_dir=tmp)


def write_doc(root, book, name, text):
    path = os.path.join(root, book, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


class FormulaFixTest(unittest.TestCase):
    def test_escaped_brackets(self):
        self.assertEqual(formula.fix_tex(r"\left\[ x \right\]"), r"\left[ x \right]")

    def test_color_to_textcolor(self):
        self.assertEqual(formula.fix_tex(r"\color{red}{x}"), r"\textcolor{red}{x}")

    def test_inline_tag_removed_display_kept(self):
        self.assertEqual(formula.fix_tex(r"a=b \tag{1}"), "a=b ")
        self.assertIn(r"\tag{1}", formula.fix_tex(r"a=b \tag{1}", display=True))

    def test_label_removed(self):
        self.assertEqual(formula.fix_tex(r"x \label{eq:1}"), "x ")


class YuqueDlTest(unittest.TestCase):
    def test_cmd_construction_and_redaction(self):
        cmd = yuque.build_yuque_dl_cmd(["npx", "-y", "yuque-dl"],
                                       "https://www.yuque.com/u/llm",
                                       "/tmp/out", "SECRETCOOKIE")
        self.assertIn("--ignoreImg", cmd)
        self.assertIn("--hideFooter", cmd)
        shown = yuque.redact(" ".join(cmd), "SECRETCOOKIE")
        self.assertNotIn("SECRETCOOKIE", shown)
        self.assertIn("<yuque_cookie>", shown)

    def test_cookie_from_env_and_missing(self):
        self.assertEqual(yuque.get_cookie(env={"YUQUE_SESSION": " abc "}), "abc")
        with self.assertRaises(yuque.YuqueError):
            yuque.get_cookie(env={}, prompt=False)

    def test_normalize_flattens_book_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = os.path.join(tmp, "llm")
            write_doc(book, "LLM库", "index.md", "# 目录")
            write_doc(book, "LLM库", "文章_abc12345.md", "# 文章\n正文")
            write_doc(book, "LLM库/父文档_def67890", "index.md", "# 父文档\n正文")
            n = yuque.normalize_yuque_dl_output(book)
            self.assertEqual(n, 3)
            self.assertTrue(os.path.exists(os.path.join(book, "文章_abc12345.md")))
            self.assertTrue(os.path.exists(
                os.path.join(book, "父文档_def67890", "index.md")))

    def test_export_runner_mock_no_token_in_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(tmp, {"export_backend": "yuque-dl",
                                 "yuque_dl_cmd": "yuque-dl"})
            def runner(cmd):
                out = cmd[cmd.index("-d") + 1]
                write_doc(out, "LLM库", "文章_abc12345.md", "# 文章\n正文")
                return 0
            results, failed = yuque.run_yuque_dl_export(cfg, "SECRETCOOKIE",
                                                        runner=runner)
            self.assertEqual(failed, [])
            self.assertEqual(results["llm"], 0)


class InventoryTest(unittest.TestCase):
    def fake_opener(self, url, headers):
        self.assertIn("_yuque_session=tok", headers["Cookie"])
        if url.endswith("/api/books"):
            return json.dumps({"data": [
                {"id": 1, "slug": "llm", "name": "LLM", "items_count": 2},
                {"id": 2, "slug": "life", "name": "日常", "items_count": 9}]})
        if "/books/1/docs" in url:
            return json.dumps({"data": [
                {"slug": "aaa111", "title": "甲", "created_at": "2026-01-02T00:00:00"},
                {"slug": "bbb222", "title": "乙", "created_at": "2025-03-04T00:00:00"}]})
        if "/recycles" in url:
            return json.dumps({"data": [
                {"slug": "gone99", "title": "已删", "deleted_at": "2026-12-01"}]})
        raise AssertionError(url)

    def test_inventory_parsing_and_dates(self):
        client = yuque.YuqueClient("tok", opener=self.fake_opener)
        cfg_books = [{"slug": "llm", "yuque_url": "https://www.yuque.com/u/llm",
                      "expected_docs": 5}]
        result = yuque.inventory(client, cfg_books)
        self.assertEqual(len(result["books"]), 2)
        self.assertEqual(result["dates_by_slug"]["aaa111"], "2026-01-02")
        self.assertTrue(any("expected_docs=5" in w for w in result["warnings"]))

    def test_detect_deleted(self):
        client = yuque.YuqueClient("tok", opener=self.fake_opener)
        gone = yuque.detect_deleted(["aaa111", "gone99", "lost00"],
                                    client.list_docs(1), client.list_recycles(1))
        by_slug = {g["slug"]: g for g in gone}
        self.assertTrue(by_slug["gone99"]["in_recycle"])
        self.assertFalse(by_slug["lost00"]["in_recycle"])


class RulesTest(unittest.TestCase):
    def test_book_and_year_and_title_filters(self):
        r = rules_mod.Rules({
            "include_books": ["llm", "text"],
            "book_years": {"text": {"only_year": 2026}},
            "exclude_title_contains": ["面试"],
            "exclude_titles": ["QA 手册"],
            "include_titles": ["终端工具"]})
        self.assertTrue(r.doc_included("llm", "GRPO", "2025-01-01"))
        self.assertFalse(r.doc_included("life", "随笔", "2026-01-01"))
        self.assertFalse(r.doc_included("text", "旧文", "2025-06-01"))
        self.assertTrue(r.doc_included("text", "新文", "2026-06-01"))
        self.assertTrue(r.doc_included("text", "无日期", None))
        self.assertFalse(r.doc_included("llm", "面试八股", "2026-01-01"))
        self.assertFalse(r.doc_included("llm", "QA 手册", "2026-01-01"))
        self.assertTrue(r.doc_included("tech", "终端工具", "2026-01-01"))

    def test_exclude_books_all_mode(self):
        r = rules_mod.Rules({"exclude_books": ["life", "job"]})
        self.assertTrue(r.book_included("llm"))
        self.assertFalse(r.book_included("job"))

    def test_sensitive_scan(self):
        hits = rules_mod.sensitive_scan(
            "x", "联系我 13800138000，见 https://x.feishu.cn/docx/abc，"
                 "api_key = 'abcdef1234567890xyz'")
        cats = {c for c, _ in hits}
        self.assertIn("手机号", cats)
        self.assertIn("内网飞书链接", cats)
        self.assertIn("疑似凭据", cats)
        self.assertEqual(rules_mod.sensitive_scan("x", "普通技术正文"), [])

    def test_apply_rules_flagged_excluded_by_default(self):
        docs = [{"book": "llm", "title": "好文", "slug": "a1", "date": "2026-01-01",
                 "path": "p1", "text": "正文"},
                {"book": "llm", "title": "敏感", "slug": "a2", "date": "2026-01-02",
                 "path": "p2", "text": "我的手机号 13800138000"}]
        inc, exc, flagged = rules_mod.apply_rules(docs, rules_mod.Rules())
        self.assertEqual([d["title"] for d in inc], ["好文"])
        self.assertEqual([d["title"] for d in flagged], ["敏感"])
        inc2, _, _ = rules_mod.apply_rules(
            docs, rules_mod.Rules({"exclude_flagged": False}))
        self.assertEqual(len(inc2), 2)


class PublishTest(unittest.TestCase):
    def _docs(self, tmp):
        write_doc(os.path.join(tmp, "export"), "llm", "旧文_old11111.md",
                  "# 旧文\n公式 $\\left\\[ x \\right\\]$ 与图 ![](https://cdn.nlark.com/a.png)\n"
                  "语雀自链 [新文](https://www.yuque.com/u/llm/new22222)")
        write_doc(os.path.join(tmp, "export"), "llm", "新文_new22222.md",
                  "# 新文\n```python\nprint(1)\n```\n| a | b |\n|---|---|\n| 1 | 2 |")
        return rules_mod.scan_export_books(
            os.path.join(tmp, "export"), [{"slug": "llm"}],
            {"old11111": "2024-01-01", "new22222": "2026-06-01"})

    def test_build_site_order_and_no_yuque_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(tmp, {"github": {"site_title": "我的笔记",
                                            "author": "ning"}})
            docs = self._docs(tmp)
            out = os.path.join(tmp, "site")
            n, files = publish.build_site(cfg, docs, out)
            self.assertEqual(n, 2)
            index = open(os.path.join(out, "index.html"), encoding="utf-8").read()
            self.assertLess(index.index("新文"), index.index("旧文"))  # 时间逆序
            self.assertIn("2026", index)
            old = open(os.path.join(out, "posts/llm/old11111.html"),
                       encoding="utf-8").read()
            self.assertNotIn("yuque.com", old)
            self.assertIn('referrerpolicy="no-referrer"', old)
            self.assertIn(r"\left[ x \right]", old)
            self.assertIn("katex", old)
            new = open(os.path.join(out, "posts/llm/new22222.html"),
                       encoding="utf-8").read()
            self.assertIn("<pre><code>", new)
            self.assertIn("<table>", new)

    def test_scrub_assertion_fails_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(tmp, {"rules": {"github": {
                "scrub_keywords": ["求职近况"]}}})
            docs = [{"book": "llm", "title": "x", "slug": "s1",
                     "date": "2026-01-01", "path": "p",
                     "text": "# x\n求职近况更新"}]
            with self.assertRaises(publish.PublishError):
                publish.build_site(cfg, docs, os.path.join(tmp, "site"))

    def test_chunk_files(self):
        chunks = publish.chunk_files(
            [("a", 600), ("b", 600), ("c", 600), ("big", 5000)], 1200)
        self.assertEqual(chunks, [["a", "b"], ["c"], ["big"]])

    def test_git_push_chunks_mock(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, repo = os.path.join(tmp, "site"), os.path.join(tmp, "repo")
            os.makedirs(out); os.makedirs(repo)
            files = []
            for name in ("index.html", "a.html"):
                with open(os.path.join(out, name), "w") as f:
                    f.write("x" * 800)
                files.append(name)
            calls = []
            def runner(cmd, cwd):
                calls.append(cmd)
                return 0
            n = publish.git_push_chunks(repo, out, files, "sync", 1000,
                                        runner=runner)
            self.assertEqual(n, 2)
            self.assertEqual(sum(1 for c in calls if c[:2] == ["git", "push"]), 2)


class ConfigUpgradeTest(unittest.TestCase):
    def test_backend_validation_and_cookie_secret_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(tmp, {"export_backend": "bogus"})
            self.assertTrue(any("export_backend" in p for p in cfg.validate()))
            cfg2 = make_cfg(tmp, {"yuque_session": "abc123"})
            self.assertTrue(any("密钥" in p for p in cfg2.validate()))
            cfg3 = make_cfg(tmp, {"export_backend": "yuque-dl"})
            self.assertFalse(any("export_backend" in p for p in cfg3.validate()))

    def test_feishu_rules_default_include_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(tmp)
            self.assertFalse(cfg.rules("feishu").exclude_flagged)
            self.assertTrue(cfg.rules("github").exclude_flagged)


if __name__ == "__main__":
    unittest.main()
