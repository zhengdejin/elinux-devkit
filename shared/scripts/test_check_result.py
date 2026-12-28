import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid


class _TmpDir:
    """TemporaryDirectory 的替代：Windows 沙箱下 mode 0700 的目录会被拒绝访问，
    这里用 os.makedirs 默认权限创建。"""

    def __init__(self):
        self.name = os.path.join(tempfile.gettempdir(), "qg-test-" + uuid.uuid4().hex)
        os.makedirs(self.name)

    def cleanup(self):
        shutil.rmtree(self.name, ignore_errors=True)


HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_result  # noqa: E402

PYTHON = sys.executable
CLEAN_CP = "total: 0 errors, 0 warnings, 0 checks, 12 lines checked\n"
CLEAN_BUILD = "make[1]: Entering directory '/tmp/linux'\n  CC [M]  drivers/foo/foo.o\nmake[1]: Leaving directory '/tmp/linux'\n"


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return path


class CheckResultTests(unittest.TestCase):
    def setUp(self):
        self._tmp = _TmpDir()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def entry(self, name, category, exit_code, text, required=True, note="", tool=None):
        log = write(os.path.join(self.tmp, f"{len(os.listdir(self.tmp))}-{name}.log"), text)
        return {"name": name, "category": category, "exit_code": exit_code, "log": log,
                "required": required, "note": note, "command": f"run {name}"}

    def clean_entries(self):
        return [
            self.entry("build_w1", "compile", 0, CLEAN_BUILD),
            self.entry("checkpatch", "static", 0, CLEAN_CP),
        ]

    def test_clean_compile_and_checkpatch_is_gate_ready(self):
        result = check_result.build_result(entries=self.clean_entries(), suite="driver")
        self.assertEqual(result["schema"], "elinux-devkit/check-result/v1")
        self.assertTrue(result["complete"])
        self.assertTrue(result["ok"])
        self.assertFalse(result["redline_hit"])
        self.assertEqual(result["coverage"], {"compile": True, "static": True})
        self.assertEqual(result["new"]["total"], {"errors": 0, "warnings": 0})
        self.assertEqual([c["status"] for c in result["checks"]], ["passed", "passed"])
        self.assertEqual(result["checks"][0]["log_sha256"] is not None, True)

    def test_nonzero_make_without_diagnostic_text_is_failure(self):
        entries = [
            self.entry("build_w1", "compile", 2,
                       "make[1]: *** [Makefile:123: drivers/foo/foo.o] Error 2\n"),
            self.entry("sparse", "static", 2, "make: *** [Makefile:5: modules] Error 2\n"),
            self.entry("checkpatch", "static", 0, CLEAN_CP),
        ]
        result = check_result.build_result(entries=entries)
        self.assertTrue(result["complete"], "所有必需检查都运行了；只是失败")
        self.assertFalse(result["ok"])
        self.assertTrue(result["redline_hit"])
        by_name = {c["name"]: c for c in result["checks"]}
        self.assertEqual(by_name["build_w1"]["status"], "failed")
        self.assertEqual(by_name["sparse"]["status"], "failed")
        self.assertEqual(by_name["sparse"]["errors"], 0)
        self.assertIn("退出码=2", by_name["sparse"]["note"])
        self.assertEqual(result["new"]["total"]["errors"], 0, "没有文本诊断也要靠退出码阻断")
        self.assertIn("检查失败", " ".join(result["notes"]))

    def test_compile_and_static_errors_warnings_are_classified_separately(self):
        entries = [
            self.entry("build_w1", "compile", 0,
                       "drivers/foo/foo.c:12:5: warning: unused variable 'x' [-Wunused-variable]\n"),
            self.entry("sparse", "static", 0,
                       "drivers/foo/foo.c:30:9: warning: incorrect type in assignment\n"),
            self.entry("smatch", "static", 0,
                       "drivers/foo/foo.c:44 foo_probe() warn: possible memory leak of 'buf'\n"),
            self.entry("coccicheck", "static", 0,
                       "drivers/foo/foo.c:50:1-3: WARNING opportunity for kfree_sensitive\n"),
            self.entry("checkpatch", "static", 0,
                       "drivers/foo/foo.c:60: ERROR: CODE_INDENT: code indent should use tabs\n"
                       + CLEAN_CP),
        ]
        result = check_result.build_result(entries=entries)
        self.assertEqual(result["new"]["compile"], {"errors": 0, "warnings": 1})
        self.assertEqual(result["new"]["static"], {"errors": 1, "warnings": 3})
        self.assertEqual(result["new"]["total"], {"errors": 1, "warnings": 4})
        self.assertFalse(result["ok"])
        by_name = {c["name"]: c for c in result["checks"]}
        self.assertEqual(by_name["build_w1"]["warnings"], 1)
        self.assertEqual(by_name["smatch"]["warnings"], 1)
        self.assertEqual(by_name["coccicheck"]["warnings"], 1)
        self.assertEqual(by_name["checkpatch"]["errors"], 1)

    def test_expected_team_warnings_are_excluded(self):
        entries = [
            self.entry("build_w1", "compile", 0, CLEAN_BUILD),
            self.entry("checkpatch", "static", 0,
                       "drivers/foo/foo.c:10: WARNING: DT compatible string vendor "
                       "\"oem\" appears un-documented -- check vendor-prefixes.yaml\n"
                       "drivers/foo/foo.c:20: WARNING: line over 80 characters\n" + CLEAN_CP),
        ]
        result = check_result.build_result(entries=entries)
        self.assertEqual(result["new"]["static"]["warnings"], 1)
        self.assertEqual(result["expected_excluded"], 1)
        by_name = {c["name"]: c for c in result["checks"]}
        self.assertEqual(by_name["checkpatch"]["expected_excluded"], 1)

    def test_missing_required_check_makes_evidence_incomplete(self):
        result = check_result.build_result(entries=[
            self.entry("build_w1", "compile", 0, CLEAN_BUILD),
            self.entry("checkpatch", "static", None, "", required=True, note="not installed"),
        ])
        self.assertFalse(result["complete"])
        self.assertFalse(result["ok"])
        self.assertFalse(result["coverage"]["static"])
        self.assertTrue(result["redline_hit"])
        self.assertIn("必需检查未运行", " ".join(result["notes"]))
        by_name = {c["name"]: c for c in result["checks"]}
        self.assertEqual(by_name["checkpatch"]["status"], "skipped")

    def test_not_applicable_optional_check_does_not_incomplete(self):
        result = check_result.build_result(entries=[
            self.entry("build_w1", "compile", 0, CLEAN_BUILD),
            self.entry("checkpatch", "static", 0, CLEAN_CP),
            self.entry("sparse", "static", None, "", required=False,
                       note="only -k + -d"),
        ])
        self.assertTrue(result["complete"])
        self.assertTrue(result["ok"])
        by_name = {c["name"]: c for c in result["checks"]}
        self.assertEqual(by_name["sparse"]["status"], "skipped")
        self.assertFalse(by_name["sparse"]["required"])

    def test_checkpatch_only_report_lacks_compile_coverage(self):
        result = check_result.build_result(entries=[
            self.entry("checkpatch", "static", 0, CLEAN_CP),
        ], suite="commit")
        self.assertTrue(result["complete"])
        self.assertFalse(result["coverage"]["compile"])
        self.assertFalse(result["ok"])
        self.assertIn("缺少 W=1 编译证据", " ".join(result["notes"]))

    def test_baseline_marks_new_and_existing_and_dedupes_across_tools(self):
        stale_warning = "drivers/foo/foo.c:12:5: warning: unused variable 'x' [-Wunused-variable]\n"
        base_entries = [
            self.entry("build_w1", "compile", 0, stale_warning),
            self.entry("checkpatch", "static", 0, CLEAN_CP),
        ]
        baseline = check_result.build_result(entries=base_entries)
        self.assertEqual(baseline["new"]["compile"]["warnings"], 1)

        # 同一条编译 warning 在 build_w1 与 sparse 的日志里各出现一次；行号漂移但内容相同
        moved = "drivers/foo/foo.c:99:5: warning: unused variable 'x' [-Wunused-variable]\n"
        current_entries = [
            self.entry("build_w1", "compile", 0, moved),
            self.entry("sparse", "static", 0, moved),
            self.entry("checkpatch", "static", 0,
                       "drivers/foo/foo.c:120: WARNING: Prefer 'unsigned int' to bare use of 'unsigned'\n"
                       + CLEAN_CP),
        ]
        result = check_result.build_result(entries=current_entries, baseline=baseline,
                                           baseline_path=write(os.path.join(self.tmp, "base.json"),
                                                               json.dumps(baseline)))
        # 存量 1 条（跨 build_w1/sparse 去重，且行号漂移仍视为同一条）
        self.assertEqual(result["existing"]["compile"]["warnings"], 1)
        self.assertEqual(result["existing"]["static"]["warnings"], 0)
        self.assertEqual(result["new"]["compile"]["warnings"], 0)
        self.assertEqual(result["new"]["static"]["warnings"], 1)
        self.assertEqual(result["new"]["total"], {"errors": 0, "warnings": 1})
        self.assertFalse(result["ok"])
        self.assertEqual(result["baseline"]["generated_at"], baseline["generated_at"])
        self.assertEqual(len(result["baseline"]["sha256"]), 64)

    def test_baseline_ignores_fixed_issue_and_keeps_clean_gate(self):
        warning = self.entry("build_w1", "compile", 0,
                             "drivers/foo/foo.c:12:5: warning: unused variable 'x' [-Wunused-variable]\n")
        baseline = check_result.build_result(entries=[
            warning, self.entry("checkpatch", "static", 0, CLEAN_CP)])
        clean = check_result.build_result(entries=self.clean_entries(), baseline=baseline)
        self.assertTrue(clean["ok"])
        self.assertEqual(clean["existing"]["total"], {"errors": 0, "warnings": 0},
                         "已修复的基线问题不再计入 existing")
        self.assertEqual(clean["new"]["total"], {"errors": 0, "warnings": 0})

    def test_invalid_baseline_is_rejected(self):
        with self.assertRaises(ValueError):
            check_result.build_result(entries=self.clean_entries(), baseline={"schema": "wrong"})
        with self.assertRaises(ValueError):
            check_result.build_result(entries=self.clean_entries(),
                                      baseline={"schema": check_result.SCHEMA, "issues": "bad"})

    def test_manifest_parse_errors_and_cli(self):
        with self.assertRaises(ValueError):
            check_result.read_manifest("only\ttwo\n")
        manifest = os.path.join(self.tmp, "tools.tsv")
        out = os.path.join(self.tmp, "out.json")
        lines = []
        for e in self.clean_entries():
            lines.append("\t".join([e["name"], e["category"], str(e["exit_code"]), e["log"],
                                    "1" if e["required"] else "0", e["note"], e["command"]]))
        write(manifest, "\n".join(lines) + "\n")
        run = subprocess.run([PYTHON, os.path.join(HERE, "check_result.py"), "build",
                              "--manifest", manifest, "--out", out, "--suite", "driver"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("complete=True ok=True", run.stdout)
        with open(out, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["schema"], check_result.SCHEMA)
        self.assertTrue(data["ok"])
        self.assertEqual(data["suite"], "driver")

        bad_baseline = write(os.path.join(self.tmp, "bad-baseline.json"), "{not json")
        run2 = subprocess.run([PYTHON, os.path.join(HERE, "check_result.py"), "build",
                               "--manifest", manifest, "--out", out, "--baseline", bad_baseline],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(run2.returncode, 2)
        self.assertIn("错误", run2.stderr)


if __name__ == "__main__":
    unittest.main()
