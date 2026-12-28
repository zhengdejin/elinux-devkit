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
import quality_gate  # noqa: E402

PYTHON = sys.executable
GATE = os.path.join(HERE, "quality_gate.py")
CLEAN_CP = "total: 0 errors, 0 warnings, 0 checks, 12 lines checked\n"
CLEAN_BUILD = "make[1]: Entering directory '/tmp/linux'\n  CC [M]  drivers/foo/foo.o\nmake[1]: Leaving directory '/tmp/linux'\n"


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return path


def write_check_report(directory, build_log=CLEAN_BUILD, build_exit=0,
                       checkpatch_log=CLEAN_CP, checkpatch_exit=0,
                       checkpatch_required=True, name="check-result.json", extra_checks=None,
                       baseline=None, baseline_path=None):
    """用真实的 check_result.build_result 生成一个带真实日志文件的 check-result。"""
    os.makedirs(directory, exist_ok=True)
    build_path = write(os.path.join(directory, "build_w1.log"), build_log)
    cp_path = write(os.path.join(directory, "checkpatch.log"), checkpatch_log)
    entries = [
        {"name": "build_w1", "category": "compile", "exit_code": build_exit, "log": build_path,
         "required": True, "note": "", "command": "make W=1"},
        {"name": "checkpatch", "category": "static", "exit_code": checkpatch_exit,
         "log": cp_path, "required": checkpatch_required, "note": "", "command": "perl checkpatch.pl"},
    ]
    entries.extend(extra_checks or [])
    result = check_result.build_result(entries=entries, suite="driver", baseline=baseline,
                                       baseline_path=baseline_path)
    path = os.path.join(directory, name)
    check_result.write_result(result, path)
    return path, result


class TestQualityGateArithmetic(unittest.TestCase):
    def test_perfect_score_green_channel(self):
        r = quality_gate.evaluate()
        self.assertEqual(r["score"], 100)
        self.assertEqual(r["decision"], "green")
        self.assertFalse(r["redline_hit"])
        self.assertEqual(r["exit_code"], 0)
        self.assertIn("绿色通道", r["verdict"])
        self.assertEqual(r["waiver"], {"supported": False, "major": 0, "by": None})
        self.assertIn("max(0, 100", r["formula"])

    def test_score_bands_85_84_70_69(self):
        self.assertEqual(quality_gate.evaluate(minor=5)["score"], 85)
        self.assertEqual(quality_gate.evaluate(minor=5)["decision"], "green")

        warn84 = quality_gate.evaluate(minor=5, suggestion=1)
        self.assertEqual(warn84["score"], 84)
        self.assertEqual(warn84["decision"], "warn")
        self.assertEqual(warn84["exit_code"], 1)
        self.assertIn("带病提醒", warn84["verdict"])

        warn70 = quality_gate.evaluate(minor=10)
        self.assertEqual(warn70["score"], 70)
        self.assertEqual(warn70["decision"], "warn")

        block69 = quality_gate.evaluate(minor=10, suggestion=1)
        self.assertEqual(block69["score"], 69)
        self.assertEqual(block69["decision"], "block")
        self.assertEqual(block69["exit_code"], 2)
        self.assertIn("低于 70 分", block69["verdict"])

    def test_major_is_redline_even_at_85_points(self):
        r = quality_gate.evaluate(major=1)
        self.assertEqual(r["score"], 85)
        self.assertEqual(r["deductions"]["major"], 15)
        self.assertTrue(r["redline_hit"])
        self.assertEqual(r["decision"], "block")
        self.assertIn("强制阻断", r["verdict"])
        self.assertIn("Major=1（自动门禁不支持豁免）", r["redline_reasons"])
        two = quality_gate.evaluate(major=2)
        self.assertEqual(two["score"], 70)
        self.assertEqual(two["decision"], "block")
        self.assertTrue(two["redline_hit"])

    def test_major_waiver_is_not_supported(self):
        for kwargs in (
            {"major": 1, "waived_major": 1, "waiver_by": "模块负责人：李工"},
            {"major": 1, "waived_major": 1},
            {"waiver_by": "not-authenticated-string"},
        ):
            with self.assertRaises(ValueError, msg=kwargs):
                quality_gate.evaluate(**kwargs)
        # 任何 Major 都是红线，不存在"已豁免"计数
        self.assertNotIn("waived_major", quality_gate.evaluate(major=1)["counts"])

    def test_critical_deduction_redline_floor_and_formula(self):
        r = quality_gate.evaluate(critical=1)
        self.assertEqual(r["score"], 60)
        self.assertTrue(r["redline_hit"])
        self.assertEqual(r["decision"], "block")
        self.assertIn("Critical=1", r["redline_reasons"])
        self.assertIn("强制阻断", r["verdict"])
        floor = quality_gate.evaluate(critical=3)
        self.assertEqual(floor["score"], 0)
        self.assertEqual(floor["decision"], "block")
        # 封顶后的算式必须成立：没有 max(0,…) 的 "100 − 40×3 = 0" 是错误算式（P2-03）
        self.assertTrue(floor["formula"].startswith("max(0, 100 − 40×3"), floor["formula"])
        self.assertTrue(floor["formula"].endswith("= 0/100"), floor["formula"])
        self.assertEqual(quality_gate.evaluate(major=10)["score"], 0)
        self.assertEqual(quality_gate.evaluate(major=10)["total_deducted"], 150)

    def test_static_and_compile_warnings_each_trigger_redline(self):
        for kwargs, level, reason in (
            ({"static_warnings": 1}, "static_warnings", "新增非预期静态 Warning=1"),
            ({"compile_warnings": 1}, "compile_warnings", "W=1 编译新增 Warning=1"),
        ):
            r = quality_gate.evaluate(**kwargs)
            self.assertEqual(r["deductions"][level], 2, kwargs)
            self.assertEqual(r["score"], 98, kwargs)
            self.assertTrue(r["redline_hit"], kwargs)
            self.assertEqual(r["decision"], "block", kwargs)
            self.assertIn(reason, r["redline_reasons"])
        self.assertEqual(quality_gate.evaluate(static_warnings=2, compile_warnings=1)["score"], 94)

    def test_compile_and_static_errors_trigger_redline(self):
        for kwargs, reason in (
            ({"compile_errors": 1}, "W=1 编译 Error=1"),
            ({"static_errors": 1}, "新增非预期静态 Error=1"),
        ):
            r = quality_gate.evaluate(**kwargs)
            self.assertEqual(r["score"], 100, kwargs)
            self.assertTrue(r["redline_hit"], kwargs)
            self.assertEqual(r["decision"], "block", kwargs)
            self.assertIn(reason, r["redline_reasons"])
            self.assertEqual(r["total_deducted"], 0)


class TestQualityGateCLI(unittest.TestCase):
    def setUp(self):
        self._tmp = _TmpDir()
        self.tmp = self._tmp.name
        self.report, _ = write_check_report(os.path.join(self.tmp, "evidence"))
        self.record_dir = os.path.join(self.tmp, "records")

    def tearDown(self):
        self._tmp.cleanup()

    def run_gate(self, *args, cwd=None):
        return subprocess.run([PYTHON, GATE, *args], cwd=cwd or self.tmp,
                              capture_output=True, text=True, encoding="utf-8", errors="replace")

    def test_cli_requires_real_check_report(self):
        for extra in ([], ["--minor", "0"], ["--json"]):
            run = self.run_gate("--record-dir", self.record_dir, *extra)
            self.assertEqual(run.returncode, 2, extra)
            self.assertIn("--check-report", run.stderr)
            self.assertEqual(run.stdout.strip(), "", "没有证据不能输出绿色 JSON")
        self.assertFalse(os.path.isdir(self.record_dir),
                         "无证据的调用不产生正式评分记录")
        missing = self.run_gate("--check-report", os.path.join(self.tmp, "nope.json"), "--no-record")
        self.assertEqual(missing.returncode, 2)
        self.assertIn("不存在", missing.stderr)

    def test_cli_rejects_manual_counts_and_waivers(self):
        manual = self.run_gate("--check-report", self.report, "--static-warnings", "1", "--no-record")
        self.assertEqual(manual.returncode, 2)
        self.assertIn("不接受手工填写检查计数", manual.stderr)
        manual2 = self.run_gate("--check-report", self.report, "--compile-errors", "0", "--no-record")
        self.assertEqual(manual2.returncode, 2)

        waived = self.run_gate("--check-report", self.report, "--major", "1", "--waived-major", "1",
                               "--waiver-by", "模块负责人：李工", "--no-record")
        self.assertEqual(waived.returncode, 2)
        self.assertIn("不支持 Major 豁免", waived.stderr)
        self.assertEqual(waived.stdout.strip(), "")
        arbitrary = self.run_gate("--check-report", self.report, "--waived-major", "1",
                                  "--waiver-by", "not-authenticated-string", "--no-record")
        self.assertEqual(arbitrary.returncode, 2)

    def test_cli_outcomes_with_evidence(self):
        ok = self.run_gate("--check-report", self.report, "--minor", "5", "--no-record", "--json")
        self.assertEqual(ok.returncode, 0, ok.stderr)
        data = json.loads(ok.stdout)
        self.assertEqual(data["score"], 85)
        self.assertEqual(data["decision"], "green")
        self.assertFalse(data["redline_hit"])
        self.assertIsNotNone(data["evidence"])
        self.assertEqual(data["evidence"]["gaps"], [])
        self.assertTrue(data["evidence"]["reports"][0]["complete"])
        self.assertEqual(len(data["evidence"]["reports"][0]["sha256"]), 64)

        warn = self.run_gate("--check-report", self.report, "--minor", "5", "--suggestion", "1",
                             "--no-record")
        self.assertEqual(warn.returncode, 1, warn.stderr)
        self.assertIn("带病提醒", warn.stdout)
        self.assertIn("max(0, 100 − 40×0 − 15×0 − 3×5 − 1×1 − 2×0 − 2×0) = 84/100", warn.stdout)

        blocked = self.run_gate("--check-report", self.report, "--major", "1", "--no-record")
        self.assertEqual(blocked.returncode, 2, blocked.stderr)
        self.assertIn("强制阻断", blocked.stdout)
        self.assertIn("Major=1（自动门禁不支持豁免）", blocked.stdout)

    def test_cli_warning_from_check_report_blocks_without_manual_flags(self):
        report, _ = write_check_report(
            os.path.join(self.tmp, "static-warn"),
            checkpatch_log="drivers/foo/foo.c:20: WARNING: line over 80 characters\n" + CLEAN_CP)
        run = self.run_gate("--check-report", report, "--no-record", "--json")
        self.assertEqual(run.returncode, 2, run.stderr)
        data = json.loads(run.stdout)
        self.assertEqual(data["counts"]["static_warnings"], 1)
        self.assertEqual(data["score"], 98)
        self.assertTrue(data["redline_hit"])
        self.assertIn("新增非预期静态 Warning=1", data["redline_reasons"])

        cw, _ = write_check_report(
            os.path.join(self.tmp, "compile-warn"),
            build_log="drivers/foo/foo.c:12:5: warning: unused variable 'x' [-Wunused-variable]\n")
        run2 = self.run_gate("--check-report", cw, "--no-record", "--json")
        self.assertEqual(run2.returncode, 2, run2.stderr)
        data2 = json.loads(run2.stdout)
        self.assertEqual(data2["counts"]["compile_warnings"], 1)
        self.assertTrue(data2["redline_hit"])

    def test_cli_uses_baseline_and_does_not_gate_on_existing_warning(self):
        # 同一告警在旧版本已存在（基线），当前只是行号漂移：new=0，不应阻断也不应扣分
        base, _ = write_check_report(
            os.path.join(self.tmp, "base-evidence"),
            checkpatch_log="drivers/foo/foo.c:20: WARNING: line over 80 characters\n" + CLEAN_CP)
        with open(base, "r", encoding="utf-8") as fh:
            base_doc = json.load(fh)
        current, current_doc = write_check_report(
            os.path.join(self.tmp, "current-evidence"),
            checkpatch_log="drivers/foo/foo.c:35: WARNING: line over 80 characters\n" + CLEAN_CP,
            baseline=base_doc, baseline_path=base)
        self.assertEqual(current_doc["new"]["static"]["warnings"], 0)
        self.assertEqual(current_doc["existing"]["static"]["warnings"], 1)
        run = self.run_gate("--check-report", current, "--no-record", "--json")
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        data = json.loads(run.stdout)
        self.assertEqual(data["score"], 100)
        self.assertEqual(data["counts"]["static_warnings"], 0)
        self.assertFalse(data["redline_hit"])
        self.assertEqual(len(data["evidence"]["reports"][0]["baseline"]["sha256"]), 64)

    def test_cli_blocks_nonzero_make_even_without_warning_text(self):
        report, result = write_check_report(
            os.path.join(self.tmp, "make-fail"), build_exit=2,
            build_log="make[1]: *** [Makefile:10: modules] Error 2\n")
        self.assertFalse(result["ok"])
        run = self.run_gate("--check-report", report, "--no-record", "--json")
        self.assertEqual(run.returncode, 2, run.stderr)
        data = json.loads(run.stdout)
        self.assertTrue(data["redline_hit"])
        self.assertTrue(any("build_w1" in reason for reason in data["redline_reasons"]), data["redline_reasons"])
        self.assertEqual(data["counts"]["compile_errors"], 0)

    def test_cli_blocks_incomplete_evidence(self):
        report, _ = write_check_report(
            os.path.join(self.tmp, "skipped"), checkpatch_exit=None, checkpatch_log="",
            checkpatch_required=True)
        run = self.run_gate("--check-report", report, "--no-record", "--json")
        self.assertEqual(run.returncode, 2, run.stderr)
        data = json.loads(run.stdout)
        self.assertTrue(data["redline_hit"])
        self.assertTrue(data["evidence"]["gaps"])
        self.assertIn("未运行", " ".join(data["evidence"]["gaps"]))
        self.assertIn("强制阻断", data["verdict"])

        # 只有 checkpatch、没有 W=1 编译覆盖 → 不得 green
        only_cp, _ = write_check_report(os.path.join(self.tmp, "cp-only"))
        with open(only_cp, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
        doc["checks"] = [c for c in doc["checks"] if c["name"] == "checkpatch"]
        doc["issues"] = []
        doc["new_issues"] = []
        doc["existing_issues"] = []
        doc["new"] = {"compile": {"errors": 0, "warnings": 0},
                      "static": {"errors": 0, "warnings": 0}}
        doc["coverage"] = {"compile": False, "static": True}
        doc["complete"] = True
        doc["ok"] = False
        doc["generated_at"] = "2026-01-01T00:00:00+00:00"
        only_cp2 = write(os.path.join(self.tmp, "cp-only2.json"), json.dumps(doc))
        run2 = self.run_gate("--check-report", only_cp2, "--no-record", "--json")
        self.assertEqual(run2.returncode, 2, run2.stderr)
        self.assertTrue(any("coverage.compile" in g for g in json.loads(run2.stdout)["evidence"]["gaps"]))

    def test_cli_rejects_tampered_or_invalid_check_report(self):
        report, _ = write_check_report(
            os.path.join(self.tmp, "tamper"),
            checkpatch_log="drivers/foo/foo.c:20: WARNING: line over 80 characters\n" + CLEAN_CP)
        with open(report, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
        doc["new"]["static"]["warnings"] = 0  # 自报 0，明细仍有 1 条
        tampered = write(os.path.join(self.tmp, "tampered.json"), json.dumps(doc))
        run = self.run_gate("--check-report", tampered, "--no-record", "--json")
        self.assertEqual(run.returncode, 2)
        self.assertIn("自相矛盾", run.stderr)
        self.assertEqual(run.stdout.strip(), "")

        wrong_schema = write(os.path.join(self.tmp, "wrong-schema.json"),
                             json.dumps({"schema": "something-else"}))
        run2 = self.run_gate("--check-report", wrong_schema, "--no-record")
        self.assertEqual(run2.returncode, 2)
        self.assertIn("schema", run2.stderr)

        bad_json = write(os.path.join(self.tmp, "bad.json"), "{not json")
        run3 = self.run_gate("--check-report", bad_json, "--no-record")
        self.assertEqual(run3.returncode, 2)

    def test_record_fields_rounds_and_evidence(self):
        target = write(os.path.join(self.tmp, "driver.c"), "int probe(void) { return 0; }\n")
        first = self.run_gate(
            "--check-report", self.report, "--minor", "5", "--suggestion", "1",
            "--record-dir", self.record_dir, "--stage", "w1_review", "--target", target,
            "--change", "修复 clk 释放路径", "--reason", "错误分支漏调用 clk_disable",
            "--files", target, "foo.dts", "--reviewer", "tester", "--json")
        self.assertEqual(first.returncode, 1, first.stderr)
        first_result = json.loads(first.stdout)
        first_path = first_result["record"]["path"]
        self.assertEqual(first_result["record"]["round"], 1)
        with open(first_path, "r", encoding="utf-8") as fh:
            rec1 = json.load(fh)
        self.assertEqual(rec1["schema"], "elinux-devkit/quality-round/v2")
        self.assertEqual(rec1["stage"], "w1_review")
        self.assertEqual(rec1["round"], 1)
        self.assertEqual(rec1["score"], 84)
        self.assertEqual(rec1["decision"], "warn")
        self.assertEqual(rec1["counts"]["minor"], 5)
        self.assertEqual(rec1["counts"]["compile_warnings"], 0)
        self.assertEqual(rec1["counts"]["static_warnings"], 0)
        self.assertEqual(rec1["deductions"]["compile_warnings"], 0)
        self.assertEqual(rec1["deductions"]["suggestion"], 1)
        self.assertEqual(rec1["total_deducted"], 16)
        self.assertIn("max(0, 100", rec1["formula"])
        self.assertEqual(rec1["waiver"], {"supported": False, "major": 0, "by": None})
        self.assertEqual(rec1["waiver_policy"],
                         "major-is-always-redline-automated-waivers-not-supported")
        self.assertEqual(rec1["evidence"]["gaps"], [])
        self.assertEqual(len(rec1["evidence"]["reports"]), 1)
        self.assertEqual(len(rec1["evidence"]["reports"][0]["sha256"]), 64)
        self.assertEqual(rec1["evidence"]["reports"][0]["complete"], True)
        self.assertEqual(rec1["evidence"]["aggregated_new"]["static_warnings"], 0)
        details = {item["key"]: item for item in rec1["deduction_details"]}
        self.assertEqual(details["minor"]["subtotal"], 15)
        self.assertEqual(details["compile_warnings"]["subtotal"], 0)
        env = rec1["environment"]
        for key in ("captured_at", "captured_at_utc", "hostname", "os", "python",
                    "user", "cwd", "git", "project", "targets"):
            self.assertIn(key, env)
        self.assertEqual(env["reviewer"], "tester")
        self.assertEqual(env["targets"][0]["target"], target)
        self.assertEqual(len(env["targets"][0]["sha256"]), 64)
        self.assertEqual(rec1["modifications"][0]["point"], "修复 clk 释放路径")
        self.assertEqual(rec1["changed_files"], [target, "foo.dts"])
        with open(first_path, "rb") as fh:
            first_bytes = fh.read()

        second = self.run_gate(
            "--check-report", self.report, "--critical", "1", "--record-dir", self.record_dir,
            "--stage", "w1_review", "--change", "再次修正指针判断", "--reason", "仍存在 Critical 路径",
            "--json")
        self.assertEqual(second.returncode, 2, second.stderr)
        second_path = json.loads(second.stdout)["record"]["path"]
        self.assertNotEqual(first_path, second_path)
        self.assertTrue(os.path.isfile(first_path))
        with open(first_path, "rb") as fh:
            self.assertEqual(fh.read(), first_bytes)
        with open(second_path, "r", encoding="utf-8") as fh:
            rec2 = json.load(fh)
        self.assertEqual(rec2["round"], 2)
        self.assertEqual(rec2["score"], 60)
        self.assertTrue(rec2["redline_hit"])
        listed = self.run_gate("--list-records", "--record-dir", self.record_dir, "--json")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        records = json.loads(listed.stdout)
        self.assertEqual([r["round"] for r in records], [1, 2])
        self.assertEqual({r["stage"] for r in records}, {"w1_review"})

    def test_change_reason_pairs_and_no_record(self):
        missing_reason = self.run_gate(
            "--check-report", self.report, "--minor", "1", "--record-dir", self.record_dir,
            "--change", "只写了修改点")
        self.assertEqual(missing_reason.returncode, 2)
        self.assertIn("--change 与 --reason", missing_reason.stderr)
        self.assertFalse(os.path.isdir(self.record_dir))

        no_record = self.run_gate("--check-report", self.report, "--minor", "1",
                                  "--record-dir", self.record_dir, "--no-record", "--json")
        self.assertEqual(no_record.returncode, 0, no_record.stderr)
        self.assertFalse(os.path.isdir(self.record_dir))

    def test_default_record_dir_is_project_root_not_cwd(self):
        project = os.path.join(self.tmp, "project")
        nested = os.path.join(project, "drivers", "foo")
        os.makedirs(nested)
        os.makedirs(os.path.join(project, ".git"))
        report, _ = write_check_report(os.path.join(self.tmp, "root-evidence"))
        run = self.run_gate("--check-report", report, "--minor", "1", "--json", cwd=nested)
        self.assertEqual(run.returncode, 0, run.stderr)
        record_path = json.loads(run.stdout)["record"]["path"]
        expected = os.path.join(project, "eldk-output", "score-records")
        self.assertTrue(record_path.startswith(expected + os.sep), record_path)
        self.assertTrue(os.path.isfile(record_path))
        self.assertNotIn(os.path.join(nested, "eldk-output"), record_path)

    def test_stage_names_do_not_collide_after_sanitizing(self):
        paths = {}
        for index, stage in enumerate(("w1/review", "w1_review", "W1_Review")):
            report, _ = write_check_report(os.path.join(self.tmp, f"stage-evidence-{index}"))
            run = self.run_gate("--check-report", report, "--minor", "1",
                                "--record-dir", self.record_dir, "--stage", stage, "--json")
            self.assertEqual(run.returncode, 0, run.stderr)
            data = json.loads(run.stdout)
            paths[stage] = data["record"]["path"]
            self.assertEqual(data["record"]["stage"], stage)
        dirs = {os.path.dirname(p) for p in paths.values()}
        self.assertEqual(len(dirs), 3, paths)
        self.assertEqual({p.rsplit(os.sep, 1)[0] for p in paths.values()}, dirs)
        for path in paths.values():
            self.assertEqual(os.path.basename(path).split("_")[0], "round-0001")

    def test_malformed_records_do_not_crash_listing(self):
        os.makedirs(self.record_dir, exist_ok=True)
        write(os.path.join(self.record_dir, "round-0007_bad.json"),
              json.dumps({"round": "bad", "stage": "w1_review", "recorded_at": "x"}))
        write(os.path.join(self.record_dir, "round-0008_bad.json"), "{broken")
        write(os.path.join(self.record_dir, "round-0009_bad.json"), json.dumps(["not", "a", "dict"]))
        for args in (["--list-records", "--record-dir", self.record_dir, "--json"],
                     ["--list-records", "--record-dir", self.record_dir, "--stage", "w1_review", "--json"],
                     ["--list-records", "--record-dir", self.record_dir]):
            run = self.run_gate(*args)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertNotIn("Traceback", run.stderr)
        parsed = self.run_gate("--list-records", "--record-dir", self.record_dir, "--json")
        records = json.loads(parsed.stdout)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["round"], "bad")

    def test_concurrent_processes_get_unique_rounds(self):
        count = 12
        procs = [subprocess.Popen(
            [PYTHON, GATE, "--check-report", self.report, "--minor", "1",
             "--record-dir", self.record_dir, "--stage", "w1_review", "--json"],
            cwd=self.tmp, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace") for _ in range(count)]
        outputs = []
        for proc in procs:
            stdout, stderr = proc.communicate(timeout=120)
            self.assertEqual(proc.returncode, 0, stderr)
            outputs.append(json.loads(stdout))
        rounds = sorted(item["record"]["round"] for item in outputs)
        self.assertEqual(rounds, list(range(1, count + 1)), rounds)
        paths = {item["record"]["path"] for item in outputs}
        self.assertEqual(len(paths), count)
        listed = self.run_gate("--list-records", "--record-dir", self.record_dir, "--json")
        records = json.loads(listed.stdout)
        self.assertEqual(len(records), count)
        self.assertEqual(sorted(r["round"] for r in records), list(range(1, count + 1)))

    def test_multi_report_evidence_union(self):
        # 第二份报告只覆盖静态检查（无编译覆盖），与第一份完整报告合并后覆盖齐全
        static_only, _ = write_check_report(os.path.join(self.tmp, "static-only"),
                                            build_exit=None, build_log="")
        with open(static_only, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
        doc["checks"] = [c for c in doc["checks"] if c["name"] == "checkpatch"]
        doc["coverage"] = {"compile": False, "static": True}
        doc["complete"] = True
        doc["ok"] = False
        only = write(os.path.join(self.tmp, "static-only-2.json"), json.dumps(doc))
        run = self.run_gate("--check-report", self.report, "--check-report", only,
                            "--no-record", "--json")
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        data = json.loads(run.stdout)
        self.assertEqual(len(data["evidence"]["reports"]), 2)
        self.assertEqual(data["evidence"]["coverage"], {"compile": True, "static": True})


if __name__ == "__main__":
    unittest.main()
