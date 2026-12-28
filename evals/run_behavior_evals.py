#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""run_behavior_evals.py —— 行为评测自动化 Runner（pass@k / 每次独立工作目录 / 超时终止）

注意：workdir 只是每次运行的独立普通目录，不是安全沙箱。被测 agent 与 runner 同用户、
同文件系统；不要把这项评测当作对抗性隔离。需要隔离时请在容器/低权限用户下运行。

用法:
    python evals/run_behavior_evals.py --agent-cmd "my_agent --prompt {prompt_file} --out {output_file} --cwd {workdir}" \
        [--skill elinux-driver-dev] [--runs 3] [--success-criterion pass_pow_k] [--out-dir eldk-output/evals/behavior]

占位符：{prompt_file} {output_file} {workdir} {kit}。
指标：每次 run-N 都先删除重建，拒绝继承旧 output/workdir。agent 非零退出或超时一律失败。
pass@1 = 每用例 k 次中成功的比例；pass@k = 至少一次成功；pass^k = 全部成功。
默认判定标准 pass^k（稳定通过）；可显式 --success-criterion pass_at_k。
"""
import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time

EVALS_DIR = os.path.dirname(os.path.abspath(__file__))
KIT_ROOT = os.path.dirname(EVALS_DIR)
sys.path.insert(0, EVALS_DIR)
import run_evals  # noqa: E402


def build_prompt(case_dir):
    expected, inp = run_evals.load_case(case_dir)
    skill = expected.get("skill", "")
    sdir = os.path.join(KIT_ROOT, "skills", skill)
    return (
        f"读取并遵循技能 {sdir}/SKILL.md（按需读取其 references/ 与套件 shared/ 模板），"
        f"然后处理下面的用户请求。只输出最终交付物。\n\n---\n\n{inp}"
    )


def read_metrics(output_file):
    metrics_path = output_file + ".metrics.json"
    if os.path.isfile(metrics_path):
        try:
            with open(metrics_path, encoding="utf-8") as f:
                data = json.load(f)
            return {
                "total_tokens": int(data.get("total_tokens", 0)),
                "tool_calls": int(data.get("tool_calls", 0)),
                "estimated": False,
            }
        except (OSError, ValueError, TypeError):
            pass
    if os.path.isfile(output_file):
        with open(output_file, encoding="utf-8", errors="replace") as f:
            txt = f.read()
        return {"total_tokens": max(1, len(txt) // 4) if txt.strip() else 0,
                "tool_calls": None, "estimated": True}
    return {"total_tokens": 0, "tool_calls": None, "estimated": True}


def _kill_process_tree(proc):
    """超时后杀掉整个进程树，而不是只放弃等待 shell。"""
    if os.name == "nt":
        taskkill = shutil.which("taskkill") or os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe")
        try:
            subprocess.run([taskkill, "/PID", str(proc.pid), "/T", "/F"],
                           capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            proc.kill()
        except OSError:
            pass
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (OSError, ProcessLookupError):
        try:
            proc.kill()
        except OSError:
            pass


def _run_agent(cmd, cwd, timeout):
    """返回 (returncode, stdout, stderr, timed_out)。超时会终止进程树后再回收管道。"""
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(cmd, shell=True, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace", **kwargs)
    try:
        out, err = proc.communicate(timeout=timeout)
        return proc.returncode, out or "", err or "", False
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        try:
            out, err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, err = proc.communicate()
        return 124, out or "", err or "", True


def run_single_attempt(case_dir, case_slug, run_idx, agent_cmd, out_dir, timeout):
    run_dir = os.path.join(out_dir, case_slug, f"run-{run_idx}")
    workdir = os.path.join(run_dir, "workdir")
    # 绝不继承上一次的输出、metrics 或 workdir 产物
    if os.path.lexists(run_dir):
        shutil.rmtree(run_dir)
    os.makedirs(workdir, exist_ok=True)
    prompt_file = os.path.join(run_dir, "prompt.md")
    output_file = os.path.join(run_dir, "output.md")
    with open(prompt_file, "w", encoding="utf-8") as f:
        f.write(build_prompt(case_dir))

    cmd = (agent_cmd.replace("{prompt_file}", prompt_file).replace("{output_file}", output_file)
           .replace("{workdir}", workdir).replace("{kit}", KIT_ROOT))
    t0 = time.monotonic()
    agent_rc, stdout, stderr, timed_out = _run_agent(cmd, workdir, timeout)
    duration_s = round(time.monotonic() - t0, 3)
    if not os.path.isfile(output_file) and stdout.strip():
        with open(output_file, "w", encoding="utf-8") as f:
            f.write(stdout)
    if not os.path.isfile(output_file):
        with open(output_file, "w", encoding="utf-8") as f:
            f.write("")
    with open(os.path.join(run_dir, "agent.stderr.txt"), "w", encoding="utf-8") as f:
        f.write(stderr)

    score = run_evals.score_case(case_dir, output_file, workdir=workdir)
    metrics = read_metrics(output_file)
    return {
        "run": run_idx,
        "ok": (not timed_out) and agent_rc == 0 and score["ok"],
        "timed_out": timed_out,
        "agent_exit": agent_rc,
        "duration_s": duration_s,
        "total_tokens": metrics["total_tokens"],
        "tokens_estimated": metrics["estimated"],
        "tool_calls": metrics["tool_calls"],
        "passed_assertions": score["passed"],
        "total_assertions": score["total"],
        "results": score["results"],
    }


def aggregate_case(case_dir, attempts):
    k = len(attempts)
    succeeded = sum(1 for a in attempts if a["ok"])
    avg_dur = round(sum(a["duration_s"] for a in attempts) / k, 3) if k else 0.0
    avg_tok = round(sum(a["total_tokens"] for a in attempts) / k, 1) if k else 0.0
    return {
        "case": run_evals._safe_relpath(case_dir, KIT_ROOT),
        "skill": run_evals.load_case(case_dir)[0].get("skill", "?"),
        "runs": k,
        "successes": succeeded,
        "pass_at_1": round(succeeded / k, 4) if k else 0.0,
        "pass_at_k": any(a["ok"] for a in attempts),
        "pass_pow_k": bool(attempts) and all(a["ok"] for a in attempts),
        "avg_duration_s": avg_dur,
        "avg_tokens": avg_tok,
        "attempts": attempts,
    }


def render_markdown(summary):
    lines = [
        "# 行为评测回归报告", "",
        f"- **用例总数**：{summary['total_cases']}",
        f"- **每用例采样轮次 (k)**：{summary['runs_per_case']}",
        f"- **pass@1（各次尝试平均成功率）**：{summary['pass_at_1_rate']:.1%}",
        f"- **pass@{summary['runs_per_case']}（至少一次通过）**：{summary['pass_at_k_rate']:.1%} ({summary['pass_at_k_count']}/{summary['total_cases']})",
        f"- **pass^{summary['runs_per_case']}（k 次全通过）**：{summary['pass_pow_k_rate']:.1%} ({summary['pass_pow_k_count']}/{summary['total_cases']})",
        f"- **成功判定口径**：`{summary['success_criterion']}`",
        f"- **平均耗时 / 用例**：{summary['avg_duration_s']} s",
        f"- **平均输出 Token / 用例**：{summary['avg_tokens']}", "",
        "| 用例 | 技能 | pass@1 | pass@k | pass^k | 平均耗时 (s) | 平均 Token |",
        "|---|---|---:|:-:|:-:|---:|---:|",
    ]
    for c in summary["cases"]:
        lines.append(
            f"| `{c['case']}` | `{c['skill']}` | {c['pass_at_1']:.0%} | "
            f"{'PASS' if c['pass_at_k'] else 'FAIL'} | {'PASS' if c['pass_pow_k'] else 'FAIL'} | "
            f"{c['avg_duration_s']} | {c['avg_tokens']} |")
    return "\n".join(lines) + "\n"


def run_suite(agent_cmd, out_dir, skill=None, case_filter=None, runs=1, timeout=180,
              success_criterion="pass_pow_k"):
    if runs < 1:
        raise ValueError("runs 必须 >= 1")
    if timeout <= 0:
        raise ValueError("timeout 必须 > 0")
    if success_criterion not in ("pass_pow_k", "pass_at_k"):
        raise ValueError("success_criterion 只能是 pass_pow_k 或 pass_at_k")
    os.makedirs(out_dir, exist_ok=True)
    cases = run_evals.find_cases()
    if skill:
        cases = [c for c in cases if run_evals.load_case(c)[0].get("skill") == skill]
    if case_filter:
        cases = [c for c in cases if case_filter in c]
    if not cases:
        raise ValueError("未匹配到任何评测用例")

    case_reports = []
    for c in cases:
        slug = os.path.relpath(c, EVALS_DIR).replace(os.sep, "__")
        attempts = [run_single_attempt(c, slug, idx, agent_cmd, out_dir, timeout)
                    for idx in range(1, runs + 1)]
        case_reports.append(aggregate_case(c, attempts))

    n = len(case_reports)
    p1_rate = round(sum(c["pass_at_1"] for c in case_reports) / n, 4)
    pk_cnt = sum(1 for c in case_reports if c["pass_at_k"])
    pa_cnt = sum(1 for c in case_reports if c["pass_pow_k"])
    accepted = pa_cnt if success_criterion == "pass_pow_k" else pk_cnt
    summary = {
        "ok": accepted == n,
        "success_criterion": success_criterion,
        "total_cases": n,
        "runs_per_case": runs,
        "pass_at_1_rate": p1_rate,
        "pass_at_1_count": sum(1 for c in case_reports if c["pass_at_1"] == 1.0),
        "pass_at_k_count": pk_cnt,
        "pass_at_k_rate": round(pk_cnt / n, 4),
        "pass_pow_k_count": pa_cnt,
        "pass_pow_k_rate": round(pa_cnt / n, 4),
        "avg_duration_s": round(sum(c["avg_duration_s"] for c in case_reports) / n, 3),
        "avg_tokens": round(sum(c["avg_tokens"] for c in case_reports) / n, 1),
        "cases": case_reports,
    }
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "summary.md"), "w", encoding="utf-8") as f:
        f.write(render_markdown(summary))
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description="行为评测 Runner（每次独立目录、超时终止、稳定通过口径）")
    ap.add_argument("--agent-cmd", required=True, help="执行代理命令模板，支持 {prompt_file} {output_file} {workdir} {kit}")
    ap.add_argument("--skill", help="只运行指定技能的用例")
    ap.add_argument("--case", help="按用例路径子串过滤")
    ap.add_argument("--runs", type=int, default=1, help="每个用例采样次数 k（默认 1）")
    ap.add_argument("--success-criterion", choices=["pass_pow_k", "pass_at_k"], default="pass_pow_k",
                    help="整轮成功口径：默认要求 k 次全过；pass_at_k 只要求每次用例至少一次通过")
    ap.add_argument("--out-dir", default="eldk-output/evals/behavior", help="评测输出目录")
    ap.add_argument("--timeout", type=float, default=180, help="单次调用超时秒数（默认 180）")
    ap.add_argument("--json", action="store_true", help="输出 JSON 汇总")
    args = ap.parse_args(argv)
    if args.runs < 1:
        print("[run_behavior_evals] --runs 必须 >= 1", file=sys.stderr)
        return 2
    try:
        summary = run_suite(args.agent_cmd, args.out_dir, skill=args.skill, case_filter=args.case,
                            runs=args.runs, timeout=args.timeout, success_criterion=args.success_criterion)
    except ValueError as e:
        print(f"[run_behavior_evals] 错误: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"[run_behavior_evals] cases={summary['total_cases']} k={summary['runs_per_case']} "
              f"pass@1={summary['pass_at_1_rate']:.0%} pass@k={summary['pass_at_k_rate']:.0%} "
              f"pass^k={summary['pass_pow_k_rate']:.0%} criterion={summary['success_criterion']} "
              f"avg_dur={summary['avg_duration_s']}s")
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
