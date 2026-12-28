#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""loop_guard.py —— 自动 Loop 熔断与每轮修改/验证结果自动记录器

用于 Loop-1（驱动构建自检）、Loop-2（W1 修复审查回退）、Loop-3（HTML 溢出拆页）等内环控制：
  1. 自动记录每一轮的时间戳、本轮修改摘要/涉及文件/git diff 统计、验证命令/退出码/验证结果摘要
  2. 跟踪每个阶段（stage）的迭代轮次，超过 max_retries 时触发 ABORT_MAX_RETRIES
  3. 对错误日志进行归一化（剥离时间戳、临时目录名），计算 SHA256 错误签名；
     若连续 same_error_abort 轮出现完全相同的错误签名，触发 ABORT_SAME_ERROR（提前熔断转人工）
  4. 支持导出可读的 Markdown 轮次追踪报告（report 子命令或 --history-md）

用法:
    python shared/scripts/loop_guard.py record --state eldk-output/loops/loop.json --stage driver_build \
        --status fail --changes "修正 probe 中时钟释放顺序" --files drv.c \
        --verify-cmd "check_driver.sh -k ... -d ..." --verify-exit 1 --log err.log \
        [--history-md eldk-output/loops/loop-history.md]
    python shared/scripts/loop_guard.py report --state eldk-output/loops/loop.json [--stage driver_build] [--out eldk-output/loops/loop-history.md]
    python shared/scripts/loop_guard.py status --state eldk-output/loops/loop.json [--stage driver_build]
    python shared/scripts/loop_guard.py reset  --state eldk-output/loops/loop.json [--stage driver_build]

退出码:
    0  PASS 或 CONTINUE（可继续下一轮自动迭代）
    2  参数或文件读取错误
    3  ABORT_SAME_ERROR（连续相同错误签名，提前熔断转人工）
    4  ABORT_MAX_RETRIES（达到最大重试轮次，熔断转人工）
"""

import argparse
import contextlib
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time

RE_TIMESTAMP = re.compile(r"\[\s*\d+\.\d+\]|\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?")
RE_TMP_DIR = re.compile(r"/tmp/[A-Za-z0-9_.-]+")


def normalize_error_text(text):
    lines = []
    for raw in text.splitlines():
        line = RE_TIMESTAMP.sub("<TS>", raw)
        line = RE_TMP_DIR.sub("<TMP>", line)
        line = " ".join(line.split())
        if line:
            lines.append(line)
    return "\n".join(lines)


def error_signature(text):
    norm = normalize_error_text(text)
    if not norm:
        return None
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def summarize_log(text, max_len=160):
    if not text:
        return ""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return ""
    # 优先提取含 error/warning/FAIL/溢出 的首行
    for ln in lines:
        if re.search(r"(?:error|warning|FAIL|溢出|Critical)", ln, re.I):
            return ln[:max_len]
    return lines[0][:max_len]


def collect_git_diff_stat():
    try:
        r = subprocess.run(
            ["git", "diff", "--stat"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip().splitlines()[-1].strip()
    except Exception:
        pass
    return ""


def load_state(path):
    if not os.path.isfile(path):
        return {"stages": {}}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        raise ValueError(f"状态文件无法读取或 JSON 非法: {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("stages"), dict):
        raise ValueError(f"状态文件结构非法（需要 object 且包含 stages 对象）: {path}")
    return data


def save_state(path, state):
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".loop-state-", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


@contextlib.contextmanager
def state_lock(path, timeout=15.0):
    """同状态文件的跨进程独占锁；保存为原子 replace。"""
    lock = os.path.abspath(path) + ".lock"
    parent = os.path.dirname(lock)
    if parent:
        os.makedirs(parent, exist_ok=True)
    deadline = time.monotonic() + timeout
    fd = None
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode("ascii"))
            break
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lock) > 120:
                    os.remove(lock)
                    continue
            except OSError:
                pass
            if time.monotonic() >= deadline:
                raise TimeoutError(f"等待状态文件锁超时: {lock}")
            time.sleep(0.05)
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)
        try:
            os.remove(lock)
        except OSError:
            pass


def record_attempt(
    state,
    stage,
    status,
    err_text="",
    max_retries=3,
    same_error_abort=2,
    changes="",
    files=None,
    git_diff_stat="",
    verify_cmd="",
    verify_exit=None,
    verify_summary="",
):
    stages = state.setdefault("stages", {})
    history = stages.setdefault(stage, [])
    iter_no = len(history) + 1
    if status not in ("pass", "fail"):
        raise ValueError("status 只能是 pass 或 fail")
    if status == "pass" and verify_exit not in (None, 0):
        raise ValueError("status=pass 与 --verify-exit 非零矛盾，不能记录为通过")
    sig = None if status == "pass" else error_signature(err_text)
    now_iso = datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")

    if not verify_summary:
        verify_summary = "校验通过" if status == "pass" else (summarize_log(err_text) or "校验失败")

    entry = {
        "iter": iter_no,
        "timestamp": now_iso,
        "status": status,
        "changes": changes or ("初始生成/本轮无代码改动" if iter_no == 1 else "增量修正"),
        "files": list(files) if files else [],
        "git_diff_stat": git_diff_stat,
        "verify": {
            "cmd": verify_cmd,
            "exit_code": verify_exit if verify_exit is not None else (0 if status == "pass" else 1),
            "summary": verify_summary,
        },
        "error_sig": sig,
    }
    history.append(entry)

    if status == "pass":
        entry["action"] = "PASS"
        return {"action": "PASS", "exit_code": 0, "iter": iter_no, "error_sig": None, "reason": "本轮校验通过", "entry": entry}

    if sig is not None and same_error_abort >= 2 and len(history) >= same_error_abort:
        tail = history[-same_error_abort:]
        if all(x["status"] == "fail" and x["error_sig"] == sig for x in tail):
            entry["action"] = "ABORT_SAME_ERROR"
            return {
                "action": "ABORT_SAME_ERROR",
                "exit_code": 3,
                "iter": iter_no,
                "error_sig": sig,
                "reason": f"连续 {same_error_abort} 轮出现相同错误签名 ({sig})，提前熔断转人工",
                "entry": entry,
            }

    fail_count = sum(1 for x in history if x["status"] == "fail")
    if fail_count >= max_retries:
        entry["action"] = "ABORT_MAX_RETRIES"
        return {
            "action": "ABORT_MAX_RETRIES",
            "exit_code": 4,
            "iter": iter_no,
            "error_sig": sig,
            "reason": f"失败次数已达上限 ({fail_count}/{max_retries})，熔断转人工",
            "entry": entry,
        }

    entry["action"] = "CONTINUE"
    return {
        "action": "CONTINUE",
        "exit_code": 0,
        "iter": iter_no,
        "error_sig": sig,
        "reason": f"允许继续自动修复（失败 {fail_count}/{max_retries}）",
        "entry": entry,
    }


def render_history_markdown(state, stage=None):
    lines = ["# 自动 Loop 迭代与验证追踪记录", ""]
    stages = state.get("stages", {})
    target_keys = [stage] if stage else list(stages.keys())
    if not target_keys or all(not stages.get(k) for k in target_keys):
        lines.append("暂无迭代记录。")
        return "\n".join(lines) + "\n"

    for k in target_keys:
        hist = stages.get(k, [])
        if not hist:
            continue
        lines.extend([
            f"## 阶段：`{k}`（共 {len(hist)} 轮）",
            "",
            "| 轮次 | 时间 | 本轮修改内容 | 涉及文件 | 验证命令与退出码 | 验证结果摘要 | 判定动作 |",
            "|---:|---|---|---|---|---|---|",
        ])
        for x in hist:
            v = x.get("verify", {})
            files_str = ", ".join(f"`{os.path.basename(p)}`" for p in x.get("files", [])) or "-"
            chg = str(x.get("changes", "")).replace("|", "\\|").replace("\n", " ")
            if x.get("git_diff_stat"):
                chg += f" ({x['git_diff_stat']})"
            vcmd = str(v.get("cmd", "")).replace("|", "\\|") or "-"
            vcode = v.get("exit_code", "-")
            vsum = str(v.get("summary", "")).replace("|", "\\|").replace("\n", " ")
            act = x.get("action", x.get("status", "-"))
            ts = str(x.get("timestamp", "-"))
            lines.append(
                f"| #{x['iter']} | {ts} | {chg} | {files_str} | `{vcmd}` (exit {vcode}) | {vsum} | **{act}** |"
            )
        lines.append("")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="自动 Loop 熔断与每轮修改/验证结果记录器")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_rec = sub.add_parser("record", help="记录本轮修改与验证结果并判定是否继续/熔断")
    p_rec.add_argument("--state", required=True, help="状态 JSON 文件路径")
    p_rec.add_argument("--stage", required=True, help="阶段名称（如 driver_build / w1_review / deck_overflow）")
    p_rec.add_argument("--status", required=True, choices=["pass", "fail"], help="本轮验证结果")
    p_rec.add_argument("--changes", default="", help="本轮修改内容说明")
    p_rec.add_argument("--files", nargs="*", default=[], help="本轮涉及修改的文件列表")
    p_rec.add_argument("--git-diff", action="store_true", help="自动附带 git diff --stat 摘要")
    p_rec.add_argument("--verify-cmd", default="", help="本轮执行的验证命令")
    p_rec.add_argument("--verify-exit", type=int, default=None, help="验证命令退出码")
    p_rec.add_argument("--verify-summary", default="", help="验证结果摘要（缺省从 --log 自动提取）")
    p_rec.add_argument("--log", help="验证/错误日志文件路径")
    p_rec.add_argument("--stdin", action="store_true", help="从标准输入读取错误日志")
    p_rec.add_argument("--max-retries", type=int, default=3, help="最大失败轮次（默认 3）")
    p_rec.add_argument("--same-error-abort", type=int, default=2, help="连续同错熔断阈值（默认 2）")
    p_rec.add_argument("--history-md", help="同步导出 Markdown 迭代追踪表到指定路径")
    p_rec.add_argument("--json", action="store_true", help="输出 JSON")

    p_rep = sub.add_parser("report", help="导出可读的 Markdown 轮次追踪记录")
    p_rep.add_argument("--state", required=True)
    p_rep.add_argument("--stage")
    p_rep.add_argument("--out", help="输出文件路径（缺省打印到 stdout）")

    p_stat = sub.add_parser("status", help="查看当前状态")
    p_stat.add_argument("--state", required=True)
    p_stat.add_argument("--stage")
    p_stat.add_argument("--json", action="store_true")

    p_rst = sub.add_parser("reset", help="重置状态")
    p_rst.add_argument("--state", required=True)
    p_rst.add_argument("--stage")

    args = ap.parse_args(argv)

    if args.cmd == "record":
        err_text = ""
        if args.log:
            if not os.path.isfile(args.log):
                print(f"[loop_guard] 日志文件不存在: {args.log}", file=sys.stderr)
                return 2
            with open(args.log, "r", encoding="utf-8", errors="replace") as f:
                err_text = f.read()
        elif args.stdin:
            err_text = sys.stdin.read()

        diff_stat = collect_git_diff_stat() if args.git_diff else ""
        try:
            with state_lock(args.state):
                state = load_state(args.state)
                res = record_attempt(
                    state, args.stage, args.status, err_text=err_text,
                    max_retries=args.max_retries, same_error_abort=args.same_error_abort,
                    changes=args.changes, files=args.files, git_diff_stat=diff_stat,
                    verify_cmd=args.verify_cmd, verify_exit=args.verify_exit,
                    verify_summary=args.verify_summary)
                save_state(args.state, state)
        except (OSError, ValueError, TimeoutError) as exc:
            print(f"[loop_guard] 状态/参数错误: {exc}", file=sys.stderr)
            return 2

        if args.history_md:
            md = render_history_markdown(state)
            parent = os.path.dirname(os.path.abspath(args.history_md))
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(args.history_md, "w", encoding="utf-8") as f:
                f.write(md)

        if args.json:
            print(json.dumps(res, ensure_ascii=False))
        else:
            e = res["entry"]
            print(
                f"[loop_guard] stage={args.stage} iter={res['iter']} action={res['action']} "
                f"| 修改: {e['changes']} | 验证: {e['verify']['summary']} | {res['reason']}"
            )
        return res["exit_code"]

    if args.cmd == "report":
        try:
            state = load_state(args.state)
        except (OSError, ValueError) as exc:
            print(f"[loop_guard] 状态错误: {exc}", file=sys.stderr)
            return 2
        md = render_history_markdown(state, stage=args.stage)
        if args.out:
            parent = os.path.dirname(os.path.abspath(args.out))
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(args.out, "w", encoding="utf-8") as f:
                f.write(md)
        else:
            print(md, end="")
        return 0

    if args.cmd == "status":
        try:
            state = load_state(args.state)
        except (OSError, ValueError) as exc:
            print(f"[loop_guard] 状态错误: {exc}", file=sys.stderr)
            return 2
        out = state["stages"].get(args.stage, []) if args.stage else state["stages"]
        if args.json:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        else:
            print(json.dumps(out, ensure_ascii=False))
        return 0

    if args.cmd == "reset":
        try:
            with state_lock(args.state):
                state = load_state(args.state)
                if args.stage:
                    state["stages"].pop(args.stage, None)
                else:
                    state["stages"] = {}
                save_state(args.state, state)
        except (OSError, ValueError, TimeoutError) as exc:
            print(f"[loop_guard] 状态/参数错误: {exc}", file=sys.stderr)
            return 2
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
