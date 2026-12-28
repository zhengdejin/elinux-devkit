#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""perf_report_parse.py —— 解析 perf report --stdio 输出并聚合热点

用法:
    perf report --stdio --no-children > perf.report
    python3 perf_report_parse.py perf.report [--top 20] [--by symbol|dso|entry]
                                             [--min-pct 0.5] [--json]

输入: perf report --stdio 文本（支持含 Children 列的默认格式与 --no-children 格式）。
输出: 按 overhead 聚合的热点表（默认按符号聚合，跨进程/DSO 求和），
      以及 DSO 分布与总 accounted 占比。

退出码: 0 正常；1 未解析到条目；2 参数/文件错误
"""

import argparse
import json
import re
import sys
from collections import defaultdict

# 行例:
#     45.23%  foo  [kernel.kallsyms]  [k] native_queued_spin_lock_slowpath
#     45.23%  12.34%  foo  [kernel.kallsyms]  [k] sym   (Children + Self)
ENTRY_RE = re.compile(
    r"^\s*(\d+\.\d+)%\s+(?:(\d+\.\d+)%\s+)?(\S+)\s+(\S+)\s+\[([k.])\]\s+(.+?)\s*$"
)


def parse(path):
    entries = []
    has_children = False
    with open(path, "r", errors="replace") as f:
        for line in f:
            if line.startswith("#") and "Children" in line:
                has_children = True
            m = ENTRY_RE.match(line)
            if not m:
                continue
            if m.group(2) is not None:
                # Children 在前、Self 在后；聚合用 Self
                self_pct = float(m.group(2))
                children_pct = float(m.group(1))
            else:
                self_pct = float(m.group(1))
                children_pct = None
            entries.append({
                "self_pct": self_pct,
                "children_pct": children_pct,
                "command": m.group(3),
                "dso": m.group(4),
                "kind": "kernel" if m.group(5) == "k" else "user",
                "symbol": m.group(6),
            })
    return entries, has_children


def aggregate(entries, by):
    groups = defaultdict(float)
    for e in entries:
        if by == "symbol":
            key = f"[{e['kind'][0]}] {e['symbol']}"
        elif by == "dso":
            key = e["dso"]
        else:
            key = f"{e['command']} {e['dso']} [{e['kind'][0]}] {e['symbol']}"
        groups[key] += e["self_pct"]
    return sorted(groups.items(), key=lambda kv: kv[1], reverse=True)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="聚合 perf report --stdio 热点")
    ap.add_argument("reportfile")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--by", choices=["symbol", "dso", "entry"], default="symbol")
    ap.add_argument("--min-pct", type=float, default=0.0,
                    help="过滤低于该占比的条目（默认不过滤）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        entries, has_children = parse(args.reportfile)
    except OSError as e:
        print(f"错误: {e}", file=sys.stderr)
        return 2

    if not entries:
        print("未解析到条目。确认输入为 perf report --stdio 输出，"
              "且符号化正常（非全 0xffffffff 裸地址）。", file=sys.stderr)
        return 1

    groups = [(k, v) for k, v in aggregate(entries, args.by) if v >= args.min_pct]
    total = sum(e["self_pct"] for e in entries)
    dso_dist = aggregate(entries, "dso")
    summary = {
        "entry_count": len(entries),
        "accounted_pct": total,
        "has_children_column": has_children,
        "dso_distribution": [{"dso": k, "pct": v} for k, v in dso_dist],
    }

    if args.json:
        print(json.dumps({
            "summary": summary,
            "top": [{"key": k, "pct": v} for k, v in groups[:args.top]],
        }, indent=2, ensure_ascii=False))
        return 0

    print("==== 汇总 ====")
    print(f"条目: {len(entries)}   self 占比合计: {total:.2f}%"
          f"{'（含 Children 列，聚合使用 Self）' if has_children else ''}")
    print("\nDSO 分布:")
    for k, v in dso_dist[:10]:
        print(f"  {v:>7.2f}%  {k}")

    print(f"\n==== Top {args.top} 热点（按 {args.by} 聚合，self）====")
    for i, (k, v) in enumerate(groups[:args.top], 1):
        print(f"{i:>3}. {v:>7.2f}%  {k}")

    print("\n提示: 先按 DSO 分布区分内核/用户态；锁函数热点高 → 锁竞争而非计算瓶颈。")
    return 0


if __name__ == "__main__":
    sys.exit(main())