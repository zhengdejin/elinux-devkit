import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import elrun  # noqa: E402

CFG = {
    "build_host": {
        "ssh": {"alias": "devserver"},
        "kit_root": "/opt/elinux-devkit",
        "path_map": [
            {"local": "Z:/", "remote": "/work"},
            {"local": "Y:/logs", "remote": "/work/logs"},
        ],
    }
}


class TestPathMap(unittest.TestCase):
    def test_longest_prefix_wins_local_to_remote(self):
        self.assertEqual(elrun.local_to_remote("Y:/logs/a.log", CFG), "/work/logs/a.log")
        self.assertEqual(elrun.local_to_remote("Z:/kernel/a.c", CFG), "/work/kernel/a.c")
        self.assertEqual(elrun.local_to_remote("Z:\\kernel\\a.c", CFG), "/work/kernel/a.c")

    def test_unmapped_passthrough(self):
        self.assertEqual(elrun.local_to_remote("/work/kernel/a.c", CFG), "/work/kernel/a.c")
        self.assertEqual(elrun.local_to_remote("C:/other/x", CFG), "C:/other/x")

    def test_remote_to_local(self):
        self.assertEqual(elrun.remote_to_local("/work/kernel/a.c", CFG), "Z:/kernel/a.c")
        self.assertEqual(elrun.remote_to_local("/work/logs/a.log", CFG), "Y:/logs/a.log")
        self.assertEqual(elrun.remote_to_local("/other/x", CFG), "/other/x")
        # 映射根目录自身必须往返一致
        self.assertEqual(elrun.remote_to_local(elrun.local_to_remote("Z:/", CFG), CFG), "Z:/")
        self.assertEqual(elrun.remote_to_local("/work/logs", CFG), "Y:/logs")

    def test_line_suffix_conversion(self):
        self.assertEqual(elrun.convert_arg("Z:/kernel/a.c:12", CFG), "/work/kernel/a.c:12")
        self.assertEqual(elrun.convert_arg("Z:/kernel/a.c:10-20", CFG), "/work/kernel/a.c:10-20")
        self.assertEqual(elrun.convert_arg("Z:/kernel/a.c", CFG), "/work/kernel/a.c")

    def test_msys_prefix_repair(self):
        if os.name != "nt":
            self.skipTest("nt only")
        self.assertEqual(elrun.local_to_remote("C:/Program Files/Git/work/logs/a.log", CFG), "/work/logs/a.log")


class TestCommand(unittest.TestCase):
    def test_remote_command(self):
        argv, remote, pretty = elrun.build_command(CFG, "/local/kit", "skills/x/scripts/foo.sh", ["-e", "/work/vmlinux"])
        self.assertTrue(remote)
        self.assertEqual(argv[:2], ["ssh", "devserver"])
        self.assertIn("/opt/elinux-devkit/skills/x/scripts/foo.sh", argv[2])
        self.assertIn("bash ", argv[2])

    def test_local_command(self):
        argv, remote, _ = elrun.build_command({}, "D:/ws/elinux-devkit", "skills/x/scripts/foo.py", ["a"])
        self.assertFalse(remote)
        self.assertEqual(argv, ["python", "D:/ws/elinux-devkit/skills/x/scripts/foo.py", "a"])

    def test_runner_by_ext(self):
        self.assertEqual(elrun.script_runner("a.sh", False), ["bash"])
        self.assertEqual(elrun.script_runner("a.py", True), ["python3"])
        self.assertEqual(elrun.script_runner("a.mjs", True), ["node"])

    def test_resolve_script(self):
        self.assertEqual(elrun.resolve_script("skills/x/scripts/a.sh", "/kit"), "skills/x/scripts/a.sh")

    def test_script_traversal_and_ssh_option_injection_rejected(self):
        with self.assertRaises(ValueError):
            elrun.resolve_script("skills/../../evil.sh", "/kit")
        with self.assertRaises(ValueError):
            elrun.build_command(CFG, "/local/kit", "skills/../../evil.sh", [])
        bad = {"build_host": {"ssh": {"host": "-oProxyCommand=evil"}}}
        with self.assertRaises(ValueError):
            elrun.ssh_base(bad)
        with self.assertRaises(ValueError):
            elrun.ssh_base({"build_host": {"ssh": {"alias": "-oProxyCommand=evil"}}})
        with self.assertRaises(ValueError):
            elrun.ssh_base({"build_host": {"ssh": {"host": "dev", "port": "-1"}}})


if __name__ == "__main__":
    unittest.main()
