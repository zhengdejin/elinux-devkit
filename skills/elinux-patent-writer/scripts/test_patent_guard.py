#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""patent_guard.py 回归测试（审计 P1-14）。

运行（任意 cwd；不写入套件目录）：

    set PYTHONDONTWRITEBYTECODE=1
    set PYTHONPYCACHEPREFIX=%TEMP%\\eldk-pycache
    set ELDK_TEST_TMPDIR=%TEMP%\\eldk-patent-tests   # 可选：受限环境下改到可写目录
    python skills/elinux-patent-writer/scripts/test_patent_guard.py -v

覆盖：默认 strict 拒绝、strict 配置拒绝、既有文件不被改动、未授权时不创建
目录、授权后成功写入且打印绝对路径、非 strict 放行、配置从子目录向上发现、
引号/行尾注释、--config 不存在报错、空 stdin 拒绝、check 不落盘。
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

GUARD = Path(__file__).resolve().parent / "patent_guard.py"


class PatentGuardTests(unittest.TestCase):
    def setUp(self):
        self.env = os.environ.copy()
        self.env["PYTHONDONTWRITEBYTECODE"] = "1"
        self.env["PYTHONIOENCODING"] = "utf-8"
        self.env["PYTHONUTF8"] = "1"
        _base = Path(os.environ.get("ELDK_TEST_TMPDIR") or tempfile.gettempdir())
        _base.mkdir(parents=True, exist_ok=True)
        self.tmp = _base / ("eldk-patent-test-" + uuid.uuid4().hex[:10])
        self.tmp.mkdir()
        self.env["PYTHONPYCACHEPREFIX"] = str(self.tmp / "pycache")
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.project = self.tmp / "project"
        self.project.mkdir()

    def run_guard(self, *args, stdin=None, cwd=None):
        return subprocess.run(
            [sys.executable, str(GUARD), *map(str, args)],
            cwd=str(cwd or self.project), env=self.env, input=stdin,
            capture_output=True, text=True, encoding="utf-8", errors="replace")

    def write_config(self, text, name=".embedded-kit.yaml"):
        p = self.project / name
        p.write_text(text, encoding="utf-8")
        return p

    # ── 默认 strict ────────────────────────────────────────────
    def test_default_strict_refuses_check_without_creating_files(self):
        target = self.project / "eldk-output" / "patents" / "交底书.md"
        r = self.run_guard("check", "--target", target)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("拒绝落盘", r.stderr)
        self.assertIn("strict", r.stderr)
        self.assertIn(str(target.resolve()), r.stderr)
        self.assertFalse(target.exists())
        self.assertFalse((self.project / "eldk-output").exists())

    def test_default_strict_refuses_write_and_creates_no_dirs(self):
        target = self.project / "eldk-output" / "patents" / "交底书.md"
        r = self.run_guard("write", "--target", target, stdin="秘密技术方案正文")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("拒绝落盘", r.stderr)
        self.assertFalse(target.exists())
        self.assertFalse((self.project / "eldk-output").exists(),
                         "strict 拒绝时不得先 mkdir")

    def test_refused_write_does_not_modify_existing_file(self):
        target = self.project / "existing.md"
        target.write_text("旧内容", encoding="utf-8")
        r = self.run_guard("write", "--target", target, stdin="新的秘密内容")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(target.read_text(encoding="utf-8"), "旧内容")

    def test_strict_config_without_patent_mode_defaults_strict(self):
        self.write_config("project:\n  name: demo\n")
        r = self.run_guard("check", "--target", "out/x.md")
        self.assertEqual(r.returncode, 2)
        self.assertIn("strict", r.stderr)

    # ── strict + 用户明确授权 ─────────────────────────────────
    def test_strict_authorized_write_succeeds_and_prints_abs_path(self):
        self.write_config(
            "confidentiality:\n"
            "  patent_mode: strict   # 默认不落盘\n"
            "  redact_in_reports: [ip, serial_number, customer_name]\n"
            "\n"
            "project:\n"
            "  name: demo\n")
        target = self.project / "eldk-output" / "patents" / "交底书.md"
        content = "# 技术交底书\n\n正文含中文与 English。\n"

        r = self.run_guard("check", "--target", target)
        self.assertEqual(r.returncode, 2)
        self.assertFalse(target.exists())

        r = self.run_guard("write", "--target", target, "--authorized", stdin=content)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_text(encoding="utf-8"), content)
        self.assertIn(str(target.resolve()), r.stdout)
        self.assertIn("strict 授权落盘", r.stdout)

        r = self.run_guard("check", "--target", target, "--authorized")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("已确认用户授权", r.stdout)

    def test_quoted_strict_is_respected_and_config_found_from_nested_cwd(self):
        self.write_config(
            "confidentiality:\n"
            "  patent_mode: \"strict\"  # quoted value\n")
        nested = self.project / "a" / "b"
        nested.mkdir(parents=True)
        r = self.run_guard("check", "--target", "out/x.md", cwd=nested)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn(str((nested / "out" / "x.md").resolve()), r.stderr)

    def test_explicit_missing_config_is_an_error(self):
        r = self.run_guard("check", "--config", self.tmp / "no-such.yaml",
                           "--target", self.project / "x.md")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("不存在", r.stderr)

    # ── 非 strict：按用户指示 ─────────────────────────────────
    def test_relaxed_allows_without_authorized(self):
        self.write_config("confidentiality:\n  patent_mode: relaxed\n")
        target = self.project / "eldk-output" / "patents" / "a.md"
        r = self.run_guard("check", "--target", target)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("允许落盘", r.stdout)
        self.assertFalse(target.exists(), "check 不应写文件")

        r = self.run_guard("write", "--target", target, stdin="非 strict 模式正文")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(target.read_text(encoding="utf-8"), "非 strict 模式正文")

    def test_patent_mode_outside_confidentiality_block_is_ignored(self):
        self.write_config(
            "confidentiality:\n"
            "  patent_mode: relaxed\n"
            "patent:\n"
            "  patent_mode: strict\n")
        r = self.run_guard("check", "--target", "out/x.md")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    # ── 空输入 ───────────────────────────────────────────────
    def test_empty_stdin_is_rejected_without_writing(self):
        self.write_config("confidentiality:\n  patent_mode: strict\n")
        target = self.project / "empty.md"
        r = self.run_guard("write", "--target", target, "--authorized", stdin="")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("为空", r.stderr)
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
