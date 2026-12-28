#!/usr/bin/env python3
"""压缩 diff，降低 token 消耗。

用法: diffpack.py [--full] [--max-lines N] [--file-cap N] <git diff 参数>
  例: diffpack.py --cached
      diffpack.py <base> <commit>
      diffpack.py --full <base> <commit> -- <path>    获取被截断文件的完整 diff

压缩规则:
  - 去掉 diff --git / index / mode 等头部，每个文件用一行 '### <状态> <路径> +a/-d' 表示
  - 删除的文件不输出内容；重命名只输出实际改动
  - 锁文件、生成文件、vendor 等只列出文件名
  - 新增的 .patch/.diff 文件只展示补丁头和涉及的文件
  - 单文件和总行数设上限，源码优先占用额度，文档和测试排在后面
"""
import fnmatch
import os
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gitview import git  # noqa: E402

SELF = os.path.abspath(__file__)
DIFF_OPTS = ["--no-color", "--no-ext-diff", "-M", "--irreversible-delete",
             "--src-prefix=a/", "--dst-prefix=b/"]
NOISE = ("*.lock", "package-lock.json", "pnpm-lock.yaml", "go.sum", "*.min.js",
         "*.min.css", "*.map", "*.pb.go", "*_pb2.py", "*.svg", "*.ipynb",
         "vendor/*", "*/vendor/*", "third_party/*", "*/third_party/*",
         "node_modules/*", "dist/*", "*/generated/*", "*.generated.*")
LOW = ("*.md", "*.rst", "*.adoc", "README*", "doc/*", "docs/*", "Documentation/*",
       "test/*", "tests/*", "*/test/*", "*/tests/*", "*_test.*", "test_*")
PATCH_EXT = (".patch", ".diff")


def _match(path, pats):
    base = os.path.basename(path)
    return any(fnmatch.fnmatch(path, p) or fnmatch.fnmatch(base, p) for p in pats)


def _numstat(args):
    toks = git("diff", "--numstat", "-z", "-M", "--no-color", *args).split("\0")
    st, i = {}, 0
    while i < len(toks):
        t = toks[i]
        i += 1
        if not t:
            continue
        a, d, p = t.split("\t", 2)
        if not p:  # 重命名：路径以 \0 old \0 new 的形式给出
            p = toks[i + 1] if i + 1 < len(toks) else ""
            i += 2
        st[p] = (a, d)
    return st


def _blocks(text):
    cur = None
    for line in text.splitlines():
        if line.startswith("diff --git "):
            if cur:
                yield cur
            cur = [line]
        elif cur is not None:
            cur.append(line)
    if cur:
        yield cur


def _parse(block):
    head = block[0][len("diff --git a/"):]
    n = (len(head) - 3) // 2
    path = head[:n] if head[n:n + 3] == " b/" and head[n + 3:] == head[:n] else head
    status, old, start = "M", None, len(block)
    for i, l in enumerate(block[1:], 1):
        if l.startswith("new file mode"):
            status = "A"
        elif l.startswith("deleted file mode"):
            status = "D"
        elif l.startswith("rename from "):
            status, old = "R", l[12:]
        elif l.startswith("rename to "):
            path = l[10:]
        elif l.startswith(("@@", "Binary files")):
            start = i
            break
    return status, path, old, block[start:]


def _compress_patch(body):
    inner = [l[1:] for l in body if l.startswith("+")]
    hdr = []
    for l in inner:
        if l.startswith(("diff --git", "--- ", "Index: ")):
            break
        hdr.append(l)
    files = [l[4:].split("\t")[0] for l in inner if l.startswith("+++ ")]
    out = ["+" + l for l in hdr[:40]]
    if len(hdr) > 40:
        out.append("[patch header truncated]")
    more = " ..." if len(files) > 20 else ""
    out.append(f"[patch body omitted: {len(inner)} lines; touches: {' '.join(files[:20])}{more}]")
    return out


def pack(args, full=False, max_lines=1500, file_cap=300):
    pre = args[:args.index("--")] if "--" in args else list(args)
    hint = lambda p: f"{shlex.quote(sys.executable)} {shlex.quote(SELF)} --full {' '.join(map(shlex.quote, pre))} -- {shlex.quote(p)}"

    st = _numstat(args)
    items = []
    for b in _blocks(git("diff", *DIFF_OPTS, *args)):
        status, path, old, body = _parse(b)
        prio = 2 if _match(path, NOISE) else 1 if _match(path, LOW) else 0
        items.append((prio, status, path, old, body))
    items.sort(key=lambda x: x[0])  # 稳定排序：源码 → 文档/测试 → 噪声

    out, used, deferred = [], 0, []
    for prio, status, path, old, body in items:
        a, d = st.get(path, ("?", "?"))
        name = f"{old} -> {path}" if old else path
        head = f"### {status} {name} +{a}/-{d}"
        if status == "D":
            out.append(head + " [deleted]")
            continue
        if prio == 2 and not full:
            out.append(head + " [noise, skipped]")
            continue
        if any(l.startswith("Binary files") for l in body):
            out.append(head + " [binary]")
            continue
        if not full and status == "A" and path.endswith(PATCH_EXT):
            body = _compress_patch(body)
        if not body:
            out.append(head + (" [rename only]" if status == "R" else " [mode only]"))
            continue
        if not full and used >= max_lines:
            deferred.append(f"  {status} {name} +{a}/-{d}")
            continue
        cap = len(body) if full else min(file_cap, max_lines - used)
        out.append(head)
        out.extend(body[:cap])
        used += min(cap, len(body))
        if len(body) > cap:
            out.append(f"[truncated {len(body) - cap} lines; more: {hint(path)}]")
    if deferred:
        out.append(f"[budget reached: {len(deferred)} files not shown; per file: {hint('<path>')}]")
        out.extend(deferred)
    return "\n".join(out)


if __name__ == "__main__":
    a = sys.argv[1:]
    kw = {}
    while a and a[0] in ("--full", "--max-lines", "--file-cap"):
        o = a.pop(0)
        if o == "--full":
            kw["full"] = True
        elif o == "--max-lines":
            kw["max_lines"] = int(a.pop(0))
        else:
            kw["file_cap"] = int(a.pop(0))
    print(pack(a, **kw))
