#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""ftrace_latency.py —— 解析 ftrace latency tracer（irqsoff/preemptoff/wakeup/wakeup_rt）输出

用法:
    python3 ftrace_latency.py trace_file [--top 10] [--json]

输入: /sys/kernel/tracing/trace 内容（latency tracer 开启时采集），
      每个峰值以 "# latency: N us" 标记，后跟临界区入口栈。
输出: 按延迟排序的峰值表（延迟、任务/CPU/时间戳、临界区关键符号），
      以及 max/median 汇总。

退出码: 0 正常；1 未找到 latency 标记；2 参数/文件错误
"""

import argparse
import json
import re
import sys
from statistics import median

LAT_RE = re.compile(r"^#\s*latency:\s*(\d+)\s*us")
ENTRY_RE = re.compile(
    r"^\s*(\S+)-(\d+)\s+\[(\d+)\]\s+(\S+)\s+(\d+\.\d+):\s+(.*)$"
)
# 函数符号: "sym+0x10/0x80" 或 "sym <-parent"
# 负向后行断言排除偏移量片段（如 "0x40 <-" 中的 x40）
SYM_RE = re.compile(r"(?<![\w./])([A-Za-z_][\w.]*)\+0x[0-9a-fA-F]+")
SYM_PARENT_RE = re.compile(r"(?<![\w./])([A-Za-z_][\w.]*)\s+<-")


def parse(path):
    peaks = []
    cur = None
    with open(path, "r", errors="replace") as f:
        for line in f:
            line = line.rstrip("\n")
            m = LAT_RE.match(line)
            if m:
                cur = {"latency_us": int(m.group(1)), "task": None, "pid": None,
                       "cpu": None, "timestamp_s": None, "symbols": [],
                       "trace_lines": 0}
                peaks.append(cur)
                continue
            if cur is None:
                continue
            if line.startswith("#"):
                continue
            if not line.strip():
                continue
            cur["trace_lines"] += 1
            m = ENTRY_RE.match(line)
            if m:
                if cur["task"] is None:
                    cur["task"], cur["pid"] = m.group(1), int(m.group(2))
                    cur["cpu"] = int(m.group(3))
                    cur["timestamp_s"] = float(m.group(5))
                payload = m.group(6)
                for sym in SYM_RE.findall(payload) + SYM_PARENT_RE.findall(payload):
                    if sym not in cur["symbols"]:
                        cur["symbols"].append(sym)
            else:
                # 栈行（如 " => sym" 或裸符号行）
                for sym in SYM_RE.findall(line) + SYM_PARENT_RE.findall(line):
                    if sym not in cur["symbols"]:
                        cur["symbols"].append(sym)
    return peaks


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="解析 ftrace latency tracer 输出")
    ap.add_argument("tracefile")
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        peaks = parse(args.tracefile)
    except OSError as e:
        print(f"错误: {e}", file=sys.stderr)
        return 2

    if not peaks:
        print('未找到 "# latency: N us" 标记。确认 current_tracer 为 '
              "irqsoff/preemptoff/wakeup/wakeup_rt 之一，且采集到了峰值。",
              file=sys.stderr)
        return 1

    peaks.sort(key=lambda p: p["latency_us"], reverse=True)
    lats = [p["latency_us"] for p in peaks]
    summary = {
        "peak_count": len(peaks),
        "max_us": max(lats),
        "median_us": median(lats),
    }

    if args.json:
        print(json.dumps({"summary": summary, "top": peaks[:args.top]},
                         indent=2, ensure_ascii=False))
        return 0

    print("==== 汇总 ====")
    print(f"峰值条目: {summary['peak_count']}   max: {summary['max_us']} us   "
          f"median: {summary['median_us']} us")
    print(f"\n==== Top {args.top} 延迟峰值 ====")
    for i, p in enumerate(peaks[:args.top], 1):
        ts = f"{p['timestamp_s']:.6f}" if p["timestamp_s"] is not None else "-"
        print(f"{i:>3}. {p['latency_us']:>8} us  "
              f"{p['task'] or '?'}-{p['pid'] if p['pid'] is not None else '?'} "
              f"CPU{p['cpu'] if p['cpu'] is not None else '?'}  @{ts}")
        syms = ", ".join(p["symbols"][:6]) or "(无符号，检查 tracing 选项)"
        print(f"     临界区符号: {syms}")

    print("\n提示: 取 max 条目的临界区符号对照源码；多轮峰值符号一致才是可复现瓶颈。")
    print("      延迟结论看 max/p99，不看平均值；负载条件必须记录。")
    return 0


if __name__ == "__main__":
    sys.exit(main())