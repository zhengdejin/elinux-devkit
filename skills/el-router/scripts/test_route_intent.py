import subprocess
import sys
import unittest
import os

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import route_intent as ri  # noqa: E402


class TestRouteIntent(unittest.TestCase):
    def score(self, text, files=None):
        return ri.score_text(text, files)

    def test_vis_only(self):
        r = self.score("画一下 I2C probe 的调用时序，内核 6.1。")
        self.assertEqual(r["decision"], "single")
        self.assertEqual(r["order"], ["VIS"])
        self.assertIn("画一下", r["vis_trigger"])

    def test_kan_negative_vis(self):
        r = self.score("追一下 tcp_v4_connect 的调用链，不用画图，文字说清楚就行。")
        self.assertEqual(r["decision"], "single")
        self.assertEqual(r["order"], ["KAN"])
        self.assertTrue(r["vis_negative"])

    def test_bug_plus_vis(self):
        r = self.score("分析这个崩溃并做成一页报告\nUnable to handle kernel NULL pointer dereference at virtual address 10\nInternal error: Oops: 96000005 [#1]")
        self.assertEqual(r["order"], ["BUG", "VIS"])

    def test_clarify_ambiguous(self):
        r = self.score("这个驱动有问题")
        self.assertEqual(r["decision"], "clarify")

    def test_review_commit(self):
        r = self.score("审查一下上个提交")
        self.assertEqual(r["order"], ["REV"])

    def test_bug_fix_multi(self):
        r = self.score("分析这个崩溃并修复")
        self.assertIn("BUG", r["order"])
        self.assertIn("DRV", r["order"])
        self.assertEqual(r["decision"], "multi")

    def test_patent(self):
        r = self.score("我们做了 xx 优化，能申请专利吗")
        self.assertIn("PAT", r["order"])

    def test_bsp_plus_vis(self):
        r = self.score("启动时卡在 Starting kernel，画个流程图帮我看看")
        self.assertEqual(r["order"][0], "BSP")
        self.assertEqual(r["order"][-1], "VIS")

    def test_file_features(self):
        # 文件特征 +3；单靠文件特征低于阈值，配合关键词达到阈值（按 intent-patterns 第 3 节）
        r = self.score("review foo.patch", [])
        self.assertIn("REV", r["order"])
        r2 = self.score("帮我看看这个补丁", ["foo.patch"])
        self.assertGreater(r2["scores"]["REV"], 0)

    def test_opt_slow(self):
        r = self.score("启动要 9 秒，太慢")
        self.assertEqual(r["order"], ["OPT"])

    def test_cli_json(self):
        p = subprocess.run([sys.executable, os.path.join(HERE, "route_intent.py"),
                            "tcp_v4_connect 怎么实现的", "--json"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('"KAN"', p.stdout)
        self.assertIn("elinux-kernel-analyze", p.stdout)

    def test_cli_stdin(self):
        p = subprocess.run([sys.executable, os.path.join(HERE, "route_intent.py")],
                           input="画一下 probe 时序", capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("VIS", p.stdout)

    def test_workflow_recommend(self):
        r = self.score("分析这个崩溃并修复")
        self.assertIn("W1", ri.recommend_workflow(r["order"], "分析这个崩溃并修复"))

    def test_strong_bug_plus_weak_fix_triggers_w1(self):
        text = "粘贴 Oops + 修一下：Unable to handle kernel NULL pointer dereference at virtual address 00000018，帮我修复"
        r = self.score(text)
        self.assertEqual(r["decision"], "multi")
        self.assertIn("BUG", r["order"])
        self.assertIn("DRV", r["order"])
        self.assertIn("W1", ri.recommend_workflow(r["order"], text))

    def test_deadlock_interview_triggers_w6(self):
        text = "根据这次死锁问题出几道面试题"
        r = self.score(text)
        self.assertEqual(r["decision"], "multi")
        self.assertEqual(r["order"], ["BUG", "INT"])
        self.assertIn("W6", ri.recommend_workflow(r["order"], text))

    def test_userspace_out_of_scope(self):
        r = self.score("我们用 Qt 写了个 Web 业务逻辑界面卡顿")
        self.assertEqual(r["decision"], "out_of_scope")

    # ---- 审计 P2-14：intent-patterns 第 4 节易混淆场景表逐行回归 ----
    def test_documented_confusing_cases_table(self):
        cases = {
            "帮我看看这段代码": ["REV"],
            "帮我看看这段代码为什么这么慢": ["OPT"],
            "这段代码偶尔会崩": ["BUG", "REV"],
            "审查一下上个提交": ["REV"],
            "审查上一个提交": ["REV"],
            "帮我看看这段代码，有没有什么问题": ["REV"],
            "帮我看下这段代码的性能": ["OPT"],
            "追一下这个调用链": ["KAN"],
            "画一下这个调用链": ["KAN", "VIS"],
            "分析这个崩溃并做成一页报告": ["BUG", "VIS"],
            "启动时卡在 Starting kernel，画个流程图帮我看看": ["BSP", "VIS"],
            "根据这个bug出几道面试题": ["BUG", "INT"],
            "根据这次死锁问题出几道面试题": ["BUG", "INT"],
            "把 4.19 的驱动移植到 6.1": ["DRV"],
            "移植完编译报错": ["DRV"],
            "我们做了 xx 优化，能申请专利吗": ["PAT"],
            "这个设备树节点怎么写": ["DRV"],
            "tcp_v4_connect 怎么实现的": ["KAN"],
            "画一下 I2C probe 的调用时序": ["VIS"],
            "分析这个崩溃并修复": ["BUG", "DRV", "REV"],
            "启动要 9 秒，太慢": ["OPT"],
            "写个驱动": ["DRV", "REV"],
            "分析这个崩溃，做成架构图": ["BUG", "VIS"],
            "别画图，直接分析这个崩溃": ["BUG"],
            "合并前帮我 review 这个 patch": ["REV"],
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self.score(text)["order"], expected)

    # ---- 审计 P1-10 / P2-16：按依赖排序 + 工作流阶段一致性 ----
    def test_dependency_order_beats_score(self):
        r = self.score("请审查这个驱动，并修复崩溃")
        self.assertEqual(r["order"], ["BUG", "DRV", "REV"])
        self.assertIn("W1", r["workflow"])
        self.assertEqual(r["workflow_stages"], ["BUG", "DRV", "REV"])
        self.assertEqual(r["order"][0], "BUG")  # 不能先实施/审查后诊断

        r = self.score("帮我 review 一下这个驱动再修复崩溃")
        self.assertEqual(r["order"], ["BUG", "DRV", "REV"])
        self.assertIn("W1", r["workflow"])

    def test_w1_adds_review_stage(self):
        for text in ("分析这个崩溃并修复", "Internal error: Oops\n修一下"):
            with self.subTest(text=text):
                r = self.score(text)
                self.assertEqual(r["order"], ["BUG", "DRV", "REV"])
                self.assertIn("W1", r["workflow"])
                self.assertEqual(r["workflow_stages"], ["BUG", "DRV", "REV"])
                self.assertIn("W1", ri.recommend_workflow(r["order"], text))

    def test_w2_measurement_first_and_full_opt_keywords(self):
        for text in ("性能问题并修复驱动", "把 A 驱动移植到 6.1 并优化启动时间"):
            with self.subTest(text=text):
                r = self.score(text)
                self.assertEqual(r["order"], ["OPT", "DRV", "REV"])
                self.assertIn("W2", r["workflow"])
                self.assertEqual(r["workflow_stages"], ["OPT", "DRV", "REV", "OPT"])
                self.assertEqual(r["order"][0], "OPT")
                self.assertIn("W2", ri.recommend_workflow(r["order"], text))
        r = self.score("驱动性能太差，帮我改一下")
        self.assertIn("OPT", r["order"])
        self.assertEqual(r["order"][0], "OPT")
        self.assertIn("W2", r["workflow"])

    def test_workflow_first_stage_is_order_head(self):
        # 同时含性能与故障诉求时，推荐 W1 就必须先诊断（即使 OPT 得分更高）
        r = self.score("帮我优化启动时间并修复内核崩溃")
        self.assertIn("W1", r["workflow"])
        self.assertEqual(r["order"][0], "BUG")
        self.assertIn("OPT", r["order"])
        # W2 必须以测量/分析（OPT）开头
        r = self.score("写个驱动并优化启动时间")
        self.assertIn("W2", r["workflow"])
        self.assertEqual(r["order"][0], "OPT")
        self.assertEqual(r["workflow_stages"][0], "OPT")

    def test_w3_only_new_driver_and_light_selfcheck(self):
        r = self.score("写个驱动")
        self.assertEqual(r["order"], ["DRV", "REV"])
        self.assertIn("W3", r["workflow"])
        self.assertEqual(r["workflow_stages"], ["DRV", "REV", "DRV"])
        self.assertIn("自检", r["note"])
        self.assertIn("轻量", r["note"])
        self.assertIn("W3", ri.recommend_workflow(r["order"], "写个驱动"))

        r = self.score("写个驱动 review 一下")
        self.assertIn("W3", r["workflow"])
        self.assertEqual(r["order"], ["DRV", "REV"])

        # 审查旧提交后修复不是"新驱动开发"，不得误推荐 W3
        for text in ("审查上个提交然后修复", "审查上一个提交，然后修复", "把 4.19 的驱动移植到 6.1"):
            with self.subTest(text=text):
                r = self.score(text)
                self.assertNotIn("W3", r["workflow"])
                self.assertNotIn("W3", ri.recommend_workflow(r["order"], text))

    # ---- 审计 P2-15：VIS 否定、逗号共现、near 自满足、out_of_scope 误杀 ----
    def test_vis_negative_variants(self):
        for text in (
            "别画图，帮我分析这个崩溃并修复",
            "别画时序图，帮我分析这个崩溃并修复",
            "不要架构图，帮我分析这个崩溃并修复",
            "不要做页面，帮我分析这个崩溃并修复",
            "无需图，帮我分析这个崩溃并修复",
            "不用画图，帮我分析这个崩溃并修复",
            "不做可视化，帮我分析这个崩溃并修复",
            "只要文字，别画图，帮我分析这个崩溃",
        ):
            with self.subTest(text=text):
                r = self.score(text)
                self.assertTrue(r["vis_negative"])
                self.assertNotIn("VIS", r["order"])
                self.assertNotIn("VIS", r["candidates"])
                self.assertNotIn("VIS", r["vis_trigger"])
                self.assertIn("BUG", r["order"])

        r = self.score("别画图，直接分析这个崩溃")
        self.assertEqual(r["order"], ["BUG"])
        self.assertTrue(r["vis_negative"])

        r = self.score("不要图，只给我文字")
        self.assertTrue(r["vis_negative"])
        self.assertEqual(r["decision"], "clarify")

    def test_vis_comma_cooccurrence_keeps_bug(self):
        r = self.score("分析这个崩溃，做成架构图")
        self.assertEqual(r["order"], ["BUG", "VIS"])
        self.assertEqual(r["decision"], "multi")

    def test_call_trace_near_cannot_self_satisfy(self):
        for text in ("Call trace: foo bar baz", "Call trace: 是什么意思"):
            with self.subTest(text=text):
                r = self.score(text)
                self.assertNotIn("BUG", r["order"])
                self.assertEqual(r["decision"], "clarify")
        r = self.score("BUG: KASAN: slab-use-after-free\nCall trace:\n foo")
        self.assertIn("BUG", r["order"])
        r = self.score("WARNING: CPU: 0 PID: 1 at drivers/foo.c:1\nCall Trace:\n foo")
        self.assertIn("BUG", r["order"])

    def test_out_of_scope_not_killed_by_web_or_qt_substring(self):
        r = self.score("板子上跑 Web 服务时 panic，帮我看下")
        self.assertNotEqual(r["decision"], "out_of_scope")
        self.assertIn("BUG", r["order"])
        for text in ("用 Qt 写了个界面，程序崩溃了",
                     "用 Qt 写了个 Web 业务逻辑界面卡顿",
                     "这次网络抖动导致的业务逻辑 panic 怎么排查"):
            with self.subTest(text=text):
                self.assertEqual(self.score(text)["decision"], "out_of_scope")
        # 明确要求画图时 VIS 仍可用（out_of_scope 不吞掉显式 VIS）
        r = self.score("用 Qt 画个架构图")
        self.assertEqual(r["order"], ["VIS"])
        self.assertNotEqual(r["decision"], "out_of_scope")

    def test_w6_bug_keyword_link(self):
        r = self.score("根据这个bug出几道面试题")
        self.assertEqual(r["order"], ["BUG", "INT"])
        self.assertIn("W6", r["workflow"])
        self.assertEqual(r["decision"], "multi")

    def test_weak_fix_request_promotes_dr_from_oops(self):
        for text in ("Internal error: Oops\n修一下",
                     "Unable to handle kernel NULL pointer dereference at virtual address 0000000000000018\n修一下"):
            with self.subTest(text=text):
                r = self.score(text)
                self.assertEqual(r["order"], ["BUG", "DRV", "REV"])
                self.assertIn("W1", r["workflow"])

    def test_workflow_stages_json_field(self):
        r = self.score("分析这个崩溃并修复")
        self.assertEqual(r["workflow_stages"], ["BUG", "DRV", "REV"])
        # CLI --json 输出包含结构化工作流字段
        p = subprocess.run([sys.executable, os.path.join(HERE, "route_intent.py"),
                            "分析这个崩溃并修复", "--json"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('"workflow_stages"', p.stdout)
        self.assertIn('"workflow"', p.stdout)


if __name__ == "__main__":
    unittest.main()
