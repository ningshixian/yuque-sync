"""yuque-sync 新手向导 / 一键体检 / Cookie 工具单元测试（零联网）。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sync_v3"))

import onboarding


class OnboardingHelpersTest(unittest.TestCase):
    def test_normalize_yuque_cookie(self):
        self.assertEqual(onboarding.normalize_yuque_cookie("  abc123  "), "abc123")
        self.assertEqual(onboarding.normalize_yuque_cookie("_yuque_session=xyz789; foo=bar"), "xyz789")
        self.assertEqual(onboarding.normalize_yuque_cookie("Cookie: a=1; _yuque_session=tok_999; b=2"), "tok_999")
        self.assertEqual(onboarding.normalize_yuque_cookie(""), "")

    def test_parse_selection(self):
        self.assertEqual(onboarding.parse_selection("", 5, default_all=True), [0, 1, 2, 3, 4])
        self.assertEqual(onboarding.parse_selection("all", 4), [0, 1, 2, 3])
        self.assertEqual(onboarding.parse_selection("none", 4), [])
        self.assertEqual(onboarding.parse_selection("3, 1, 2-4, 99", 5), [0, 1, 2, 3])
        self.assertEqual(onboarding.parse_selection("4-2", 5), [1, 2, 3])

    def test_upsert_env_file_preserves_comments_and_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / ".env.local"
            p.write_text('# comment\nFEISHU_TOKEN_KEY="keep_me"\nYUQUE_TOKEN="old"\n', encoding="utf-8")
            onboarding.upsert_env_file(p, {"YUQUE_TOKEN": "new_tok", "SYNC_TARGETS": "pages"})
            data = onboarding.read_env_file(p)
            self.assertEqual(data["FEISHU_TOKEN_KEY"], "keep_me")
            self.assertEqual(data["YUQUE_TOKEN"], "new_tok")
            self.assertEqual(data["SYNC_TARGETS"], "pages")
            self.assertIn("# comment", p.read_text(encoding="utf-8"))
            self.assertEqual(oct(p.stat().st_mode & 0o777), "0o600")

    def test_match_feishu_space(self):
        spaces = [
            {"name": "LLM", "space_id": "1"},
            {"name": "AI Infra", "space_id": "2"},
        ]
        self.assertEqual(onboarding.match_feishu_space("LLM", spaces)["space_id"], "1")
        self.assertEqual(onboarding.match_feishu_space("aiinfra", spaces)["space_id"], "2")
        self.assertIsNone(onboarding.match_feishu_space("未知库", spaces))


class DoctorTest(unittest.TestCase):
    def test_doctor_reports_missing_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = []
            rc = onboarding.run_doctor(Path(tmp), print_fn=out.append, offline=True)
            joined = "\n".join(out)
            self.assertEqual(rc, 1)
            self.assertIn("缺少 .env.local", joined)
            self.assertIn("缺少 sync_rules.json", joined)
            self.assertIn("缺少 YUQUE_TOKEN", joined)

    def test_cookie_update_does_not_overwrite_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / ".env.local"
            onboarding.upsert_env_file(p, {"YUQUE_TOKEN": "old_good"})
            out = []
            with mock.patch.object(onboarding, "_fetch_yuque_books", side_effect=RuntimeError("HTTP 401")):
                rc = onboarding.run_cookie_update(
                    Path(tmp),
                    getpass_fn=lambda _: "bad_cookie",
                    print_fn=out.append,
                )
            self.assertEqual(rc, 1)
            self.assertEqual(onboarding.read_env_file(p)["YUQUE_TOKEN"], "old_good")

    def test_check_enc_state_reads_toc_snapshot(self):
        from cryptography.fernet import Fernet

        with tempfile.TemporaryDirectory() as tmp:
            key = Fernet.generate_key().decode("utf-8")
            enc_path = Path(tmp) / "sync_state.enc"
            payload = {
                "docs": {"a": {}, "b": {}},
                "__toc_snapshot__": {
                    "entries": [
                        {"node_kind": "doc"},
                        {"node_kind": "folder"},
                        {"node_kind": "doc"},
                    ]
                },
            }
            enc_path.write_bytes(Fernet(key.encode("utf-8")).encrypt(json.dumps(payload).encode("utf-8")))
            ok, msg = onboarding._check_enc_state(enc_path, key)
            self.assertTrue(ok)
            self.assertIn("已跟踪飞书记录 2 篇", msg)
            self.assertIn("TOC 快照 2 篇", msg)


if __name__ == "__main__":
    unittest.main()
