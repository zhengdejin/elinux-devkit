import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import filter_expected as fe  # noqa: E402


class TestFilter(unittest.TestCase):
    def test_checkpatch_vendor_and_drv_string(self):
        log = (
            '/a/foo.c:4: WARNING:UNDOCUMENTED_DT_STRING: DT compatible string "oem,sht30" appears un-documented -- check ./Documentation/devicetree/bindings/\n'
            '/a/foo.c:4: WARNING:UNDOCUMENTED_DT_STRING: DT compatible string vendor "oem" appears un-documented -- check ./Documentation/devicetree/bindings/vendor-prefixes.yaml\n'
            '/a/foo.c:10: ERROR: spaces required around that \'=\'\n'
        )
        exp, unexp, _ = fe.filter_text(log, "checkpatch")
        self.assertEqual(sum(exp.values()), 2)
        self.assertEqual(len([l for l in unexp if l.strip()]), 1)

    def test_binding_gpio_deprecated(self):
        log = "foo.yaml: properties: 'oem,rst-gpio' is deprecated; use 'oem,rst-gpios'\nfoo.yaml: error: bad\n"
        exp, unexp, _ = fe.filter_text(log, "binding")
        self.assertEqual(sum(exp.values()), 1)
        self.assertTrue(any("error: bad" in l for l in unexp))

    def test_real_issue_not_filtered(self):
        log = "drivers/x.c:12: WARNING: line over 100 characters\n"
        exp, unexp, _ = fe.filter_text(log, "checkpatch")
        self.assertEqual(exp, {})
        self.assertEqual(len([l for l in unexp if l.strip()]), 1)

    def test_count_line(self):
        exp = {"vendor 前缀 oem 未登记": 2, "-gpio 单数 deprecated": 1}
        self.assertEqual(fe.count_line(exp, 3), "vendor=2 gpio=1 unexpected=3")

    def test_max_truncates(self):
        log = "\n".join(f"line {i}: error" for i in range(50))
        _, unexp, out = fe.filter_text(log, "any", max_n=5)
        self.assertEqual(len(unexp), 50)
        self.assertIn("其余 45 行已省略", out)


if __name__ == "__main__":
    unittest.main()
