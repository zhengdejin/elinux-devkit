import contextlib
import itertools
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kitctx  # noqa: E402


_TMP_SEQ = itertools.count()


def _make_temp_dir():
    """创建测试临时目录。

    不用 tempfile.mkdtemp：它在受限沙箱环境里用 O_CREAT 打开目录会得到
    不可写的目录；直接 os.makedirs 在普通环境和本审计环境都可靠。
    """
    base = tempfile.gettempdir()
    path = os.path.join(base, "kitctx-test-%d-%d" % (os.getpid(), next(_TMP_SEQ)))
    os.makedirs(path, exist_ok=True)
    return path


class _TempDir:
    def __init__(self):
        self.name = _make_temp_dir()


SAMPLE = """# comment
kit_root: /opt/elinux-devkit

project:
  name: demo
  arch: arm64
  kernel:
    version: "6.1.75"
    version_confirmed: true
    source_path: /work/kernel
    vmlinux: /work/kernel/vmlinux
    config: /work/kernel/.config
  toolchain:
    cross_compile: aarch64-linux-gnu-
    llvm: false

build_host:
  ssh:
    alias: devserver
    host: 192.168.1.50
    port: 22
  kit_root: /opt/elinux-devkit
  path_map:
    - local: "Z:/"
      remote: "/work"
    - local: "Y:/logs"
      remote: "/work/logs"

output:
  language: zh-CN
  visual_report: ask
"""


class TestYamlSubset(unittest.TestCase):
    def test_parse_matches_pyyaml_when_available(self):
        sub = kitctx.parse_yaml_subset(SAMPLE)
        self.assertEqual(sub["project"]["kernel"]["version"], "6.1.75")
        self.assertIs(sub["project"]["kernel"]["version_confirmed"], True)
        self.assertIs(sub["project"]["toolchain"]["llvm"], False)
        self.assertEqual(sub["build_host"]["path_map"][0], {"local": "Z:/", "remote": "/work"})
        self.assertEqual(sub["build_host"]["ssh"]["port"], 22)
        self.assertEqual(sub["build_host"]["ssh"]["alias"], "devserver")
        try:
            import yaml  # type: ignore
        except ImportError:
            return
        full = yaml.safe_load(SAMPLE)
        self.assertEqual(sub, full)

    def test_dig(self):
        data = kitctx.parse_yaml_subset(SAMPLE)
        self.assertEqual(kitctx.dig(data, "project.kernel.version"), "6.1.75")
        self.assertIsNone(kitctx.dig(data, "project.nope", None))
        self.assertEqual(kitctx.dig(data, "build_host.path_map.1.remote"), "/work/logs")
        self.assertEqual(kitctx.dig(data, "missing", "d"), "d")

    # ---- 审计 P3-01：YAML 子集边缘正确性 ----
    def test_list_urls_and_addresses_are_strings_not_maps(self):
        data = kitctx.parse_yaml_subset(
            "hosts:\n  - https://example.com/a\n  - http://x:8080/b\n"
            "peers:\n  - 192.168.1.1:9000\n")
        self.assertEqual(data["hosts"], ["https://example.com/a", "http://x:8080/b"])
        self.assertEqual(data["peers"], ["192.168.1.1:9000"])

    def test_plain_apostrophe_and_comment(self):
        data = kitctx.parse_yaml_subset("name: don't # trailing comment\n")
        self.assertEqual(data["name"], "don't")
        data = kitctx.parse_yaml_subset("name: O'Brien # keep\n")
        self.assertEqual(data["name"], "O'Brien")

    def test_quoted_escapes(self):
        data = kitctx.parse_yaml_subset('note: "line1\\nline2"\npath: "D:\\\\work\\\\kernel"\n')
        self.assertEqual(data["note"], "line1\nline2")
        self.assertEqual(data["path"], "D:\\work\\kernel")

    def test_flow_map_with_quoted_colon(self):
        data = kitctx.parse_yaml_subset('m: {"a:b": 1}\n')
        self.assertEqual(data["m"], {"a:b": 1})

    def test_supported_nested_structures(self):
        data = kitctx.parse_yaml_subset(
            "a:\n  - k: 1\n    l: 2\n  - k: 3\nb: [x, y]\nc: []\nd: {}\n")
        self.assertEqual(data["a"], [{"k": 1, "l": 2}, {"k": 3}])
        self.assertEqual(data["b"], ["x", "y"])
        self.assertEqual(data["c"], [])
        self.assertEqual(data["d"], {})

    def test_unsupported_syntax_raises_clearly(self):
        cases = {
            "block-scalar": "note: |\n  line1\n  line2\nnext: 1\n",
            "folded-scalar": "note: >\n  line1\n  line2\n",
            "anchor": "a: &x 1\n",
            "alias": "a: *x\n",
            "tag": "a: !!str 1\n",
            "tabs": "project:\n\tarch: arm64\n",
            "duplicate": "a: 1\na: 2\n",
            "unclosed-quote": 'a: "oops\n',
            "unclosed-flow": "a: [1, 2\n",
            "bad-indent": "a: 1\n  b: 2\n",
            "colon-in-plain": "a: foo: bar\n",
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(kitctx.YamlSubsetError) as ctx:
                    kitctx.parse_yaml_subset(text)
                self.assertIn("行", str(ctx.exception))

    def test_shipped_examples_parse(self):
        kit_root = os.path.dirname(os.path.dirname(HERE))
        for name in (".embedded-kit.yaml.example", ".embedded-kit.user.yaml.example"):
            path = os.path.join(kit_root, name)
            with self.subTest(name=name):
                data = kitctx.load_yaml(path)
                self.assertIsInstance(data, dict)
        data = kitctx.load_yaml(os.path.join(kit_root, ".embedded-kit.yaml.example"))
        self.assertEqual(data["project"]["arch"], "arm64")
        self.assertEqual(data["review"]["static_tools"],
                         ["checkpatch", "sparse", "smatch", "coccinelle"])
        self.assertEqual(data["build_host"]["ssh"]["port"], 22)


class TestKitctxCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = _TempDir()
        self.cfg = os.path.join(self.tmp.name, ".embedded-kit.yaml")
        with open(self.cfg, "w", encoding="utf-8") as fh:
            fh.write(SAMPLE)

    def tearDown(self):
        shutil.rmtree(self.tmp.name, ignore_errors=True)

    def run_cli(self, *args):
        return subprocess.run([sys.executable, os.path.join(HERE, "kitctx.py"), "--config", self.cfg, *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")

    def test_card(self):
        r = self.run_cli("card")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[项目上下文] arm64", r.stdout)
        self.assertIn("6.1.75", r.stdout)
        self.assertIn("aarch64-linux-gnu-", r.stdout)

    def test_get(self):
        r = self.run_cli("get", "project.kernel.version")
        self.assertEqual(r.stdout.strip(), "6.1.75")
        r = self.run_cli("get", "project.nope", "--default", "x")
        self.assertEqual(r.stdout.strip(), "x")
        r = self.run_cli("get", "build_host.path_map", "--json")
        self.assertIn('"remote": "/work"', r.stdout)

    def test_validate_remote_skips_missing_paths(self):
        r = self.run_cli("validate")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("[SKIP] vmlinux", r.stdout)
        self.assertIn("[PASS] build_host", r.stdout)
        self.assertNotIn("[FAIL]", r.stdout)

    def test_validate_local_missing_vmlinux_fails(self):
        local_cfg = os.path.join(self.tmp.name, "local.yaml")
        with open(local_cfg, "w", encoding="utf-8") as fh:
            fh.write("project:\n  arch: arm64\n  kernel:\n    version: '6.1'\n    vmlinux: /no/such/vmlinux\n")
        r = subprocess.run([sys.executable, os.path.join(HERE, "kitctx.py"), "--config", local_cfg, "validate", "--strict"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 1)
        self.assertIn("[FAIL] vmlinux", r.stdout)

    def test_env_and_where(self):
        r = self.run_cli("env")
        self.assertIn("export KIT_ARCH=arm64", r.stdout)
        self.assertIn("export KIT_BUILD_HOST_SSH=devserver", r.stdout)
        r = self.run_cli("where")
        self.assertEqual(r.stdout.strip(), self.cfg)

    def test_validate_kconfig_arch(self):
        kcfg = os.path.join(self.tmp.name, ".config")
        with open(kcfg, "w", encoding="utf-8") as fh:
            fh.write("CONFIG_ARM64=y\n# CONFIG_PROVE_LOCKING is not set\nCONFIG_FTRACE=y\nCONFIG_PSTORE_RAM=y\n")
        cfg2 = os.path.join(self.tmp.name, "c2.yaml")
        with open(cfg2, "w", encoding="utf-8") as fh:
            fh.write(f"project:\n  arch: arm64\n  kernel:\n    version: '6.1'\n    config: {kcfg}\n    vmlinux: /none\n")
        r = subprocess.run([sys.executable, os.path.join(HERE, "kitctx.py"), "--config", cfg2, "validate"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertIn("[PASS] config.arch", r.stdout)
        r = subprocess.run([sys.executable, os.path.join(HERE, "kitctx.py"), "--config", cfg2, "card"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertIn("KASAN❌", r.stdout)
        self.assertIn("LOCKDEP❌", r.stdout)
        self.assertIn("FTRACE✅", r.stdout)

    def test_user_config_discovered_next_to_project_config(self):
        user_cfg = os.path.join(self.tmp.name, ".embedded-kit.user.yaml")
        with open(user_cfg, "w", encoding="utf-8") as fh:
            fh.write("user:\n  name: 张三\n  email: zhangsan@gmail.com\n"
                     "custom:\n  team: bsp\n  module_prefix: oem\n")
        r = self.run_cli("user", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertTrue(data["ready"])
        self.assertEqual(data["user"]["name"], "张三")
        self.assertEqual(data["user"]["todo_owner"], "张三")
        self.assertEqual(data["user"]["todo_contact"], "zhangsan@gmail.com")
        self.assertEqual(data["custom"]["module_prefix"], "oem")
        self.assertEqual(data["config"], user_cfg)
        self.assertEqual(self.run_cli("get", "user.email").stdout.strip(), "zhangsan@gmail.com")
        self.assertEqual(self.run_cli("get", "custom.team").stdout.strip(), "bsp")
        self.assertIn("export KIT_USER_EMAIL=zhangsan@gmail.com", self.run_cli("env").stdout)

    def test_user_config_explicit_and_override_merge(self):
        alt = os.path.join(self.tmp.name, "alt-user.yaml")
        with open(alt, "w", encoding="utf-8") as fh:
            fh.write("user:\n  name: 李四\n  email: lisi@gmail.com\n")
        r = self.run_cli("--user-config", alt, "user", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["user"]["name"], "李四")
        self.assertTrue(data["ready"])
        self.assertIn("李四 <lisi@gmail.com>", self.run_cli("--user-config", alt, "user").stdout)

        cfg = {"user": {"name": "项目默认", "email": "old@gmail.com"}, "custom": {"team": "base"}}
        kitctx.merge_user_config(cfg, {"user": {"email": "new@gmail.com"},
                                       "custom": {"team": "oem", "extra": "1"}})
        self.assertEqual(cfg["user"], {"name": "项目默认", "email": "new@gmail.com"})
        self.assertEqual(cfg["custom"], {"team": "oem", "extra": "1"})

    def test_user_config_missing_reports_not_configured(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            kitctx.cmd_user({}, None, True)
        data = json.loads(buf.getvalue())
        self.assertFalse(data["ready"])
        self.assertEqual(data["user"], {})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            kitctx.cmd_user({}, None, False)
        self.assertIn("未配置", buf.getvalue())

    # ---- 审计 P2-18：显式配置路径写错必须报错，不能回退 ----
    def test_explicit_missing_config_errors_without_fallback(self):
        missing = os.path.join(self.tmp.name, "no-such.yaml")
        r = subprocess.run([sys.executable, os.path.join(HERE, "kitctx.py"),
                            "--config", missing, "card"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout.strip(), "")
        self.assertIn("不存在", r.stderr)
        with self.assertRaises(FileNotFoundError):
            kitctx.find_config(missing)

        env = os.environ.copy()
        env["EL_KIT_CONFIG"] = missing
        r = subprocess.run([sys.executable, os.path.join(HERE, "kitctx.py"), "where"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=env, cwd=self.tmp.name)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout.strip(), "")
        self.assertIn("EL_KIT_CONFIG", r.stderr)

    def test_explicit_missing_user_config_errors(self):
        missing = os.path.join(self.tmp.name, "no-such-user.yaml")
        r = self.run_cli("--user-config", missing, "user")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout.strip(), "")
        self.assertIn("不存在", r.stderr)
        with self.assertRaises(FileNotFoundError):
            kitctx.find_user_config(missing)

    def test_yaml_parse_error_cli_exit_2(self):
        bad = os.path.join(self.tmp.name, "bad.yaml")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("note: |\n  line1\n")
        r = subprocess.run([sys.executable, os.path.join(HERE, "kitctx.py"),
                            "--config", bad, "card"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout.strip(), "")
        self.assertIn("配置错误", r.stderr)
        self.assertIn("块标量", r.stderr)

    # ---- 审计 P3-01：个人配置只合并 user/custom ----
    def test_user_config_only_merges_user_and_custom(self):
        cfg = {
            "project": {"arch": "arm64", "kernel": {"version": "6.1.75"}},
            "kit_root": "/kit",
            "build_host": {"ssh": {"host": "192.168.1.50"}},
            "confidentiality": {"patent_mode": "strict"},
            "user": {"name": "项目默认", "email": "old@example.com"},
            "custom": {"team": "base"},
        }
        user_doc = {
            "project": {"arch": "riscv", "kernel": {"version": "5.10"}},
            "kit_root": "/evil",
            "build_host": {"ssh": {"host": "evil.example.com"}},
            "confidentiality": {"patent_mode": "off"},
            "user": {"name": "李四", "email": "lisi@example.com"},
            "custom": {"team": "bsp", "extra": "1"},
        }
        kitctx.merge_user_config(cfg, user_doc)
        self.assertEqual(cfg["project"], {"arch": "arm64", "kernel": {"version": "6.1.75"}})
        self.assertEqual(cfg["kit_root"], "/kit")
        self.assertEqual(cfg["build_host"]["ssh"]["host"], "192.168.1.50")
        self.assertEqual(cfg["confidentiality"], {"patent_mode": "strict"})
        self.assertEqual(cfg["user"], {"name": "李四", "email": "lisi@example.com"})
        self.assertEqual(cfg["custom"], {"team": "bsp", "extra": "1"})

        alt = os.path.join(self.tmp.name, "alt-user.yaml")
        with open(alt, "w", encoding="utf-8") as fh:
            fh.write("project:\n  arch: riscv\n  kernel:\n    version: '5.10'\n"
                     "kit_root: /evil\nconfidentiality:\n  patent_mode: off\n"
                     "user:\n  name: 王五\ncustom:\n  team: oem\n")
        self.assertEqual(self.run_cli("--user-config", alt, "get", "project.arch").stdout.strip(), "arm64")
        self.assertEqual(self.run_cli("--user-config", alt, "get", "project.kernel.version").stdout.strip(),
                         "6.1.75")
        self.assertEqual(self.run_cli("--user-config", alt, "get", "kit_root").stdout.strip(),
                         "/opt/elinux-devkit")
        self.assertEqual(self.run_cli("--user-config", alt, "get", "confidentiality").stdout.strip(), "")
        self.assertEqual(self.run_cli("--user-config", alt, "get", "user.name").stdout.strip(), "王五")
        self.assertEqual(self.run_cli("--user-config", alt, "get", "custom.team").stdout.strip(), "oem")

    # ---- 审计 P2-17：kernel.release / EXTRAVERSION / -rc 后缀 ----
    def _write_kernel_tree(self):
        ks = os.path.join(self.tmp.name, "kernel")
        os.makedirs(os.path.join(ks, "include", "config"), exist_ok=True)
        with open(os.path.join(ks, "Makefile"), "w", encoding="utf-8") as fh:
            fh.write("VERSION = 6\nPATCHLEVEL = 1\nSUBLEVEL = 75\nEXTRAVERSION = -rc1\n")
        with open(os.path.join(ks, "include", "config", "kernel.release"), "w", encoding="utf-8") as fh:
            fh.write("6.1.75-rc1\n")
        return ks

    def _version_cfg(self, ks, version):
        cfg = os.path.join(self.tmp.name, "ver-%s.yaml" % version)
        with open(cfg, "w", encoding="utf-8") as fh:
            fh.write("project:\n  arch: arm64\n  kernel:\n    version: '%s'\n"
                     "    version_confirmed: true\n    source_path: %s\n" % (version, ks.replace("\\", "/")))
        return cfg

    def test_validate_accepts_rc_suffix_and_warns_only_suffix_diff(self):
        ks = self._write_kernel_tree()
        self.assertEqual(kitctx.kernel_makefile_version(ks), "6.1.75-rc1")
        expectations = {
            "6.1.75-rc1": (0, "[PASS]"),
            "6.1.75": (0, "[WARN]"),
            "6.0.0": (1, "[FAIL]"),
        }
        for version, (rc, tag) in expectations.items():
            with self.subTest(version=version):
                cfg = self._version_cfg(ks, version)
                r = subprocess.run([sys.executable, os.path.join(HERE, "kitctx.py"),
                                    "--config", cfg, "validate", "--strict"],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace")
                self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
                self.assertIn(tag, [ln for ln in r.stdout.splitlines() if "kernel.version" in ln][0] if tag != "[FAIL]" else r.stdout)
                if version == "6.1.75":
                    self.assertIn("后缀", r.stdout)

    def test_validate_prefers_kernel_release_localversion(self):
        ks = self._write_kernel_tree()
        with open(os.path.join(ks, "include", "config", "kernel.release"), "w", encoding="utf-8") as fh:
            fh.write("6.1.75-custom\n")
        cfg = self._version_cfg(ks, "6.1.75-custom")
        r = subprocess.run([sys.executable, os.path.join(HERE, "kitctx.py"),
                            "--config", cfg, "validate", "--strict"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("[PASS] kernel.version", r.stdout)

    # ---- 审计 P3-01：LOCKDEP 用 CONFIG_LOCKDEP ----
    def test_card_lockdep_uses_config_lockdep(self):
        kc = os.path.join(self.tmp.name, "lockdep.config")
        with open(kc, "w", encoding="utf-8") as fh:
            fh.write("CONFIG_ARM64=y\nCONFIG_LOCKDEP=y\n# CONFIG_PROVE_LOCKING is not set\n")
        cfg = os.path.join(self.tmp.name, "lockdep.yaml")
        with open(cfg, "w", encoding="utf-8") as fh:
            fh.write("project:\n  arch: arm64\n  kernel:\n    version: '6.1'\n    config: %s\n"
                     % kc.replace("\\", "/"))
        r = subprocess.run([sys.executable, os.path.join(HERE, "kitctx.py"),
                            "--config", cfg, "card"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("LOCKDEP✅", r.stdout)

        kc2 = os.path.join(self.tmp.name, "prove_only.config")
        with open(kc2, "w", encoding="utf-8") as fh:
            fh.write("CONFIG_ARM64=y\nCONFIG_PROVE_LOCKING=y\n# CONFIG_LOCKDEP is not set\n")
        cfg2 = os.path.join(self.tmp.name, "prove_only.yaml")
        with open(cfg2, "w", encoding="utf-8") as fh:
            fh.write("project:\n  arch: arm64\n  kernel:\n    version: '6.1'\n    config: %s\n"
                     % kc2.replace("\\", "/"))
        r = subprocess.run([sys.executable, os.path.join(HERE, "kitctx.py"),
                            "--config", cfg2, "card"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("LOCKDEP❌", r.stdout)

    # ---- 审计 P3-01：x86 / powerpc 架构映射 ----
    def test_validate_arch_map_x86_powerpc(self):
        for arch, line in (("x86", "CONFIG_X86=y"),
                           ("x86_64", "CONFIG_X86_64=y"),
                           ("powerpc", "CONFIG_PPC=y"),
                           ("ppc", "CONFIG_PPC=y")):
            with self.subTest(arch=arch):
                kc = os.path.join(self.tmp.name, "arch-%s.config" % arch)
                with open(kc, "w", encoding="utf-8") as fh:
                    fh.write(line + "\n")
                cfg = os.path.join(self.tmp.name, "arch-%s.yaml" % arch)
                with open(cfg, "w", encoding="utf-8") as fh:
                    fh.write("project:\n  arch: %s\n  kernel:\n    version: '6.1'\n    config: %s\n"
                             % (arch, kc.replace("\\", "/")))
                r = subprocess.run([sys.executable, os.path.join(HERE, "kitctx.py"),
                                    "--config", cfg, "validate"],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace")
                self.assertIn("[PASS] config.arch", r.stdout, r.stdout + r.stderr)
                self.assertNotIn("[SKIP] config.arch", r.stdout)

        kc = os.path.join(self.tmp.name, "arch-both.config")
        with open(kc, "w", encoding="utf-8") as fh:
            fh.write("CONFIG_X86=y\nCONFIG_X86_64=y\n")
        cfg = os.path.join(self.tmp.name, "arch-x86-mismatch.yaml")
        with open(cfg, "w", encoding="utf-8") as fh:
            fh.write("project:\n  arch: x86\n  kernel:\n    version: '6.1'\n    config: %s\n"
                     % kc.replace("\\", "/"))
        r = subprocess.run([sys.executable, os.path.join(HERE, "kitctx.py"),
                            "--config", cfg, "validate"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertIn("[FAIL] config.arch", r.stdout)

    # ---- detect_env.sh：bash 在本审计 Windows 会话不可执行，仅做静态契约测试 ----
    def test_detect_env_static_contract(self):
        script = os.path.join(os.path.dirname(HERE), "..", "skills", "el-project-context",
                              "scripts", "detect_env.sh")
        with open(script, "r", encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("include/config/kernel.release", text)
        self.assertIn("tr -d '\\r\\n'", text)
        self.assertIn("EXTRAVERSION", text)
        self.assertIn("${e}", text)  # kver_from_makefile 把 EXTRAVERSION 拼进版本
        self.assertIn("LOCKDEP", text)
        self.assertIn("PROVE_LOCKING", text)
        self.assertIn("X86_64", text)
        self.assertIn("PPC", text)
        self.assertIn("powerpc", text)


if __name__ == "__main__":
    unittest.main()
