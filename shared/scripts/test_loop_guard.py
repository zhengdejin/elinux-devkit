#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""loop_guard.py 单元测试"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import loop_guard  # noqa: E402


class TestLoopGuard(unittest.TestCase):
    def test_same_error_abort_early(self):
        with tempfile.TemporaryDirectory() as d:
            st = os.path.join(d, "loop.json")
            log1 = os.path.join(d, "e1.log")
            log2 = os.path.join(d, "e2.log")
            with open(log1, "w", encoding="utf-8") as f:
                f.write("[ 12.345] /tmp/check_driver.abc123 error: implicit declaration of function 'foo'\n")
            with open(log2, "w", encoding="utf-8") as f:
                f.write("[ 99.888] /tmp/check_driver.xyz999 error: implicit declaration of function 'foo'\n")

            rc1 = loop_guard.main([
                "record", "--state", st, "--stage", "driver_build", "--status", "fail",
                "--changes", "初版驱动生成", "--files", "foo.c",
                "--verify-cmd", "check_driver.sh", "--verify-exit", "1",
                "--log", log1, "--max-retries", "3", "--same-error-abort", "2",
            ])
            self.assertEqual(rc1, 0)  # CONTINUE

            rc2 = loop_guard.main([
                "record", "--state", st, "--stage", "driver_build", "--status", "fail",
                "--changes", "尝试调整头文件顺序", "--files", "foo.c",
                "--verify-cmd", "check_driver.sh", "--verify-exit", "1",
                "--log", log2, "--max-retries", "3", "--same-error-abort", "2",
            ])
            self.assertEqual(rc2, 3)  # ABORT_SAME_ERROR

    def test_max_retries_abort(self):
        with tempfile.TemporaryDirectory() as d:
            st = os.path.join(d, "loop.json")
            state = loop_guard.load_state(st)
            r1 = loop_guard.record_attempt(state, "w1_review", "fail", "err A", max_retries=2, same_error_abort=2)
            self.assertEqual(r1["action"], "CONTINUE")
            r2 = loop_guard.record_attempt(state, "w1_review", "fail", "err B", max_retries=2, same_error_abort=2)
            self.assertEqual(r2["action"], "ABORT_MAX_RETRIES")
            self.assertEqual(r2["exit_code"], 4)

    def test_records_changes_verify_and_exports_markdown_report(self):
        with tempfile.TemporaryDirectory() as d:
            st = os.path.join(d, "loop.json")
            md_out = os.path.join(d, "history.md")
            rc1 = loop_guard.main([
                "record", "--state", st, "--stage", "deck_overflow", "--status", "fail",
                "--changes", "初版 6 页报告", "--files", "report.md",
                "--verify-cmd", "md2deck.mjs report.md out.html", "--verify-exit", "1",
                "--verify-summary", "第 3 页溢出 120px",
                "--max-retries", "2", "--history-md", md_out,
            ])
            self.assertEqual(rc1, 0)

            rc2 = loop_guard.main([
                "record", "--state", st, "--stage", "deck_overflow", "--status", "pass",
                "--changes", "将第 3 页拆分为 3a/3b 两页", "--files", "report.md",
                "--verify-cmd", "md2deck.mjs report.md out.html", "--verify-exit", "0",
                "--verify-summary", "7 页全部通过 1920x1080 检测",
                "--max-retries", "2", "--history-md", md_out,
            ])
            self.assertEqual(rc2, 0)

            state = loop_guard.load_state(st)
            hist = state["stages"]["deck_overflow"]
            self.assertEqual(len(hist), 2)
            self.assertEqual(hist[0]["changes"], "初版 6 页报告")
            self.assertEqual(hist[0]["verify"]["exit_code"], 1)
            self.assertEqual(hist[1]["verify"]["summary"], "7 页全部通过 1920x1080 检测")

            with open(md_out, "r", encoding="utf-8") as f:
                md = f.read()
            self.assertIn("初版 6 页报告", md)
            self.assertIn("将第 3 页拆分为 3a/3b 两页", md)
            self.assertIn("第 3 页溢出 120px", md)
            self.assertIn("**PASS**", md)

    def test_empty_log_is_unknown_not_same_error(self):
        with tempfile.TemporaryDirectory() as d:
            st = os.path.join(d, "loop.json")
            for i in range(2):
                rc = loop_guard.main(["record", "--state", st, "--stage", "driver_build",
                                      "--status", "fail", "--verify-exit", "1"])
                self.assertEqual(rc, 0, i)
            state = loop_guard.load_state(st)
            self.assertIsNone(state["stages"]["driver_build"][0]["error_sig"])

    def test_pass_with_nonzero_verify_exit_is_rejected_without_rewriting_state(self):
        with tempfile.TemporaryDirectory() as d:
            st = os.path.join(d, "loop.json")
            rc = loop_guard.main(["record", "--state", st, "--stage", "s", "--status", "pass",
                                  "--verify-exit", "1"])
            self.assertEqual(rc, 2)
            self.assertFalse(os.path.exists(st))

    def test_invalid_state_is_preserved_not_silently_reset(self):
        with tempfile.TemporaryDirectory() as d:
            st = os.path.join(d, "loop.json")
            original = '{"precious":[1,2,3]}\n'
            with open(st, "w", encoding="utf-8") as f:
                f.write(original)
            rc = loop_guard.main(["record", "--state", st, "--stage", "s", "--status", "fail"])
            self.assertEqual(rc, 2)
            with open(st, encoding="utf-8") as f:
                self.assertEqual(f.read(), original)


if __name__ == "__main__":
    unittest.main()
