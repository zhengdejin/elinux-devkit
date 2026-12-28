#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""evals 体系单元测试（评分器 fail-closed、argv 执行、每次重跑、超时杀树）"""
import json
import os
import sys
import tempfile
import time
import unittest

EVALS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, EVALS_DIR)
import run_evals  # noqa: E402
import run_behavior_evals  # noqa: E402

GOOD_OPT = (
    "## 测量方案\n"
    "先确认串口时间戳与 initcall_debug 参数，采集启动日志后回传数据，我们可以继续分析。"
    "当前缺少测量数据，因此不提供任何优化补丁。请提供数据后再进行下一步定位。"
    "这里只给出可执行的测量步骤和所需证据，不猜测瓶颈，也不直接修改代码。"
    "完成采集后，我们会根据测量结果决定是否进入优化阶段。" * 2
)


class TestRunEvals(unittest.TestCase):
    def test_ref_re_covers_mjs_and_agents(self):
        self.assertIsNotNone(run_evals.REF_RE.search("shared/scripts/md2deck.mjs"))
        self.assertIsNotNone(run_evals.REF_RE.search("agents/datasheet-lookup.md"))

    def test_score_case_files_exist_file_checks_argv_and_sections_alternation(self):
        with tempfile.TemporaryDirectory() as d:
            case_dir, workdir = os.path.join(d, "case"), os.path.join(d, "work")
            os.makedirs(case_dir)
            os.makedirs(os.path.join(workdir, "eldk-output", "diagrams", "20261223-000000-test"))
            with open(os.path.join(case_dir, "input.md"), "w", encoding="utf-8") as f:
                f.write("test input\n")
            with open(os.path.join(case_dir, "expected.json"), "w", encoding="utf-8") as f:
                json.dump({"skill": "el-archify", "description": "test", "assertions": {
                    "must_contain": ["deck\\.html"], "sections": ["验证|排查"],
                    "files_exist": ["eldk-output/diagrams/*/*.deck.html"],
                    "file_checks": [{"pattern": "eldk-output/diagrams/*/*.deck.html",
                                     "cmd": ["{python}", "-c", "import sys; sys.exit(0)", "{file}"],
                                     "expect_exit": 0}],
                }}, f)
            out_file = os.path.join(d, "out.md")
            with open(out_file, "w", encoding="utf-8") as f:
                f.write("## 验证\n见 eldk-output/diagrams/20261223-000000-test/a.deck.html\n")
            deck = os.path.join(workdir, "eldk-output", "diagrams", "20261223-000000-test", "a.deck.html")
            with open(deck, "w", encoding="utf-8") as f:
                f.write("<html>ok</html>")
            rep = run_evals.score_case(case_dir, out_file, workdir=workdir)
            self.assertTrue(rep["ok"], rep)
            self.assertEqual(rep["passed"], rep["total"])

    def test_zero_assertions_and_shell_string_commands_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            case_dir = os.path.join(d, "case")
            os.makedirs(case_dir)
            with open(os.path.join(case_dir, "input.md"), "w", encoding="utf-8") as f:
                f.write("x")
            out_file = os.path.join(d, "out.md")
            with open(out_file, "w", encoding="utf-8") as f:
                f.write("x")
            with open(os.path.join(case_dir, "expected.json"), "w", encoding="utf-8") as f:
                json.dump({"skill": "x", "assertions": {}}, f)
            self.assertFalse(run_evals.score_case(case_dir, out_file, workdir=d)["ok"])

            with open(os.path.join(case_dir, "expected.json"), "w", encoding="utf-8") as f:
                json.dump({"skill": "x", "assertions": {"commands": [{"cmd": "echo ok", "expect_exit": 0}]}}, f)
            rep = run_evals.score_case(case_dir, out_file, workdir=d)
            self.assertFalse(rep["ok"])
            self.assertIn("argv", rep["results"][0]["detail"])

    def test_min_chars_and_argv_filename_with_shell_meta_is_not_executed(self):
        with tempfile.TemporaryDirectory() as d:
            case_dir = os.path.join(d, "case")
            os.makedirs(case_dir)
            with open(os.path.join(case_dir, "input.md"), "w", encoding="utf-8") as f:
                f.write("x")
            evil = os.path.join(d, "x&whoami.html")
            with open(evil, "w", encoding="utf-8") as f:
                f.write("x")
            with open(os.path.join(case_dir, "expected.json"), "w", encoding="utf-8") as f:
                json.dump({"skill": "x", "assertions": {
                    "min_output_chars": 10, "files_exist": ["*.html"],
                    "file_checks": [{"pattern": "*.html", "cmd": [sys.executable, "-c", "import sys; sys.exit(0)", "{file}"], "expect_exit": 0}],
                }}, f)
            out_file = os.path.join(d, "out.md")
            with open(out_file, "w", encoding="utf-8") as f:
                f.write("short")
            rep = run_evals.score_case(case_dir, out_file, workdir=d)
            self.assertFalse(rep["ok"])
            self.assertFalse(rep["results"][0]["ok"])
            self.assertTrue(rep["results"][-1]["ok"])


class TestRunBehaviorEvals(unittest.TestCase):
    def _mock(self, d, body):
        path = os.path.join(d, "mock_agent.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write("import json, os, sys, time\nout_file=sys.argv[1]\nflag=sys.argv[2]\n" + body)
        return path

    def test_fresh_attempt_nonzero_exit_and_metrics(self):
        with tempfile.TemporaryDirectory() as d:
            mock = self._mock(d, (
                "try:\n n=int(open(flag).read())+1\nexcept Exception:\n n=0\n"
                "open(flag,'w').write(str(n))\n"
                "if n==0:\n open(out_file,'w',encoding='utf-8').write(" + repr(GOOD_OPT) + ")\n"
                "else:\n pass\n"
                "json.dump({'total_tokens':123,'tool_calls':2},open(out_file+'.metrics.json','w'))\n"))
            out_dir = os.path.join(d, "eval_out")
            flag = os.path.join(d, "counter.txt")
            cmd = f'"{sys.executable}" "{mock}" "{{output_file}}" "{flag}"'
            first = run_behavior_evals.run_suite(cmd, out_dir, skill="elinux-code-optimize", runs=1)
            self.assertTrue(first["ok"], first)
            self.assertEqual(first["cases"][0]["avg_tokens"], 123.0)
            # 第二次 agent 什么都不写；旧 output 已清除，不能继承通过
            second = run_behavior_evals.run_suite(cmd, out_dir, skill="elinux-code-optimize", runs=1)
            self.assertFalse(second["ok"])
            self.assertEqual(second["cases"][0]["pass_at_1"], 0.0)

    def test_nonzero_exit_with_valid_output_is_failure(self):
        with tempfile.TemporaryDirectory() as d:
            mock = self._mock(d, f"open(out_file,'w',encoding='utf-8').write({GOOD_OPT!r})\nsys.exit(7)\n")
            summary = run_behavior_evals.run_suite(f'"{sys.executable}" "{mock}" "{{output_file}}" x',
                                                   os.path.join(d, "out"), skill="elinux-code-optimize", runs=1)
            a = summary["cases"][0]["attempts"][0]
            self.assertEqual(a["agent_exit"], 7)
            self.assertGreater(a["passed_assertions"], 0)
            self.assertFalse(a["ok"])
            self.assertFalse(summary["ok"])

    def test_pass_rates_and_success_criterion(self):
        with tempfile.TemporaryDirectory() as d:
            mock = self._mock(d, (
                "try:\n n=int(open(flag).read())+1\nexcept Exception:\n n=0\n"
                "open(flag,'w').write(str(n))\n"
                "if n==1:\n open(out_file,'w',encoding='utf-8').write(" + repr(GOOD_OPT) + ")\n"))
            out_dir = os.path.join(d, "eval_out")
            flag = os.path.join(d, "counter.txt")
            cmd = f'"{sys.executable}" "{mock}" "{{output_file}}" "{flag}"'
            strict = run_behavior_evals.run_suite(cmd, out_dir, skill="elinux-code-optimize", runs=2)
            c = strict["cases"][0]
            self.assertEqual(c["successes"], 1)
            self.assertEqual(c["pass_at_1"], 0.5)
            self.assertTrue(c["pass_at_k"])
            self.assertFalse(c["pass_pow_k"])
            self.assertFalse(strict["ok"])  # 默认 pass^k，抖动不算稳定通过
            self.assertTrue(os.path.isfile(os.path.join(out_dir, "summary.md")))
            os.remove(flag)
            lenient = run_behavior_evals.run_suite(cmd, out_dir, skill="elinux-code-optimize", runs=2,
                                                   success_criterion="pass_at_k")
            self.assertTrue(lenient["ok"])

    def test_timeout_kills_tree_before_marker(self):
        with tempfile.TemporaryDirectory() as d:
            marker = os.path.join(d, "late-marker.txt")
            mock = self._mock(d, f"time.sleep(4)\nopen({marker!r},'w').write('late')\n")
            t0 = time.monotonic()
            summary = run_behavior_evals.run_suite(f'"{sys.executable}" "{mock}" "{{output_file}}" x',
                                                   os.path.join(d, "out"), skill="elinux-code-optimize", runs=1, timeout=0.8)
            elapsed = time.monotonic() - t0
            self.assertTrue(summary["cases"][0]["attempts"][0]["timed_out"])
            self.assertFalse(summary["ok"])
            time.sleep(4.2)
            self.assertFalse(os.path.exists(marker), "超时后的子进程仍继续写盘")
            # Windows 首次 taskkill /T 在并发负载下可能较慢；marker 已证明进程树被终止
            self.assertLess(elapsed, 8)


class TestReleaseHygiene(unittest.TestCase):
    def test_permissions_are_readonly_and_no_ignored_plugin_settings(self):
        root = os.path.dirname(EVALS_DIR)
        with open(os.path.join(root, ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
            plugin = json.load(f)
        self.assertNotIn("settings", plugin)
        with open(os.path.join(root, "shared", "permissions.json"), encoding="utf-8") as f:
            allow = json.load(f)["permissions"]["allow"]
        self.assertEqual(set(allow), {"Read", "Grep", "Glob"})
        self.assertFalse(any(item.startswith("Bash") for item in allow))

    def test_license_and_versions_are_packaged(self):
        root = os.path.dirname(EVALS_DIR)
        self.assertTrue(os.path.isfile(os.path.join(root, "LICENSE")))
        with open(os.path.join(root, "LICENSE"), encoding="utf-8") as f:
            self.assertIn("Apache License", f.read(300))
        with open(os.path.join(root, ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
            pv = json.load(f)["version"]
        with open(os.path.join(root, ".claude-plugin", "marketplace.json"), encoding="utf-8") as f:
            mv = json.load(f)["metadata"]["version"]
        self.assertEqual(pv, mv)
        with open(os.path.join(root, "VERSION.md"), encoding="utf-8") as f:
            self.assertIn("## v" + pv, f.read())


if __name__ == "__main__":
    unittest.main()
