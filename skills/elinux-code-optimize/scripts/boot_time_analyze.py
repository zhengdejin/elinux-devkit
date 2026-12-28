#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""boot_time_analyze.py —— 解析 initcall_debug + printk.time 启动日志

用法:
    python3 boot_time_analyze.py boot.log [--top 20] [--gap-threshold 100] [--json]

输入: dmesg 日志（启动参数需含 initcall_debug printk.time=1）
输出:
  1. 耗时 Top N 的 initcall / probe（名称、类型、耗时、起止时间、行号）
  2. 相邻日志时间间隙超过阈值的位置（定位"沉默等待"）
  3. 汇总：日志时间跨度、去重后的顶层 initcall/probe 总耗时、条目数

嵌套关系: probe 常发生在 initcall 内部（probe 耗时已包含在父 initcall 中），probe 内部
也可能再嵌套 probe。直接相加会重复计算。这里按“子项完成时刻落在父项 [start,end] 内且
父项耗时更长”标记嵌套；汇总只累加没有父项的顶层条目，明细仍保留全部条目并给出 self_ms。

退出码: 0 正常；1 未解析到任何 initcall/probe 条目；2 参数/文件错误
"""

import argparse
import json
import re
import sys

TS_RE = re.compile(r"^\s*(?:<\d>)?\[\s*(\d+\.\d+)\]")
CALL_RE = re.compile(r"calling\s+(\S+?)\+0x[0-9a-fA-F]+/0x[0-9a-fA-F]+\s+@\s*\d+")
INIT_RET_RE = re.compile(
    r"initcall\s+(\S+?)\+0x[0-9a-fA-F]+/0x[0-9a-fA-F]+\s+returned\s+(-?\d+)\s+after\s+(\d+)\s+usecs"
)
PROBE_RET_RE = re.compile(
    r"probe of\s+(.+?)\s+returned\s+(-?\d+)\s+after\s+(\d+)\s+usecs"
)


def parse(path):
    entries = []      # 完成的 initcall/probe
    pending = {}      # name -> (start_ts, lineno)
    timeline = []     # (ts, lineno, text)
    first_ts = last_ts = None

    with open(path, "r", errors="replace") as f:
        for lineno, line in enumerate(f, 1):
            m = TS_RE.match(line)
            ts = float(m.group(1)) if m else None
            if ts is not None:
                timeline.append((ts, lineno, line.rstrip()))
                if first_ts is None:
                    first_ts = ts
                last_ts = ts

            m = CALL_RE.search(line)
            if m and ts is not None:
                pending[m.group(1)] = (ts, lineno)
                continue

            m = INIT_RET_RE.search(line)
            kind = "initcall"
            if not m:
                m = PROBE_RET_RE.search(line)
                kind = "probe"
            if m:
                name, ret, usecs = m.group(1), int(m.group(2)), int(m.group(3))
                start = pending.pop(name, None)
                entries.append({
                    "kind": kind,
                    "name": name,
                    "ret": ret,
                    "duration_ms": usecs / 1000.0,
                    "start_s": start[0] if start else None,
                    "end_s": ts,
                    "lineno": lineno,
                })
    mark_nesting(entries)
    return entries, timeline, first_ts, last_ts


def mark_nesting(entries):
    """标记 initcall/probe 的嵌套关系，避免汇总时重复计算。

    子项完成时刻落在父项 [start_s, end_s] 内、且父项耗时更长 => 子项耗时已包含在父项里。
    对 probe 若日志没打印开始行，start_s 由 end_s - duration 推出（probe returned 行给出）。
    """
    eps = 1e-9
    for e in entries:
        if e.get("start_s") is None and e.get("end_s") is not None:
            e["start_s"] = e["end_s"] - e["duration_ms"] / 1000.0
        e["nested"] = False
        e["nested_in"] = None
        e.pop("_parent", None)

    for i, e in enumerate(entries):
        if e.get("end_s") is None or e.get("start_s") is None:
            continue
        best = None
        best_idx = None
        for j, p in enumerate(entries):
            if i == j or p.get("end_s") is None or p.get("start_s") is None:
                continue
            # 父项必须覆盖子项的完成时刻（probe returned / initcall returned 所在时刻）
            if not (p["start_s"] - eps <= e["end_s"] <= p["end_s"] + eps):
                continue
            longer = p["duration_ms"] > e["duration_ms"] + eps
            same_duration_earlier = (abs(p["duration_ms"] - e["duration_ms"]) <= eps
                                     and p["start_s"] < e["start_s"] - eps)
            if not (longer or same_duration_earlier):
                continue
            # 最内层父项：耗时最小；同耗时取开始更晚的
            if best is None or (p["duration_ms"], -p["start_s"]) < (best["duration_ms"], -best["start_s"]):
                best = p
                best_idx = j
        if best is not None:
            e["nested"] = True
            e["nested_in"] = best["name"]
            e["_parent"] = best_idx

    # self_ms：自身耗时（扣除直接子项）。顶层条目 self_ms 之和 == 去重后的总耗时。
    for e in entries:
        e["self_ms"] = e["duration_ms"]
    for e in entries:
        pi = e.pop("_parent", None)
        if pi is not None:
            entries[pi]["self_ms"] -= e["duration_ms"]
    for e in entries:
        e["self_ms"] = max(0.0, round(e["self_ms"], 6))
    return entries


def find_gaps(timeline, threshold_ms):
    gaps = []
    for (t0, l0, s0), (t1, l1, s1) in zip(timeline, timeline[1:]):
        delta_ms = (t1 - t0) * 1000.0
        if delta_ms >= threshold_ms:
            gaps.append({
                "gap_ms": delta_ms,
                "from_s": t0, "to_s": t1,
                "from_lineno": l0, "to_lineno": l1,
                "before": s0[:120], "after": s1[:120],
            })
    gaps.sort(key=lambda g: g["gap_ms"], reverse=True)
    return gaps


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="解析 initcall_debug 启动日志")
    ap.add_argument("logfile")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--gap-threshold", type=float, default=100.0,
                    help="时间间隙报告阈值（ms，默认 100）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        entries, timeline, first_ts, last_ts = parse(args.logfile)
    except OSError as e:
        print(f"错误: {e}", file=sys.stderr)
        return 2

    if not entries:
        if timeline:
            print("未解析到任何 initcall/probe 条目：日志有时间戳但不是 initcall_debug 输出"
                  "（或未生效）。请用 initcall_debug printk.time=1 重新采集；不能按 0 条目/0 ms 报告成功。",
                  file=sys.stderr)
        else:
            print("未解析到有效数据。确认日志含 printk.time 时间戳与 initcall_debug 输出。",
                  file=sys.stderr)
        return 1

    mark_nesting(entries)
    entries.sort(key=lambda e: e["duration_ms"], reverse=True)
    gaps = find_gaps(timeline, args.gap_threshold)
    top_level = [e for e in entries if not e["nested"]]
    nested = [e for e in entries if e["nested"]]
    total_ms = sum(e["duration_ms"] for e in top_level)   # 去重：只算顶层条目
    all_sum_ms = sum(e["duration_ms"] for e in entries)    # 直接相加，仅供对照
    summary = {
        "log_span_s": (last_ts - first_ts) if first_ts is not None else None,
        "entry_count": len(entries),
        "top_level_entry_count": len(top_level),
        "nested_entry_count": len(nested),
        "initcall_probe_total_ms": total_ms,
        "all_entries_sum_ms": all_sum_ms,
        "nested_note": "initcall_probe_total_ms 只累加顶层条目；嵌套 probe 已包含在父 initcall 中，"
                       "不重复计入。条目明细仍保留全部条目（nested/nested_in/self_ms）。",
        "failed_entries": [e for e in entries if e["ret"] != 0],
    }

    if args.json:
        print(json.dumps({
            "summary": summary,
            "top": entries[:args.top],
            "gaps": gaps[:args.top],
        }, indent=2, ensure_ascii=False))
        return 0

    print("==== 汇总 ====")
    if summary["log_span_s"] is not None:
        print(f"日志时间跨度: {summary['log_span_s']:.3f} s")
    print(f"initcall/probe 条目: {len(entries)}（顶层 {len(top_level)}，嵌套 {len(nested)}）")
    print(f"去重后合计耗时（只算顶层条目）: {total_ms:.1f} ms")
    if nested:
        print(f"（全部条目直接相加为 {all_sum_ms:.1f} ms；嵌套项 {len(nested)} 条已包含在父项中，"
              f"不重复计入）")
    if summary["failed_entries"]:
        print(f"非 0 返回条目: {len(summary['failed_entries'])}（失败/defer，需单独看）")

    print(f"\n==== 耗时 Top {args.top} ====")
    print(f"{'#':>3} {'类型':<8} {'耗时(ms)':>10} {'自身(ms)':>10} {'返回':>6} {'结束(s)':>10} {'行号':>7}  名称")
    for i, e in enumerate(entries[:args.top], 1):
        end = f"{e['end_s']:.6f}" if e["end_s"] is not None else "-"
        name = e["name"] + (f"  [嵌套于 {e['nested_in']}，已计入父项]" if e["nested"] else "")
        print(f"{i:>3} {e['kind']:<8} {e['duration_ms']:>10.3f} {e['self_ms']:>10.3f} {e['ret']:>6} "
              f"{end:>10} {e['lineno']:>7}  {name}")

    if gaps:
        print(f"\n==== 时间间隙 ≥ {args.gap_threshold:.0f} ms（Top {args.top}）====")
        for g in gaps[:args.top]:
            print(f"{g['gap_ms']:>10.1f} ms  {g['from_s']:.6f} → {g['to_s']:.6f}  "
                  f"(行 {g['from_lineno']} → {g['to_lineno']})")
            print(f"    前: {g['before']}")
            print(f"    后: {g['after']}")
    else:
        print(f"\n无 ≥ {args.gap_threshold:.0f} ms 的时间间隙。")

    print("\n提示: 耗时大头先区分等待(msleep/轮询)与计算；间隙大头看前后日志定位沉默等待。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
