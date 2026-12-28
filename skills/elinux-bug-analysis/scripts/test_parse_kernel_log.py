#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""parse_kernel_log.py 回归测试：独立 WARNING、x86 address、VA_BITS、架构 refs。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import parse_kernel_log as pkl  # noqa: E402


WARN_FOO = [
    "[    1.000000] WARNING: CPU: 0 PID: 10 at drivers/foo.c:123 foo_warn+0x10/0x20",
    "[    1.000001] CPU: 0 PID: 10 Comm: worker Not tainted 6.1.0 #1",
    "[    1.000002] Call Trace:",
    "[    1.000003]  foo_warn+0x10/0x20",
    "[    1.000004] ---[ end trace 1111111111111111 ]---",
]
WARN_BAR = [
    "[    1.000005] WARNING: CPU: 1 PID: 20 at drivers/bar.c:456 bar_warn+0x30/0x40",
    "[    1.000006] CPU: 1 PID: 20 Comm: worker Not tainted 6.1.0 #1",
    "[    1.000007] Call Trace:",
    "[    1.000008]  bar_warn+0x30/0x40",
    "[    1.000009] ---[ end trace 2222222222222222 ]---",
]

X86_NULL = [
    "[   12.345678] BUG: kernel NULL pointer dereference, address: 0000000000000010",
    "[   12.345679] #PF: supervisor read access in kernel mode",
    "[   12.345680] #PF: error_code(0x0000) - not-present page",
    "[   12.345681] Oops: 0000 [#1] PREEMPT SMP NOPTI",
    "[   12.345682] CPU: 0 PID: 123 Comm: insmod Tainted: G           O       6.8.0-rc1 #1",
    "[   12.345683] Hardware name: QEMU Standard PC",
    "[   12.345684] RIP: 0010:foo_read+0x10/0x20 [foo]",
    "[   12.345687] RAX: 0000000000000000 RBX: ffff888100000000 RCX: 0000000000000000",
    "[   12.345688] Call Trace:",
    "[   12.345690]  foo_probe+0x30/0x60 [foo]",
    "[   12.345694] ---[ end trace 0000000000000000 ]---",
]

RISCV = [
    "[    1.000000] Unable to handle kernel NULL pointer dereference at virtual address 0000000000000010",
    "[    1.000001] epc : riscv_foo+0x10/0x20 [foo]",
    "[    1.000002] ra : riscv_caller+0x20/0x40",
    "[    1.000003] Call Trace:",
    "[    1.000004]  riscv_foo+0x10/0x20 [foo]",
    "[    1.000005] ---[ end trace 0000000000000000 ]---",
]


def arm64_oops_log(addr, va_line=None):
    lines = []
    if va_line:
        lines.append(va_line)
    lines += [
        "[    1.000000] Unable to handle kernel paging request at virtual address " + addr,
        "[    1.000001] Mem abort info:",
        "[    1.000002]   ESR = 0x0000000096000004",
        "[    1.000003]   EC = 0x25: DABT (current EL), IL = 32 bits",
        "[    1.000004]   SET = 0, FnV = 0",
        "[    1.000005]   EA = 0, S1PTW = 0",
        "[    1.000006]   FSC = 0x04: level 0 translation fault",
        "[    1.000007] Data abort info:",
        "[    1.000008] Internal error: Oops: 0000000096000004 [#1] PREEMPT SMP",
        "[    1.000009] CPU: 0 PID: 1 Comm: init Not tainted 6.8.0 #1",
        "[    1.000010] Hardware name: QEMU",
        "[    1.000011] pstate: 60400005 (nZCv daif +PAN -UAO -TCO -DIT -SSBS BTYPE=--)",
        "[    1.000012] pc : foo+0x10/0x20",
        "[    1.000013] lr : bar+0x20/0x40",
        "[    1.000014] Call trace:",
        "[    1.000015]  foo+0x10/0x20",
        "[    1.000016]  bar+0x20/0x40",
        "[    1.000017] ---[ end trace 0000000000000000 ]---",
    ]
    return lines


class TestIndependentWarnings(unittest.TestCase):
    def test_two_warnings_with_end_markers_are_two_incidents(self):
        res = pkl.analyze(WARN_FOO + WARN_BAR)
        self.assertEqual(res["incident_count"], 2)
        self.assertEqual([inc["info"]["warn_at"][0] for inc in res["incidents"]],
                         ["drivers/foo.c:123", "drivers/bar.c:456"])
        self.assertEqual(res["first"]["info"]["warn_at"][0], "drivers/foo.c:123")

    def test_repeated_report_header_splits_even_without_end_marker(self):
        # 第二条 WARNING 距第一条仅 3 行且没有 end trace，也必须是独立事故
        log = [
            "[    1.000000] WARNING: CPU: 0 PID: 10 at drivers/foo.c:123 foo_warn+0x10/0x20",
            "[    1.000001] Call Trace:",
            "[    1.000002]  foo_warn+0x10/0x20",
            "[    1.000003] WARNING: CPU: 1 PID: 20 at drivers/bar.c:456 bar_warn+0x30/0x40",
            "[    1.000004] Call Trace:",
            "[    1.000005]  bar_warn+0x30/0x40",
        ]
        res = pkl.analyze(log)
        self.assertEqual(res["incident_count"], 2)
        self.assertEqual([inc["events"][0]["key"] for inc in res["incidents"]],
                         ["warning", "warning"])
        self.assertEqual(res["incidents"][1]["info"]["warn_at"][0], "drivers/bar.c:456")

    def test_warning_extract_keeps_only_its_own_location(self):
        res = pkl.analyze(WARN_FOO + WARN_BAR)
        self.assertNotIn("bar_warn", str(res["first"]["info"]["warn_at"]))
        self.assertEqual(res["incidents"][1]["info"]["warn_at"][0], "drivers/bar.c:456")


class TestX86Address(unittest.TestCase):
    def test_modern_x86_null_deref_address_is_extracted_and_classified(self):
        res = pkl.analyze(X86_NULL)
        inc = res["first"]
        self.assertEqual(inc["cat"], "oops")
        info = inc["info"]
        self.assertEqual(info["arch"], "x86")
        self.assertEqual(info["fault_addr"], 0x10)
        self.assertEqual(info["fault_addr_class"]["kind"], "null_offset")
        self.assertEqual(info["pc"]["func"], "foo_read")

    def test_x86_for_address_variant_still_parses(self):
        log = [
            "[    1.000000] BUG: unable to handle page fault for address: ffffffff81000000",
            "[    1.000001] #PF: supervisor read access in kernel mode",
            "[    1.000002] Oops: 0000 [#1] PREEMPT SMP NOPTI",
            "[    1.000003] RIP: 0010:foo_read+0x10/0x20",
            "[    1.000004] Call Trace:",
            "[    1.000005]  foo_probe+0x30/0x60",
        ]
        info = pkl.analyze(log)["first"]["info"]
        self.assertEqual(info["arch"], "x86")
        self.assertEqual(info["fault_addr"], 0xFFFFFFFF81000000)
        self.assertEqual(info["fault_addr_class"]["kind"], "kernel")

    def test_cr2_is_a_fallback_address(self):
        log = ["[    1.000000] BUG: kernel NULL pointer dereference",
               "[    1.000001] RIP: 0010:foo_read+0x10/0x20",
               "[    1.000002] CR2: 0000000000000020"]
        info = pkl.analyze(log)["first"]["info"]
        self.assertEqual(info["fault_addr"], 0x20)


class TestArchitectureRefs(unittest.TestCase):
    def test_riscv_does_not_fall_back_to_arm64_anatomy(self):
        inc = pkl.analyze(RISCV)["first"]
        self.assertEqual(inc["info"]["arch"], "riscv")
        self.assertNotIn("oops-anatomy-arm64.md", inc["refs"])
        self.assertIn("bug-pattern-library.md", inc["refs"])

    def test_x86_does_not_fall_back_to_arm64_anatomy(self):
        inc = pkl.analyze(X86_NULL)["first"]
        self.assertEqual(inc["info"]["arch"], "x86")
        self.assertNotIn("oops-anatomy-arm64.md", inc["refs"])

    def test_arm64_still_gets_arm64_anatomy(self):
        inc = pkl.analyze(arm64_oops_log("0000000000000010"))["first"]
        self.assertEqual(inc["info"]["arch"], "arm64")
        self.assertIn("oops-anatomy-arm64.md", inc["refs"])


class TestArm64VaBits(unittest.TestCase):
    def test_arm64_oops_stays_one_incident(self):
        res = pkl.analyze(arm64_oops_log("0000000000000010", "[    0.000000] arm64: VA_BITS=48"))
        self.assertEqual(res["incident_count"], 1)
        self.assertEqual(res["first"]["cat"], "oops")

    def test_52bit_log_address_is_kernel(self):
        res = pkl.analyze(arm64_oops_log("fff0000000000000", "[    0.000000] arm64: VA_BITS=52"))
        cls = res["first"]["info"]["fault_addr_class"]
        self.assertEqual(cls["kind"], "kernel")
        self.assertEqual(res["first"]["info"]["esr_decoded"]["far"]["kind"], "kernel")

    def test_missing_va_bits_marks_unknown_instead_of_noncanonical(self):
        res = pkl.analyze(arm64_oops_log("fff0000000000000"))
        self.assertEqual(res["first"]["info"]["fault_addr_class"]["kind"], "unknown")

    def test_39bit_config_makes_1tb_address_noncanonical(self):
        res = pkl.analyze(arm64_oops_log("0000010000000000", "[    0.000000] CONFIG_ARM64_VA_BITS=39"))
        self.assertEqual(res["first"]["info"]["fault_addr_class"]["kind"], "noncanonical")

    def test_48bit_config_makes_1tb_address_user(self):
        res = pkl.analyze(arm64_oops_log("0000010000000000", "[    0.000000] 48-bit VA"))
        self.assertEqual(res["first"]["info"]["fault_addr_class"]["kind"], "user")

    def test_explicit_va_bits_argument_overrides_missing_log_line(self):
        res = pkl.analyze(arm64_oops_log("fff0000000000000"), va_bits=52)
        self.assertEqual(res["first"]["info"]["fault_addr_class"]["kind"], "kernel")

    def test_detect_va_bits_formats(self):
        self.assertEqual(pkl.detect_va_bits(["irrelevant", "arm64: VA_BITS=39"]), 39)
        self.assertEqual(pkl.detect_va_bits(["CONFIG_ARM64_VA_BITS=52"]), 52)
        self.assertEqual(pkl.detect_va_bits(["CONFIG_ARM64_VA_BITS_48=y"]), 48)
        self.assertEqual(pkl.detect_va_bits(["uses 39-bit VA layout"]), 39)
        self.assertEqual(pkl.detect_va_bits(["address sizes : 48 bits physical, 48 bits virtual"]), 48)
        self.assertIsNone(pkl.detect_va_bits(["nothing here"]))


if __name__ == "__main__":
    unittest.main()
