#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""boot_time_analyze.py 回归测试：嵌套 initcall/probe 去重、空条目失败。"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boot_time_analyze as bta  # noqa: E402


PROBE_INITCALL = "\n".join([
    "[    0.100000] calling  foo_driver_init+0x0/0x120 @ 1",
    "[    0.110000] probe of foo-device returned 0 after 80000 usecs",
    "[    0.200000] initcall foo_driver_init+0x0/0x120 returned 0 after 100000 usecs",
    "[    0.300000] Freeing unused kernel memory: 1024K",
]) + "\n"

ORDINARY_DMESG = "\n".join([
    "[    0.100000] Linux version 6.1.0",
    "[    0.200000] Memory: 1024M",
]) + "\n"


class BootTimeTest(unittest.TestCase):
    def setUp(self):
        # 不用 tempfile.mkdtemp：它创建的目录在部分 Windows 沙箱里 ACL 不可写。
        self.tmp = os.path.join(tempfile.gettempdir(), "el-boottest-" + uuid.uuid4().hex)
        os.makedirs(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, name, text):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "argv", ["boot_time_analyze.py"] + argv):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = bta.main()
        return rc, out.getvalue(), err.getvalue()

    def test_nested_probe_duration_is_not_added_to_initcall_total(self):
        entries, timeline, first_ts, last_ts = bta.parse(self.write("boot.log", PROBE_INITCALL))
        bta.mark_nesting(entries)
        by_name = {e["name"]: e for e in entries}
        init = by_name["foo_driver_init"]
        probe = by_name["foo-device"]
        self.assertFalse(init["nested"])
        self.assertTrue(probe["nested"])
        self.assertEqual(probe["nested_in"], "foo_driver_init")
        self.assertEqual(init["self_ms"], 20.0)
        self.assertEqual(probe["self_ms"], 80.0)
        dedup_total = sum(e["duration_ms"] for e in entries if not e["nested"])
        raw_total = sum(e["duration_ms"] for e in entries)
        self.assertEqual(dedup_total, 100.0)
        self.assertEqual(raw_total, 180.0)

    def test_json_summary_uses_deduplicated_total(self):
        p = self.write("boot.log", PROBE_INITCALL)
        rc, out, err = self.run_main([p, "--json"])
        self.assertEqual(rc, 0, err)
        payload = json.loads(out)
        summary = payload["summary"]
        self.assertEqual(summary["entry_count"], 2)
        self.assertEqual(summary["top_level_entry_count"], 1)
        self.assertEqual(summary["nested_entry_count"], 1)
        self.assertEqual(summary["initcall_probe_total_ms"], 100.0)
        self.assertEqual(summary["all_entries_sum_ms"], 180.0)
        top = {e["name"]: e for e in payload["top"]}
        self.assertTrue(top["foo-device"]["nested"])
        self.assertEqual(top["foo-device"]["nested_in"], "foo_driver_init")
        self.assertEqual(top["foo_driver_init"]["self_ms"], 20.0)

    def test_probe_nested_in_probe_chain(self):
        log = "\n".join([
            "[    0.100000] calling  foo_driver_init+0x0/0x100 @ 1",
            "[    0.150000] probe of child-dev returned 0 after 20000 usecs",
            "[    0.200000] probe of parent-dev returned 0 after 70000 usecs",
            "[    0.250000] initcall foo_driver_init+0x0/0x100 returned 0 after 150000 usecs",
        ]) + "\n"
        p = self.write("chain.log", log)
        entries, _timeline, _first, _last = bta.parse(p)
        bta.mark_nesting(entries)
        by_name = {e["name"]: e for e in entries}
        self.assertEqual(by_name["child-dev"]["nested_in"], "parent-dev")
        self.assertEqual(by_name["parent-dev"]["nested_in"], "foo_driver_init")
        self.assertFalse(by_name["foo_driver_init"]["nested"])
        self.assertEqual(by_name["foo_driver_init"]["self_ms"], 80.0)
        self.assertEqual(by_name["parent-dev"]["self_ms"], 50.0)
        self.assertEqual(by_name["child-dev"]["self_ms"], 20.0)
        self.assertEqual(sum(e["duration_ms"] for e in entries if not e["nested"]), 150.0)

    def test_sequential_probes_are_not_nested_into_each_other(self):
        log = "\n".join([
            "[    0.100000] calling  a_init+0x0/0x100 @ 1",
            "[    0.200000] probe of a-dev returned 0 after 10000 usecs",
            "[    0.300000] initcall a_init+0x0/0x100 returned 0 after 200000 usecs",
            "[    0.400000] calling  b_init+0x0/0x100 @ 1",
            "[    0.500000] probe of b-dev returned 0 after 10000 usecs",
            "[    0.600000] initcall b_init+0x0/0x100 returned 0 after 200000 usecs",
        ]) + "\n"
        entries, _timeline, _first, _last = bta.parse(self.write("seq.log", log))
        bta.mark_nesting(entries)
        by_name = {e["name"]: e for e in entries}
        self.assertEqual(by_name["a-dev"]["nested_in"], "a_init")
        self.assertEqual(by_name["b-dev"]["nested_in"], "b_init")
        self.assertFalse(by_name["a_init"]["nested"])
        self.assertFalse(by_name["b_init"]["nested"])
        self.assertEqual(sum(e["duration_ms"] for e in entries if not e["nested"]), 400.0)

    def test_ordinary_dmesg_without_entries_exits_nonzero(self):
        p = self.write("ordinary.log", ORDINARY_DMESG)
        rc, out, err = self.run_main([p])
        self.assertEqual(rc, 1)
        self.assertIn("initcall", err)
        self.assertNotIn("合计耗时 0", out)

    def test_ordinary_dmesg_json_also_fails(self):
        p = self.write("ordinary.log", ORDINARY_DMESG)
        rc, out, err = self.run_main([p, "--json"])
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")
        self.assertIn("initcall", err)

    def test_empty_input_fails(self):
        p = self.write("empty.log", "")
        rc, _out, err = self.run_main([p])
        self.assertEqual(rc, 1)
        self.assertIn("未解析到", err)


if __name__ == "__main__":
    unittest.main()
