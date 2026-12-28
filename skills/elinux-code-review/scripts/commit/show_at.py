#!/usr/bin/env python3
"""批量读取目标提交中的文件片段（行号基于该提交）。一次调用可以读取多段，减少工具调用次数。

用法:
  show_at.py <commit> <path>:<line> [<path>:<start>-<end> ...]
      <path>:<line> 表示该行前后各 15 行；同一文件的重叠区间会自动合并
  show_at.py <commit> -g <正则> <path> [<path> ...]
      只输出匹配行及前后 2 行，用于在关联文件中定位变量或函数
上限：每段 120 行，单次调用总计 600 行。
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gitview import Snapshot  # noqa: E402

CTX, GCTX, SEG, TOTAL = 15, 2, 120, 600


def main():
    a = sys.argv[1:]
    if len(a) < 2:
        sys.exit(__doc__)
    snap, a = Snapshot(a[0]), a[1:]
    pat = None
    if a[0] == "-g":
        if len(a) < 3:
            sys.exit(__doc__)
        pat, a = re.compile(a[1]), a[2:]

    files, want = {}, {}

    def lines_of(p):
        if p not in files:
            files[p] = snap.read(p).splitlines() if snap.exists(p) else None
        return files[p]

    for sp in a:
        if pat:
            path = sp
            ls = lines_of(path)
            if ls is None:
                print(f"# not in {snap.short}: {path}")
                continue
            rs = [(i - GCTX, i + GCTX) for i, l in enumerate(ls, 1) if pat.search(l)]
            if not rs:
                print(f"# no match: {path}")
        else:
            path, _, r = sp.rpartition(":")
            try:
                if "-" in r:
                    s, e = map(int, r.split("-", 1))
                else:
                    n = int(r)
                    s, e = n - CTX, n + CTX
            except ValueError:
                path = ""
            if not path:
                print(f"# bad spec: {sp}（需要 path:line 或 path:start-end）")
                continue
            if lines_of(path) is None:
                print(f"# not in {snap.short}: {path}")
                continue
            rs = [(s, e)]
        for s, e in rs:
            s = max(1, s)
            want.setdefault(path, []).append((s, min(e, s + SEG - 1)))

    used = 0
    for path, rs in want.items():
        ls = files[path]
        rs.sort()
        merged = []
        for s, e in rs:
            if merged and s <= merged[-1][1] + 1:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))
            else:
                merged.append((s, e))
        print(f"== {path} ({len(ls)} lines)")
        for k, (s, e) in enumerate(merged):
            if k:
                print("--")
            for i in range(s, min(e, len(ls)) + 1):
                if used >= TOTAL:
                    print("# 已达到单次 600 行上限，请缩小范围")
                    return
                print(f"{i}|{ls[i - 1]}")
                used += 1


if __name__ == "__main__":
    main()
