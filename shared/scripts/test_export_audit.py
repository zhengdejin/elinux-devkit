#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""export_audit.py 单元测试（含 fail-closed 负例）"""
import io
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import export_audit  # noqa: E402


class TestExportAudit(unittest.TestCase):
    def test_clean_markdown_no_known_findings(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "clean.md")
            with open(p, "w", encoding="utf-8") as f:
                f.write("# 正常报告\n\n仅包含通用技术结论与脱敏占位符 `192.0.2.x`，不写真实内网 IP。\n")
            rep = export_audit.run_audit([p])
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["summary"]["HIGH"], 0)
            self.assertEqual(rep["summary"]["WARN"], 0)
            self.assertEqual(rep["method"], "pattern-audit-not-proof")

    def test_detects_ip_email_snippet_and_patent(self):
        with tempfile.TemporaryDirectory() as d:
            html = os.path.join(d, "report.html")
            with open(html, "w", encoding="utf-8") as f:
                f.write('<div class="snippet"><pre>192.168.1.50 dev@gmail.com</pre></div><p>技术交底书：一种驱动优化方法</p>')
            manifest = os.path.join(d, "manifest.md")
            rc = export_audit.main([d, "--manifest", manifest])
            self.assertEqual(rc, 1)
            with open(manifest, "r", encoding="utf-8") as f:
                md = f.read()
            for rule in ("ip_address", "email_address", "embedded_source", "patent_content"):
                self.assertIn(rule, md)
            self.assertNotIn(d, md)  # 清单标题不含绝对路径
            self.assertNotIn("已通过", md)

    def test_corporate_email_and_token_are_not_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "internal.md")
            with open(p, "w", encoding="utf-8") as f:
                f.write("联系人 alice@contoso.com，内部令牌 sk_live_AUDIT_ONLY_1234567890")
            rep = export_audit.run_audit([p])
            rules = {x["rule"] for f in rep["files"] for x in f["findings"]}
            self.assertIn("email_address", rules)
            self.assertIn("secret_material", rules)
            self.assertTrue(rep["needs_review"])

    def test_office_zip_and_fake_office_are_not_silently_passed(self):
        with tempfile.TemporaryDirectory() as d:
            real = os.path.join(d, "disclosure.docx")
            with zipfile.ZipFile(real, "w") as z:
                z.writestr("word/document.xml", "<w:document><w:body><w:p><w:r><w:t>技术交底书 192.168.1.50</w:t></w:r></w:p></w:body></w:document>")
            rep = export_audit.run_audit([real])
            self.assertTrue(rep["files"][0]["scanned"])
            rules = {x["rule"] for x in rep["files"][0]["findings"]}
            self.assertIn("patent_content", rules)
            self.assertIn("ip_address", rules)

            fake = os.path.join(d, "fake.docx")
            with open(fake, "w", encoding="utf-8") as f:
                f.write("not a zip 10.1.2.3")
            rep2 = export_audit.run_audit([fake])
            self.assertFalse(rep2["ok"])
            self.assertEqual(rep2["files"][0]["findings"][0]["rule"], "unscanned_content")

    def test_utf16_single_quote_snippet_and_local_path(self):
        with tempfile.TemporaryDirectory() as d:
            utf16 = os.path.join(d, "win.log")
            with open(utf16, "w", encoding="utf-16") as f:
                f.write("192.168.1.50 dev@gmail.com")
            rep = export_audit.run_audit([utf16])
            self.assertIn("ip_address", {x["rule"] for x in rep["files"][0]["findings"]})
            self.assertTrue(rep["files"][0]["scanned"])

            html = os.path.join(d, "single.html")
            with open(html, "w", encoding="utf-8") as f:
                f.write("<div class='snippet'>company secret</div>")
            self.assertIn("embedded_source", {x["rule"] for x in export_audit.run_audit([html])["files"][0]["findings"]})

            path_md = os.path.join(d, "paths.md")
            with open(path_md, "w", encoding="utf-8") as f:
                f.write("日志在 C:\\Users\\alice\\secret\\board.log")
            rep3 = export_audit.run_audit([path_md])
            self.assertIn("local_path", {x["rule"] for x in rep3["files"][0]["findings"]})
            self.assertTrue(rep3["needs_review"])

    def test_unknown_binary_requires_review(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "board.bin")
            with open(p, "wb") as f:
                f.write(b"\x00\x01\x02\x03\xff\xfe\x00\x10")
            rep = export_audit.run_audit([p])
            self.assertFalse(rep["ok"])
            self.assertIn("unscanned_content", {x["rule"] for x in rep["files"][0]["findings"]})

    def test_patent_mode_config_mention_not_high(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "doc.html")
            with open(p, "w", encoding="utf-8") as f:
                f.write("<p>配置项 confidentiality.patent_mode 默认为 strict。</p>")
            rep = export_audit.run_audit([p])
            self.assertEqual(rep["summary"]["HIGH"], 0)


if __name__ == "__main__":
    unittest.main()
