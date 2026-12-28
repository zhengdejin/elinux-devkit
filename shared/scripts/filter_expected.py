#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""
filter_expected.py —— 静态检查 / 构建日志中折叠"团队约定导致的预期告警"，只留需要人工判断的真问题

用法:
  filter_expected.py [--log FILE | --dir LOGDIR] [--outdir DIR] [--max N] [--json] [--keep-expected]

  --log FILE       单个日志文件（checkpatch.log / dt_binding_*.log / build_w1.log / sparse.log ...）
  --dir LOGDIR     批量处理检查脚本的输出目录（check_driver.sh / run_static_checks.sh 的 OUTDIR）
  --outdir DIR     过滤后的精简日志写到该目录（同名 .filtered.log）；缺省只打 stdout
  --max N          每类非预期问题最多列出 N 条（默认 20；0 不截断）
  --json           机器可读输出
  --count          只输出一行计数: `vendor=N gpio=N unexpected=M`（供 shell 脚本 eval）
  --keep-expected  预期告警也明细列出（默认只计数）

预期告警定义（团队约定，见 elinux-driver-dev "团队约定 1" / elinux-code-review SKILL.md）:
  - 未注册的 `oem` 厂商前缀（checkpatch UNDOCUMENTED_DT_STRING、dt_binding_check 的 vendor 未登记）
  - `-gpio` 单数 deprecated（dt-schema 的 `-gpio` deprecated 提示）
这些告警标注"团队约定导致，可忽略"，不应当作问题修复。其余一律视为非预期。

退出码: 0 成功（存在非预期项不影响退出码；是否需要 fix 由调用方判断）；2 参数/IO 错误
"""
import argparse
import json
import os
import re
import sys

# 预期告警识别 —— 每条在对应的日志类型范围内匹配
EXPECTED_RULES = [
    # checkpatch: `DT compatible string vendor "oem" appears un-documented -- check .../vendor-prefixes.yaml`
    ("checkpatch", "vendor 前缀 oem 未登记", re.compile(r'vendor\s+"oem"\s+appears\s+un-documented')),
    # checkpatch 的 UNDOCUMENTED_DT_STRING 也可能写成其它形式，只要提到 oem 前缀
    ("checkpatch", "vendor 前缀 oem 未登记", re.compile(r'compatible\s+string\s+"[^"]*,oem[^"]*"\s+appears\s+un-documented')),
    # dt_binding_check / dt-validate: `vendor prefix 'oem' is not documented` / `unknown vendor prefix`
    ("binding", "vendor 前缀 oem 未登记", re.compile(r"vendor(?:\s+prefix)?\s+['\"]?oem['\"]?\s+(?:is\s+)?(?:not\s+documented|unknown)", re.I)),
    ("binding", "-gpio 单数 deprecated", re.compile(r"['\"]?[a-z0-9,-]+-gpio['\"]?\s+(?:is\s+)?deprecated", re.I)),
    ("binding", "-gpio 单数 deprecated", re.compile(r"deprecated.*['\"]?-gpio['\"]?", re.I)),
    # 配套告警：oem,<drv> 这类 compatible 字符串在树内无 binding 文档（团队 oem 前缀惯例 + out-of-tree 交付）
    ("checkpatch", "vendor 前缀 oem 未登记", re.compile(r'compatible\s+string\s+"oem,[^"]*"\s+appears\s+un-documented')),
    # 通用（任何日志）: 明确写出 oem 前缀未注册 / -gpio deprecated 的行
    ("any", "vendor 前缀 oem 未登记", re.compile(r"(?:oem['\"]?\s*(?:vendor\s+)?prefix|vendor\s+prefix\s+oem).*(?:not\s+(?:registered|documented|found)|未登记|未注册)", re.I)),
    ("any", "-gpio 单数 deprecated", re.compile(r"-gpio\b.*(?:deprecated|已废弃|已弃用)", re.I)),
]

# 日志文件 → 类型
def log_kind(path):
    base = os.path.basename(path).lower()
    if base.startswith("dt_binding") or "dt_binding" in base or base.startswith("binding"):
        return "binding"
    if "checkpatch" in base:
        return "checkpatch"
    return "any"


def classify(line, kind):
    for rule_kind, label, rx in EXPECTED_RULES:
        if rule_kind != "any" and rule_kind != kind:
            continue
        if rx.search(line):
            return label
    return None


def expected_kind(label):
    return "gpio" if "-gpio" in label else "vendor"


def count_line(expected, unexpected_n):
    v = sum(n for k, n in expected.items() if expected_kind(k) == "vendor")
    g = sum(n for k, n in expected.items() if expected_kind(k) == "gpio")
    return f"vendor={v} gpio={g} unexpected={unexpected_n}"


def _clean_ansi(s):
    return re.sub(r"\x1b\[[0-9;]*m", "", s)


# --------------------------------------------------------------------------- 单文件过滤

def filter_text(text, kind="any", max_n=20, keep_expected=False):
    """返回 (expected_counts, unexpected_lines, out_text)。"""
    expected = {}
    unexpected = []
    expected_lines = []
    for raw in text.splitlines():
        line = _clean_ansi(raw).rstrip("\r")
        label = classify(line, kind)
        if label:
            expected[label] = expected.get(label, 0) + 1
            if keep_expected:
                expected_lines.append(line)
        else:
            unexpected.append(line)

    out = []
    if expected:
        out.append("=== 预期告警（团队约定导致，可忽略）===")
        for label, n in expected.items():
            out.append(f"  {label}: {n} 条")
        if keep_expected:
            out.extend("  " + l for l in expected_lines)
        out.append("=== 需人工确认的其余输出 ===")

    shown = unexpected if max_n == 0 else unexpected[:max_n]
    out.extend(shown)
    if max_n and len(unexpected) > max_n:
        out.append(f"... 其余 {len(unexpected) - max_n} 行已省略（--max 0 看全部）")

    return expected, [l for l in unexpected if l.strip()], "\n".join(out)


# --------------------------------------------------------------------------- 目录模式

LOG_GLOBS = ("checkpatch.log", "dt_binding_", "build_w1.log", "sparse.log",
             "smatch.log", "coccicheck.log", "threaded-check", "build.log")


def is_check_log(name):
    low = name.lower()
    return any(g in low for g in LOG_GLOBS) or low.endswith(".log")


def filter_dir(logdir, outdir=None, max_n=20, keep_expected=False):
    results = {}
    for name in sorted(os.listdir(logdir)):
        path = os.path.join(logdir, name)
        if not os.path.isfile(path) or not is_check_log(name):
            continue
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        expected, unexpected, out_text = filter_text(text, log_kind(name), max_n, keep_expected)
        results[name] = {
            "expected": expected,
            "unexpected_lines": len(unexpected),
            "filtered_log": None,
        }
        if outdir:
            os.makedirs(outdir, exist_ok=True)
            dst = os.path.join(outdir, name.replace(".log", ".filtered.log") if name.endswith(".log") else name + ".filtered.log")
            with open(dst, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(out_text + "\n")
            results[name]["filtered_log"] = dst
        else:
            print(f"\n########## {name} ##########")
            print(out_text)
    return results


# --------------------------------------------------------------------------- CLI

def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="折叠团队约定预期告警（oem 前缀 / -gpio 单数 deprecated）")
    ap.add_argument("--log", help="单个日志文件")
    ap.add_argument("--dir", dest="logdir", help="检查脚本输出目录")
    ap.add_argument("--outdir", help="精简日志输出目录")
    ap.add_argument("--max", type=int, default=20, help="每类非预期问题最多列出行数（0 不截断）")
    ap.add_argument("--json", action="store_true", help="JSON 输出")
    ap.add_argument("--count", action="store_true", help="只输出一行计数（vendor=N gpio=N unexpected=M）")
    ap.add_argument("--keep-expected", action="store_true", help="预期告警也列出明细")
    a = ap.parse_args(argv)

    if not a.log and not a.logdir:
        ap.error("需要 --log FILE 或 --dir LOGDIR")
    if a.log and not os.path.isfile(a.log):
        print(f"[filter-expected] 文件不存在: {a.log}", file=sys.stderr)
        return 2
    if a.logdir and not os.path.isdir(a.logdir):
        print(f"[filter-expected] 目录不存在: {a.logdir}", file=sys.stderr)
        return 2

    if a.log:
        with open(a.log, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        expected, unexpected, out_text = filter_text(text, log_kind(a.log), a.max, a.keep_expected)
        if a.count:
            print(count_line(expected, len(unexpected)))
            return 0
        res = {"file": a.log, "expected": expected, "unexpected_lines": len(unexpected)}
        if a.outdir:
            os.makedirs(a.outdir, exist_ok=True)
            base = os.path.basename(a.log)
            dst = os.path.join(a.outdir, base.replace(".log", ".filtered.log") if base.endswith(".log") else base + ".filtered.log")
            with open(dst, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(out_text + "\n")
            res["filtered_log"] = dst
            print(out_text)
        elif a.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(out_text)
        return 0

    results = filter_dir(a.logdir, a.outdir, a.max, a.keep_expected)
    if a.count:
        for name, r in results.items():
            print(f"{name}: {count_line(r['expected'], r['unexpected_lines'])}")
        return 0
    if a.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    elif a.outdir:
        for name, r in results.items():
            exp = ", ".join(f"{k}={v}" for k, v in r["expected"].items()) or "无"
            print(f"{name}: 预期告警 {exp}；其余 {r['unexpected_lines']} 行 → {r['filtered_log']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
