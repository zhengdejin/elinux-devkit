#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""esr_decode.py 的 VA_BITS 感知地址分类回归测试。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import esr_decode  # noqa: E402


class TestArm64VaBits(unittest.TestCase):
    def test_52bit_kernel_address_needs_actual_va_bits(self):
        addr = 0xFFF0000000000000
        # 没有实际 VA_BITS 时不能断言 noncanonical/user/kernel，只能 unknown
        self.assertEqual(esr_decode.classify_address(addr, 64)["kind"], "unknown")
        cls = esr_decode.classify_address(addr, 64, va_bits=52)
        self.assertEqual(cls["kind"], "kernel")
        self.assertEqual(cls["va_bits"], 52)

    def test_48bit_layout_marks_52bit_kernel_address_noncanonical(self):
        cls = esr_decode.classify_address(0xFFF0000000000000, 64, va_bits=48)
        self.assertEqual(cls["kind"], "noncanonical")

    def test_39bit_layout_does_not_treat_beyond_user_range_as_user(self):
        # 1TB: 超过 39-bit 用户上限，也低于 39-bit 内核基址 => 非规范地址
        self.assertEqual(esr_decode.classify_address(0x0000010000000000, 64, va_bits=39)["kind"],
                         "noncanonical")
        # 同一个地址在 48-bit 配置下才是用户地址
        self.assertEqual(esr_decode.classify_address(0x0000010000000000, 64, va_bits=48)["kind"],
                         "user")

    def test_39bit_user_and_kernel_regions(self):
        self.assertEqual(esr_decode.classify_address(0x0000007FFFFFFFFF, 64, va_bits=39)["kind"],
                         "user")
        linear = esr_decode.classify_address(0xFFFFFF8000000000, 64, va_bits=39)
        self.assertEqual(linear["kind"], "kernel")
        self.assertIn("线性映射区", linear["desc"])
        vmalloc = esr_decode.classify_address(0xFFFFFFC000000000, 64, va_bits=39)
        self.assertEqual(vmalloc["kind"], "kernel")
        self.assertIn("vmalloc", vmalloc["desc"])

    def test_48bit_layout_regions(self):
        self.assertEqual(esr_decode.classify_address(0xFFFF000000000000, 64, va_bits=48)["kind"],
                         "kernel")
        cls = esr_decode.classify_address(0xFFFF800000000000, 64, va_bits=48)
        self.assertEqual(cls["kind"], "kernel")
        self.assertIn("vmalloc", cls["desc"])
        self.assertEqual(esr_decode.classify_address(0x0000FFFFFFFFFFFF, 64, va_bits=48)["kind"],
                         "user")

    def test_definite_patterns_need_no_va_bits(self):
        self.assertEqual(esr_decode.classify_address(0x10, 64)["kind"], "null_offset")
        self.assertEqual(esr_decode.classify_address(0xDEAD000000000122, 64)["kind"], "list_poison2")
        self.assertEqual(esr_decode.classify_address(0x6B6B6B6B6B6B6B6B, 64)["kind"],
                         "slab_free_poison")
        self.assertEqual(esr_decode.classify_address(0xFFFFFFFFFFFFFFFE, 64)["kind"], "err_ptr")

    def test_invalid_va_bits_is_unknown(self):
        for bad in (0, 31, 53, 64, "48"):
            self.assertEqual(esr_decode.classify_address(0xFFFF000000000000, 64, va_bits=bad)["kind"],
                             "unknown")

    def test_x86_riscv_legacy_path_when_no_va_bits(self):
        self.assertEqual(esr_decode.classify_address(0xFFFFFFFF81000000, 64, arch="x86")["kind"],
                         "kernel")
        self.assertEqual(esr_decode.classify_address(0xFFFFFFFF81000000, 64, arch="riscv")["kind"],
                         "kernel")

    def test_32bit_path_unchanged(self):
        self.assertEqual(esr_decode.classify_address(0xC0000000, 32)["kind"], "kernel")
        self.assertEqual(esr_decode.classify_address(0x00000010, 32)["kind"], "null_offset")

    def test_va_bits_can_be_passed_as_bits_alias(self):
        self.assertEqual(esr_decode.classify_address(0xFFF0000000000000, 52)["kind"], "kernel")
        self.assertEqual(esr_decode.classify_address(0x0000010000000000, 39)["kind"], "noncanonical")

    def test_decode_esr_far_uses_va_bits(self):
        far = 0xFFF0000000000000
        unknown = esr_decode.decode_esr(0x96000004, far)
        self.assertEqual(unknown["far"]["kind"], "unknown")
        classified = esr_decode.decode_esr(0x96000004, far, va_bits=52)
        self.assertEqual(classified["far"]["kind"], "kernel")


if __name__ == "__main__":
    unittest.main()
