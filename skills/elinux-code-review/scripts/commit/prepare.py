#!/usr/bin/env python3
"""一次调用生成审查所需的全部上下文（context pack），减少工具调用次数和重复输出。

用法:
  prepare.py                  自动模式：工作区有改动时输出 @next auto-commit，否则审查 HEAD
  prepare.py <commit-ish>     指定模式：只审查该提交，不做任何提交操作
  prepare.py --after-commit   自动模式提交完成后调用：审查 HEAD，不重复输出 diff
选项: --no-diff  --no-checkpatch  --max-lines N
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import PurePosixPath as P

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gitview import Snapshot, git, repo_root  # noqa: E402
import diffpack        # noqa: E402
import related_code    # noqa: E402
import related_yocto   # noqa: E402

META_EXT = (".bb", ".bbappend", ".bbclass", ".inc", ".conf")
SRC_EXT = {".c", ".cc", ".cpp", ".h", ".hpp", ".py", ".go", ".rs", ".java", ".js", ".ts"}
META_DIR = re.compile(r"(^|/)(recipes-[^/]*|conf|classes[^/]*)/")


def ensure_exclude():
    """把 eldk-output/（新输出规范）与旧版 review-*.txt 加入 .git/info/exclude，避免被提交。"""
    ex = git("rev-parse", "--git-path", "info/exclude").strip()
    os.makedirs(os.path.dirname(ex) or ".", exist_ok=True)
    try:
        with open(ex, encoding="utf-8") as fh:
            content = fh.read()
    except OSError:
        content = ""
    lines = content.splitlines()
    missing = [pattern for pattern in ("eldk-output/", "review-*.txt") if pattern not in lines]
    if missing:
        with open(ex, "a", encoding="utf-8") as fh:
            prefix = "\n" if content and not content.endswith("\n") else ""
            fh.write(prefix + "\n".join(missing) + "\n")


KIT_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                        "..", "..", "..", ".."))
CHECK_RESULT_HELPER = os.path.join(KIT_ROOT, "shared", "scripts", "check_result.py")


def emit_checkpatch_report(snap, report_dir, result, command):
    """把 commit 模式下 checkpatch 的输出落成 check-result.json，供 quality_gate --check-report 消费。

    该报告只覆盖 checkpatch（coverage.compile=false），单独使用会被 quality_gate 以
    "缺少 W=1 编译证据"阻断；完整绿门需要把 check_driver.sh 的 check-result.json 一并传入。
    """
    base = f"commit-{snap.short}"
    log_path = os.path.join(report_dir, base + ".checkpatch.log")
    manifest_path = os.path.join(report_dir, base + ".checkpatch.manifest.tsv")
    out_path = os.path.join(report_dir, base + ".check-result.json")
    try:
        with open(log_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(result.stdout or "")
        # TSV: name, category, exit_code, log_path, required, note, command
        row = ["checkpatch", "static", str(result.returncode), os.path.abspath(log_path), "1",
               "commit 模式仅 checkpatch；未运行 W=1 编译/sparse/smatch", command]
        row = [str(cell).replace("\t", " ").replace("\r", " ").replace("\n", " ") for cell in row]
        with open(manifest_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\t".join(row) + "\n")
        if not os.path.isfile(CHECK_RESULT_HELPER):
            print("# check-report 未生成: 缺少 shared/scripts/check_result.py")
            return
        proc = subprocess.run([sys.executable, CHECK_RESULT_HELPER, "build",
                               "--manifest", manifest_path, "--out", out_path, "--suite", "commit"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        if os.path.isfile(out_path):
            print(f"@checkreport {out_path}")
            print("# 说明: 该证据只覆盖 checkpatch；quality_gate 还会要求 W=1 编译与静态检查证据，"
                  "请追加 check_driver.sh 生成的 check-result.json（--check-report 可重复）。")
        else:
            print("# check-report 未生成: " + (proc.stderr or proc.stdout or "").strip()[:500])
    except OSError as exc:
        print(f"# check-report 未生成: {exc}")


def repo_type(snap):
    """按目标提交的文件树判断仓库类型，不依赖工作区。"""
    if all(snap.exists(p) for p in ("Kconfig", "MAINTAINERS", "scripts/checkpatch.pl")) and \
       git("cat-file", "-t", f"{snap.commit}:kernel", ok=(0, 128)).strip() == "tree":
        return "kernel"
    if not any(f == "conf/layer.conf" or f.endswith("/conf/layer.conf") for f in snap.tracked()):
        return "code"
    # layer 仓库中出现元数据目录以外的源码改动时，归为 mixed
    for f in snap.changed():
        if f.endswith(META_EXT) or META_DIR.search(f):
            continue
        if P(f).suffix in SRC_EXT:
            return "mixed"
    return "yocto"


def main():
    opts, pos, it = {}, [], iter(sys.argv[1:])
    for x in it:
        if x == "--max-lines":
            opts["max"] = int(next(it))
        elif x in ("--after-commit", "--no-diff", "--no-checkpatch"):
            opts[x] = True
        elif x.startswith("-"):
            sys.exit(f"ERROR: 不支持的参数: {x}")
        else:
            pos.append(x)

    root = repo_root()
    ensure_exclude()
    dirty = git("status", "--porcelain").strip()

    if opts.get("--after-commit"):
        rev, mode, committed = "HEAD", "auto", "yes"
    elif pos:
        rev, mode, committed = pos[0], "specified", "no"
        if ".." in rev:
            sys.exit(f"ERROR: 只支持单个提交，不支持范围: {rev}")
        if len(pos) > 1:
            print(f"# ignored args: {' '.join(pos[1:])}")
    elif dirty:
        print("@next auto-commit")
        lines = dirty.splitlines()
        print("\n".join(lines[:40]))
        if len(lines) > 40:
            print(f"... +{len(lines) - 40} files")
        return
    else:
        rev, mode, committed = "HEAD", "auto", "no"

    snap = Snapshot(rev)
    rtype = repo_type(snap)
    head = git("rev-parse", "--verify", "--quiet", "HEAD", ok=(0, 1)).strip()
    tools = [t for t in ("codegraph", "kernel-analyze") if shutil.which(t)]
    base = "empty-tree" if not snap.parents else snap.base[:12]

    print(f"@meta mode={mode} commit={snap.commit} short={snap.short} base={base} "
          f"head={'yes' if snap.commit == head else 'no'} "
          f"merge={'yes(first-parent)' if snap.is_merge else 'no'} "
          f"wt={'dirty' if dirty else 'clean'} type={rtype} auto_commit={committed} "
          f"tools={','.join(tools) or '-'}")
    report_dir = os.path.join(root, "eldk-output", "reports", "code-review", "commit")
    os.makedirs(report_dir, exist_ok=True)
    print(f"@report {report_dir}/review-{snap.short}.txt")
    if committed == "no":  # 自动提交时，提交信息是刚写的，不再回显
        print("@commit " + git("log", "-1", "--date=short",
                               "--format=%s | %an <%ae> | %ad", snap.commit).strip())
        body = git("log", "-1", "--format=%b", snap.commit).strip().splitlines()
        if body:
            print("@body")
            print("\n".join(body[:20]) + (f"\n... +{len(body) - 20} lines" if len(body) > 20 else ""))

    rel = []
    if rtype in ("yocto", "mixed"):
        rel += related_yocto.analyze(snap)
    if rtype in ("code", "kernel", "mixed"):
        rel += related_code.analyze(snap)
    if rel:
        print("@related")
        print("\n".join(rel))

    if rtype == "kernel" and not snap.is_merge and not opts.get("--no-checkpatch") \
       and sys.platform != "win32" \
       and os.access("scripts/checkpatch.pl", os.X_OK):
        cp_cmd = ["./scripts/checkpatch.pl", "--strict", "--terse", "--no-summary",
                  "--show-types", "-g", snap.commit]
        r = subprocess.run(cp_cmd, capture_output=True, text=True, errors="replace")
        items = [l for l in r.stdout.splitlines() if l.strip()]
        print(f"@checkpatch {'clean' if not items else f'{len(items)} items'}")
        print("\n".join(items[:40]) + (f"\n... +{len(items) - 40}" if len(items) > 40 else ""))
        if r.returncode != 0 and not items:
            print(f"# checkpatch exited {r.returncode} without diagnostics; quality gate will treat as failed")
        emit_checkpatch_report(snap, report_dir, r, " ".join(cp_cmd))
    elif rtype == "kernel" and not snap.is_merge and not opts.get("--no-checkpatch"):
        print("# checkpatch skipped (win32 or no scripts/checkpatch.pl); run via SSH per shared/remote-execution.md")
        print("# check-report not generated: quality_gate requires real check evidence and will block")

    if opts.get("--after-commit") or opts.get("--no-diff"):
        print("@diff omitted: reuse the diff shown earlier")
    else:
        # 根提交与空树比较时必须用完整哈希；其他情况用短 ID，缩短提示命令
        base_arg = snap.base if not snap.parents else snap.base[:12]
        print("@diff")
        print(diffpack.pack([base_arg, snap.short], max_lines=opts.get("max", 1500)))


if __name__ == "__main__":
    main()
