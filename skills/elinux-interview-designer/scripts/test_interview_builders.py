#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""interview 构建器回归测试（审计 P1-13 / P2-19 / P2-20 / P2-21）。

运行（在套件根或任意目录都可以；不写入套件目录）：

    set PYTHONDONTWRITEBYTECODE=1
    set PYTHONPYCACHEPREFIX=%TEMP%\\eldk-pycache
    set ELDK_TEST_TMPDIR=%TEMP%\\eldk-interview-tests   # 可选：受限环境下改到可写目录
    python -m unittest discover -s skills/elinux-interview-designer/scripts -p "test_interview_builders.py" -v

依赖：Python 3.9+、openpyxl（套件自带 Python 环境已含）。所有临时产物用
tempfile.TemporaryDirectory 创建，测试结束自动删除；不依赖 Excel，也不需要重算公式。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import openpyxl  # noqa: E402

from interview_schema import (  # noqa: E402
    DEFAULT_SCORECARDS,
    TRACK_ACCENTS,
    TRACKS,
    SchemaError,
    normalize_interview,
)


def base_data(track="bsp", scorecard=True):
    data = {
        "meta": {
            "track": track,
            "candidate": "测试候选人甲",
            "position": "嵌入式 Linux 工程师",
            "level": "3-5年",
            "date": "2026-12-25",
            "duration_min": 60,
            "resume_summary": "用于构建器验证的合成数据。",
            "focus": ["内核", "安全"],
        },
        "anchors": [
            {"id": "A1", "source": "合成项目", "quote": "实现一个演示功能",
             "tech": ["Linux"], "note": "验证边界"},
        ],
        "sections": [
            {
                "title": "一、测试题",
                "desc": "四种难度",
                "questions": [
                    {
                        "id": "Q1", "domain": "基础域", "difficulty": "基础",
                        "kind": "实操", "anchor": "A1",
                        "hands_on": {"env": "Linux", "task": "ls", "expect": "输出目录"},
                        "question": "基础题？", "intent": "检查基础。",
                        "key_points": ["要点一", "要点二", "要点三"],
                        "answer": "参考答案 `code`。",
                        "followups": ["追问一", "追问二"],
                        "bonus": ["主动回答"], "red_flags": ["明显错误"],
                    },
                    {
                        "id": "Q2", "domain": "内核域", "difficulty": "中",
                        "kind": "概念",
                        "question": "中等题？",
                        "intent": "检查原理。",
                        "key_points": ["要点一", "要点二", "要点三"],
                        "answer": "答案。",
                    },
                    {
                        "id": "Q3", "domain": "安全域", "difficulty": "困难",
                        "kind": "攻击面",
                        "question": "困难题？",
                        "intent": "检查纵深。",
                        "key_points": ["要点一"],
                        "answer": "答案。",
                        "attack": "攻击路径",
                        "defense": "检测与修复",
                    },
                    {
                        "id": "Q4", "domain": "综合域", "difficulty": "开放",
                        "kind": "设计",
                        "question": "开放题？",
                        "intent": "检查权衡。",
                        "key_points": ["开放要点"],
                        "answer": "开放参考答案。",
                    },
                ],
            }
        ],
    }
    if scorecard:
        data["scorecard"] = [
            {"dim": "正确性", "weight": 40},
            {"dim": "深度", "weight": 30},
            {"dim": "实践", "weight": 20},
            {"dim": "表达", "weight": 10},
        ]
    return data


class BuilderTestCase(unittest.TestCase):
    def setUp(self):
        # 不用 tempfile.TemporaryDirectory：其 0o700 mkdtemp 在受限 Windows 沙箱里
        # 可能无法再写入；普通 mkdir 的目录可写，且仍放在系统临时目录/可覆盖根下。
        _base = Path(os.environ.get("ELDK_TEST_TMPDIR") or tempfile.gettempdir())
        _base.mkdir(parents=True, exist_ok=True)
        self.tmp = _base / ("eldk-interview-test-" + uuid.uuid4().hex[:10])
        self.tmp.mkdir()
        self.out = self.tmp / "nested" / "deep"
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.env = os.environ.copy()
        self.env["PYTHONDONTWRITEBYTECODE"] = "1"
        self.env["PYTHONPYCACHEPREFIX"] = str(self.tmp / "pycache")
        self.env["PYTHONIOENCODING"] = "utf-8"
        self.env["PYTHONUTF8"] = "1"

    def write_json(self, data, name="interview.json"):
        p = self.tmp / name
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return p

    def run_script(self, script, *args, cwd=None):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / script), *map(str, args)],
            cwd=str(cwd or self.tmp), env=self.env,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )

    # ── 正常路径 ───────────────────────────────────────────────
    def test_build_html_and_xlsx_valid_autocreate_dirs(self):
        src = self.write_json(base_data())
        html = self.out / "a" / "interview.html"
        r = self.run_script("build_html.py", src, "-o", html)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(html.is_file())
        self.assertIn("Q1", html.read_text(encoding="utf-8"))

        xlsx = self.out / "b" / "interview.xlsx"
        r = self.run_script("build_xlsx.py", src, "-o", xlsx)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(xlsx.is_file())
        wb = openpyxl.load_workbook(xlsx)
        self.assertEqual(wb.sheetnames, ["面试记录", "参考答案", "评分卡", "面试总结"])
        ws = wb["面试记录"]
        self.assertEqual([ws.cell(row, 1).value for row in range(6, 10)],
                         ["Q1", "Q2", "Q3", "Q4"])
        wc = wb["评分卡"]
        self.assertEqual([wc.cell(row, 1).value for row in range(4, 8)],
                         ["正确性", "深度", "实践", "表达"])
        self.assertEqual(sum(wc.cell(row, 2).value for row in range(4, 8)), 100)

    def test_default_scorecard_injected_by_track(self):
        for track, dims in DEFAULT_SCORECARDS.items():
            data = base_data(track=track, scorecard=False)
            with self.subTest(track=track):
                self.assertNotIn("scorecard", data)
                normalized = normalize_interview(data)
                self.assertEqual(normalized["scorecard"], dims)
                self.assertNotIn("scorecard", data)  # 不修改调用方数据

                src = self.write_json(data, f"{track}.json")
                html = self.tmp / f"{track}.html"
                r = self.run_script("build_html.py", src, "-o", html)
                self.assertEqual(r.returncode, 0, r.stderr)
                text = html.read_text(encoding="utf-8")
                self.assertIn(":root{--track:%s}" % TRACK_ACCENTS[track], text)
                self.assertIn(dims[0]["dim"], text)

                xlsx = self.tmp / f"{track}.xlsx"
                r = self.run_script("build_xlsx.py", src, "-o", xlsx)
                self.assertEqual(r.returncode, 0, r.stderr)
                wc = openpyxl.load_workbook(xlsx)["评分卡"]
                self.assertEqual([wc.cell(row, 1).value for row in range(4, 9)],
                                 [d["dim"] for d in dims])

    def test_default_scorecards_are_valid(self):
        self.assertEqual(set(DEFAULT_SCORECARDS), set(TRACKS))
        self.assertEqual(set(TRACK_ACCENTS), set(TRACKS))
        for track, dims in DEFAULT_SCORECARDS.items():
            self.assertEqual(sum(d["weight"] for d in dims), 100, track)
            self.assertEqual(len({d["dim"] for d in dims}), len(dims), track)

    # ── schema 负例：HTML/XLSX 都必须失败且不落盘 ───────────────
    def test_schema_negative_cases_fail_without_output(self):
        mutations = {
            "unknown-track": lambda d: d["meta"].__setitem__("track", "unknown-track"),
            "bad-difficulty": lambda d: d["sections"][0]["questions"][0].__setitem__(
                "difficulty", "入门"),
            "negative-weight": lambda d: d["scorecard"][0].__setitem__("weight", -50),
            "string-weight": lambda d: d["scorecard"][0].__setitem__("weight", "abc"),
            "weight-sum-not-100": lambda d: d["scorecard"][0].__setitem__("weight", 10),
            "duplicate-question-id": lambda d: d["sections"][0]["questions"][1].__setitem__(
                "id", "Q1"),
            "empty-question-id": lambda d: d["sections"][0]["questions"][0].__setitem__(
                "id", ""),
            "bad-kind": lambda d: d["sections"][0]["questions"][0].__setitem__(
                "kind", "随便"),
            "missing-answer": lambda d: d["sections"][0]["questions"][0].pop("answer"),
            "missing-key-points": lambda d: d["sections"][0]["questions"][0].pop(
                "key_points"),
            "attack-without-defense": lambda d: d["sections"][0]["questions"][0].__setitem__(
                "attack", "只有攻击面没有防御"),
            "duplicate-anchor-id": lambda d: d["anchors"].append(dict(d["anchors"][0])),
            "bad-anchor-ref": lambda d: d["sections"][0]["questions"][0].__setitem__(
                "anchor", "A999"),
            "bool-weight": lambda d: d["scorecard"][0].__setitem__("weight", True),
            "negative-time": lambda d: d["sections"][0]["questions"][0].__setitem__(
                "time_min", -1),
        }
        for name, mutate in mutations.items():
            data = base_data()
            mutate(data)
            with self.subTest(case=name, mode="normalize"):
                with self.assertRaises(SchemaError, msg=f"{name} 应被 schema 拒绝"):
                    normalize_interview(data)

        # CLI 层：代表性负例必须非零退出且失败前不创建输出文件
        for name in ("unknown-track", "bad-difficulty", "string-weight",
                     "duplicate-question-id"):
            data = base_data()
            mutations[name](data)
            src = self.write_json(data, f"bad-{name}.json")
            for builder, suffix in (("build_html.py", ".html"), ("build_xlsx.py", ".xlsx")):
                out = self.tmp / "must-not-exist" / f"{name}{suffix}"
                with self.subTest(case=name, builder=builder):
                    r = self.run_script(builder, src, "-o", out)
                    self.assertNotEqual(r.returncode, 0,
                                        f"{name} 应被 {builder} 拒绝")
                    self.assertIn("schema", r.stderr.lower())
                    self.assertFalse(out.exists(),
                                     f"{name} 失败后不应产生输出 {out}")

    def test_non_dict_top_level_fails(self):
        src = self.write_json([1, 2, 3], "list.json")
        r = self.run_script("build_html.py", src, "-o", self.tmp / "x.html")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("schema", r.stderr.lower())
        with self.assertRaises(SchemaError):
            normalize_interview(["not", "a", "dict"])

    # ── P2-20：<script> 内嵌数据安全序列化 ─────────────────────
    def test_html_script_safe_serialization(self):
        data = base_data()
        evil = "</script><script>window.__auditXss=1</script>\u2028\u2029<!--"
        data["meta"]["candidate"] = evil
        data["sections"][0]["questions"][0]["question"] = "题面 " + evil
        src = self.write_json(data, "xss.json")
        out = self.tmp / "xss.html"
        r = self.run_script("build_html.py", src, "-o", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        text = out.read_text(encoding="utf-8")
        # 只允许模板自带的 1 个 <script> / </script>，注入的标签必须被转义
        self.assertEqual(text.lower().count("<script"), 1)
        self.assertEqual(text.count("</script>"), 1)
        self.assertNotIn("</script><script>window.__auditXss=1</script>", text)
        self.assertIn("\\u003c/script\\u003e\\u003cscript\\u003ewindow.__auditXss=1\\u003c/script\\u003e",
                      text)
        self.assertIn("\\u2028\\u2029", text)
        # U+2028/U+2029 只限制在内联 <script> 内必须被转义（HTML 正文里只是无害字符）
        script_start = text.index("<script>")
        script_end = text.index("</script>", script_start)
        script = text[script_start:script_end]
        self.assertNotIn("\u2028", script)
        self.assertNotIn("\u2029", script)
        self.assertIn("\\u2028\\u2029", script)
        # HTML 正文（esc/inline/属性）同样不得带出裸标签
        self.assertNotIn("题面 </script>", text)

    # ── P1-13：merge 不读公式缓存，自己重算 ────────────────────
    def _graded_xlsx(self, name="cand.xlsx", candidate="测试候选人甲", grades=None,
                     scores=None):
        data = base_data()
        data["meta"]["candidate"] = candidate
        src = self.write_json(data, name + ".json")
        xlsx = self.tmp / name
        r = self.run_script("build_xlsx.py", src, "-o", xlsx)
        self.assertEqual(r.returncode, 0, r.stderr)
        wb = openpyxl.load_workbook(xlsx)
        ws, wc = wb["面试记录"], wb["评分卡"]
        for i, g in enumerate(grades if grades is not None else ["A", "B", "C", "D"]):
            ws.cell(6 + i, 8, g)
        for i, s in enumerate(scores if scores is not None else [4, 3, 2, 5]):
            wc.cell(4 + i, 3, s)
        wb.save(xlsx)
        return xlsx

    def test_merge_recomputes_without_formula_cache(self):
        # 新生成 + openpyxl 填入，从未经 Excel 重算：公式没有缓存值
        xlsx_a = self._graded_xlsx("a.xlsx", "候选人甲")
        cached = openpyxl.load_workbook(xlsx_a, data_only=True)["评分卡"]
        self.assertIsNone(cached["D8"].value)      # 加权总分公式无缓存
        self.assertIsNone(cached["D9"].value)      # 系统建议公式无缓存

        xlsx_b = self._graded_xlsx("b.xlsx", "候选人乙",
                                   grades=["A", "A", "A", "A"], scores=[5, 5, 5, 5])
        out = self.tmp / "merged" / "对比.xlsx"
        r = self.run_script("merge_xlsx.py", xlsx_a, xlsx_b, "-o", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(out.is_file())

        wb = openpyxl.load_workbook(out)
        ws = wb["总排名"]
        # (40*4+30*3+20*2+10*5)/100 = 3.4；乙=5.0 → 乙排第一
        self.assertEqual(ws["B2"].value, "候选人乙")
        self.assertAlmostEqual(ws["C2"].value, 5.0, places=4)
        self.assertEqual(ws["B3"].value, "候选人甲")
        self.assertAlmostEqual(ws["C3"].value, 3.4, places=4)
        self.assertEqual(ws["I3"].value, 4)        # 已评题数（4 题评级）
        wd = wb["知识域对比"]
        self.assertEqual(wd["A1"].value, "知识域")
        self.assertEqual(wd["B2"].value, 5.0)      # 基础域 A=5

    def test_merge_empty_domains_does_not_crash(self):
        # 只填评分卡分数、不填任何评级 → 所有 domains 为空
        xlsx = self._graded_xlsx("nograde.xlsx", scores=[5, 4, 3, 2])
        # 清掉刚填的评级
        wb = openpyxl.load_workbook(xlsx)
        ws = wb["面试记录"]
        for row in range(6, 10):
            ws.cell(row, 8).value = None
        wb.save(xlsx)

        out = self.tmp / "out" / "merge-nodomain.xlsx"
        r = self.run_script("merge_xlsx.py", xlsx, "-o", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(out.is_file())
        wb = openpyxl.load_workbook(out)
        self.assertEqual([s.title for s in wb.worksheets], ["总排名", "知识域对比"])
        self.assertEqual(wb["知识域对比"].max_row, 1)
        self.assertAlmostEqual(wb["总排名"]["C2"].value,
                               (40 * 5 + 30 * 4 + 20 * 3 + 10 * 2) / 100, places=4)
        self.assertEqual(wb["总排名"]["I2"].value, 0)

    def test_merge_missing_scores_is_explicit_error(self):
        # 只填评级、不填维度分 → 明确“缺分”，不得生成对比表
        xlsx = self._graded_xlsx("only-grades.xlsx", scores=[])
        out = self.tmp / "only-grades-out.xlsx"
        r = self.run_script("merge_xlsx.py", xlsx, "-o", out)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("缺分", r.stderr)
        self.assertIn("未生成对比总表", r.stderr)
        self.assertFalse(out.exists())

        # 只填部分维度分 → 报出未评维度
        xlsx2 = self._graded_xlsx("partial.xlsx", scores=[4, 3])
        out2 = self.tmp / "partial-out.xlsx"
        r = self.run_script("merge_xlsx.py", xlsx2, "-o", out2)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("缺分", r.stderr)
        self.assertIn("实践", r.stderr)
        self.assertFalse(out2.exists())

    def test_merge_invalid_grade_or_score_is_explicit_error(self):
        xlsx = self._graded_xlsx("badgrade.xlsx")
        wb = openpyxl.load_workbook(xlsx)
        wb["面试记录"]["H6"] = "F"
        wb.save(xlsx)
        r = self.run_script("merge_xlsx.py", xlsx, "-o", self.tmp / "badgrade-out.xlsx")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("非法评级", r.stderr)

        xlsx2 = self._graded_xlsx("badscore.xlsx", scores=[4, 3, 2, 9])
        r = self.run_script("merge_xlsx.py", xlsx2, "-o", self.tmp / "badscore-out.xlsx")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("评分应为 1-5", r.stderr)

    def test_merge_missing_sheet_is_explicit_error(self):
        xlsx = self._graded_xlsx("nosheet.xlsx")
        wb = openpyxl.load_workbook(xlsx)
        del wb["评分卡"]
        wb.save(xlsx)
        r = self.run_script("merge_xlsx.py", xlsx, "-o", self.tmp / "nosheet-out.xlsx")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("缺少工作表", r.stderr)

    def test_merge_does_not_trust_stale_formula_cache(self):
        # 把缓存里的“加权总分”改成 99，merge 仍应自己重算为 3.4
        xlsx = self._graded_xlsx("stale.xlsx")
        wb = openpyxl.load_workbook(xlsx)
        wb["评分卡"]["D8"] = "=99"   # 伪造公式/缓存，不应被 merge 采用
        wb.save(xlsx)
        out = self.tmp / "stale-out.xlsx"
        r = self.run_script("merge_xlsx.py", xlsx, "-o", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        wb2 = openpyxl.load_workbook(out)
        self.assertAlmostEqual(wb2["总排名"]["C2"].value, 3.4, places=4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
