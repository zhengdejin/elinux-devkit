#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""quality_gate.py —— 质量门禁：红线一票否决 + 确定性扣分制 + 本轮验证证据 + 每轮独立记录

重要（v2，fail-closed）：
  * CLI 正式判定**必须**用 `--check-report` 提供本轮检查脚本产出的 check-result JSON
    （由 shared/scripts/check_result.py 生成，schema: elinux-devkit/check-result/v1）。
    没有证据、证据不完整（有必需检查未运行）、检查退出码非 0、
    或新增 error/warning 非 0 一律阻断，退出码 2。
  * 不接受手工填写的 `--compile-errors` / `--compile-warnings` / `--static-errors` /
    `--static-warnings`（保留参数名只为报错提示）；检查计数只能来自 check-result。
  * **自动门禁不支持 Major 豁免**：Major 永远命中红线。任何人工豁免走独立审批流程，
    不改变本工具的分数与退出码。`--waived-major` / `--waiver-by` 会被拒绝。
  * 纯计算 API `evaluate(...)` 仍可单独调用做算术 / 单测，但它的默认 0 计数不代表
    真实检查通过；只有 CLI 的 evidence 绑定判定才是正式结论。

红线（任一 → 强制阻断，严禁入库）：
  1. 编译与静态检查：W=1 编译 Error/Warning = 0；checkpatch/sparse/smatch/coccinelle 等
     新增非预期 Error/Warning = 0（经 filter_expected.py 扣除团队预期告警，经 baseline
     比较排除存量；未提供 baseline 时全部按新增计）。
  2. 审查缺陷：Critical = 0 且 Major = 0。
  3. 验证证据：check-result 存在、complete=true、coverage 覆盖 compile 与 static、
     所有必需检查退出码为 0。任何未运行/未知/失败都阻断。

量化评分（从 100 分起扣，下限 0；已含 Warning）：
  Critical −40/个、Major −15/个、Minor −3/个、Suggestion −1/个、
  W=1 编译新增 Warning −2/条、新增非预期静态 Warning −2/条。
  编译 Error 与静态 Error 只命中红线，不另扣分。

判定：
  证据不足或命中红线                         → 强制阻断（严禁入库）
  红线未命中且 score >= 85                  → 绿色通道（可合入仓库）
  红线未命中且 70 <= score < 85             → 带病提醒（建议清理后再合入，非阻断）
  红线未命中且 score < 70                   → 强制阻断（严禁入库）

每轮评分留痕（默认开启）：
  每次 CLI 评分都会在 --record-dir（默认 <项目根>/eldk-output/score-records）下按 stage 建
  子目录，创建一个全新的 JSON 记录文件：round-NNNN_<UTC时间>_<随机ID>.json。
  轮次号在 stage 级独占锁内分配，并发调用不会撞号；stage 目录名带原文哈希，清洗后
  同名/大小写不同的 stage 仍互不冲突。记录含环境、检查证据摘要、分数、扣分项明细、
  红线状态以及本轮修改点/修改原因（--change + --reason）。--no-record 仅用于临时复算，
  正式评审轮次禁止关闭。

用法：
  python shared/scripts/quality_gate.py --check-report CHECK_RESULT.json
                                        [--critical N] [--major N] [--minor N] [--suggestion N]
                                        [--json] [--record-dir DIR] [--stage NAME] [--target ITEM]
                                        [--change POINT --reason WHY]... \
                                        [--files FILE...] [--reviewer NAME] [--no-record]
  python shared/scripts/quality_gate.py --list-records [--record-dir DIR] [--stage NAME] [--json]

退出码：0 绿色通道；1 带病提醒；2 强制阻断 / 证据不足 / 参数错误 / 记录写入失败。
规则与报告模板见 shared/quality-gate.md。
"""

import argparse
import datetime
import hashlib
import json
import os
import platform
import random
import re
import shutil
import socket
import subprocess
import sys
import time
import uuid

MAX_SCORE = 100
GREEN_SCORE = 85
WARN_SCORE = 70
DEDUCTIONS = {
    "critical": 40,
    "major": 15,
    "minor": 3,
    "suggestion": 1,
    "compile_warnings": 2,
    "static_warnings": 2,
}
LEVELS = ("critical", "major", "minor", "suggestion", "compile_warnings", "static_warnings")
EXIT_CODES = {"green": 0, "warn": 1, "block": 2}
SCHEMA = "elinux-devkit/quality-round/v2"
SCORING_PROFILE = "redline-veto+deterministic-score-v2-evidence-required"
CHECK_RESULT_SCHEMA = "elinux-devkit/check-result/v1"
DEFAULT_RECORD_REL = os.path.join("eldk-output", "score-records")
PROJECT_MARKERS = (".embedded-kit.yaml", ".git", "eldk-output")
WAIVER_POLICY = "major-is-always-redline-automated-waivers-not-supported"


def _non_negative(name, value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} 必须是非负整数")


def deduction_formula(result):
    c = result["counts"]
    return (
        f"max(0, 100 − 40×{c['critical']} − 15×{c['major']} − 3×{c['minor']} "
        f"− 1×{c['suggestion']} − 2×{c['compile_warnings']} − 2×{c['static_warnings']}) "
        f"= {result['score']}/100"
    )


def evaluate(critical=0, major=0, minor=0, suggestion=0, static_warnings=0,
             static_errors=0, compile_errors=0, compile_warnings=0, waived_major=0,
             waiver_by=None):
    """纯算术 API：按红线一票否决 + 确定性扣分制计算，返回可 JSON 序列化的 dict。

    该函数不做证据校验（CLI 才做）；默认全 0 只表示"假设没有任何问题"的算术结果，
    绝不是"检查通过"。自动门禁不支持 Major 豁免：waived_major/waiver_by 非空即报错。
    """
    if waived_major not in (0, None) or waiver_by not in (None, ""):
        raise ValueError("自动门禁不支持 Major 豁免（Major 永远命中红线）；"
                         "人工豁免走独立审批流程，不能改变本工具判定")
    for name, value in (
        ("critical", critical), ("major", major), ("minor", minor),
        ("suggestion", suggestion), ("static_warnings", static_warnings),
        ("compile_warnings", compile_warnings),
        ("static_errors", static_errors), ("compile_errors", compile_errors),
    ):
        _non_negative(name, value)

    counts = {
        "critical": critical,
        "major": major,
        "minor": minor,
        "suggestion": suggestion,
        "compile_warnings": compile_warnings,
        "static_warnings": static_warnings,
        "static_errors": static_errors,
        "compile_errors": compile_errors,
    }
    deductions = {level: counts[level] * DEDUCTIONS[level] for level in LEVELS}
    total_deducted = sum(deductions.values())
    score = max(0, MAX_SCORE - total_deducted)

    redline_reasons = []
    if critical > 0:
        redline_reasons.append(f"Critical={critical}")
    if major > 0:
        redline_reasons.append(f"Major={major}（自动门禁不支持豁免）")
    if compile_errors > 0:
        redline_reasons.append(f"W=1 编译 Error={compile_errors}")
    if compile_warnings > 0:
        redline_reasons.append(f"W=1 编译新增 Warning={compile_warnings}")
    if static_errors > 0:
        redline_reasons.append(f"新增非预期静态 Error={static_errors}")
    if static_warnings > 0:
        redline_reasons.append(f"新增非预期静态 Warning={static_warnings}")
    redline_hit = bool(redline_reasons)

    if redline_hit:
        decision, verdict = "block", "强制阻断：严禁入库（命中红线）"
    elif score >= GREEN_SCORE:
        decision, verdict = "green", "绿色通道：可合入仓库（≥85 分）"
    elif score >= WARN_SCORE:
        decision, verdict = "warn", "带病提醒：建议清理后再合入（70–84 分）"
    else:
        decision, verdict = "block", "强制阻断：严禁入库（低于 70 分）"

    result = {
        "counts": counts,
        "deductions": deductions,
        "base_score": MAX_SCORE,
        "total_deducted": total_deducted,
        "score": score,
        "redline_hit": redline_hit,
        "vetoed": redline_hit,
        "redline_reasons": list(redline_reasons),
        "waiver": {"supported": False, "major": 0, "by": None},
        "waiver_policy": WAIVER_POLICY,
        "decision": decision,
        "verdict": verdict,
        "exit_code": EXIT_CODES[decision],
        "thresholds": {"green": GREEN_SCORE, "warn": WARN_SCORE},
        "evidence": None,
    }
    result["formula"] = deduction_formula(result)
    return result


def render_text(result):
    redline = ("命中（" + "；".join(result["redline_reasons"]) + "）") if result["redline_hit"] else "未命中"
    lines = [
        "质量门禁：红线一票否决 + 确定性扣分制（v2，需验证证据）",
        f"  扣分：{result.get('formula') or deduction_formula(result)}",
        f"  红线门禁：{redline}",
    ]
    evidence = result.get("evidence")
    if evidence:
        for report in evidence.get("reports", []):
            lines.append(
                f"  验证证据：{report['path']}（sha256 {str(report.get('sha256') or '?')[:16]}…，"
                f"generated_at={report.get('generated_at')}，complete={report.get('complete')}，"
                f"ok={report.get('ok')}，coverage={report.get('coverage')}）")
        for gap in evidence.get("gaps", []):
            lines.append(f"  证据缺口：{gap}")
    else:
        lines.append("  验证证据：无（纯算术结果，不能作为正式门禁结论）")
    lines.append(f"  判定：{result['verdict']}")
    record = result.get("record")
    if record:
        lines.append(f"  评分记录：{record['path']}（{record['stage']} 第 {record['round']} 轮）")
    return "\n".join(lines)


# --------------------------------------------------------------------------- 检查证据（check-result）

class EvidenceError(ValueError):
    """check-report 缺失 / 格式非法 / 自相矛盾。CLI 遇到它退出 2，不产生绿色结论。"""


def _require_bool(report, key):
    value = report.get(key)
    if not isinstance(value, bool):
        raise EvidenceError(f"check-report.{key} 必须是布尔值")
    return value


def _validate_counts_obj(obj, label):
    if not isinstance(obj, dict):
        raise EvidenceError(f"check-report.{label} 必须是对象")
    out = {}
    for category in ("compile", "static"):
        part = obj.get(category)
        if not isinstance(part, dict):
            raise EvidenceError(f"check-report.{label}.{category} 缺失")
        out[category] = {}
        for severity in ("errors", "warnings"):
            value = part.get(severity)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise EvidenceError(f"check-report.{label}.{category}.{severity} 必须是非负整数")
            out[category][severity] = value
    return out


def load_check_report(path):
    """读取并校验一个 check-result.json；任何格式问题都抛 EvidenceError（fail-closed）。"""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            report = json.load(fh)
    except (OSError, ValueError) as exc:
        raise EvidenceError(f"无法读取 check-report {path}: {exc}")
    if not isinstance(report, dict):
        raise EvidenceError("check-report 必须是 JSON 对象")
    if report.get("schema") != CHECK_RESULT_SCHEMA:
        raise EvidenceError(
            f"check-report schema 不匹配（需要 {CHECK_RESULT_SCHEMA}，实际 {report.get('schema')!r}）")
    if report.get("generator") != "check_result.py":
        raise EvidenceError("check-report 不是由 shared/scripts/check_result.py 生成（generator 不符）")
    for key in ("complete", "ok", "coverage", "new", "new_issues", "checks", "generated_at"):
        if key not in report:
            raise EvidenceError(f"check-report 缺少字段 {key}")
    _require_bool(report, "complete")
    _require_bool(report, "ok")
    coverage = report.get("coverage")
    if not isinstance(coverage, dict) or not all(isinstance(coverage.get(k), bool)
                                                 for k in ("compile", "static")):
        raise EvidenceError("check-report.coverage 必须含 compile/static 布尔值")
    declared_new = _validate_counts_obj(report["new"], "new")
    checks = report["checks"]
    if not isinstance(checks, list) or not checks:
        raise EvidenceError("check-report.checks 不能为空")
    for check in checks:
        if not isinstance(check, dict) or not isinstance(check.get("name"), str):
            raise EvidenceError("check-report.checks 条目格式错误")
        if not isinstance(check.get("required"), bool):
            raise EvidenceError(f"check-report.checks[{check.get('name')}].required 必须是布尔值")
        if not isinstance(check.get("status"), str) or not check.get("status"):
            raise EvidenceError(f"check-report.checks[{check.get('name')}] 缺少 status")
        exit_code = check.get("exit_code")
        if exit_code is not None and (isinstance(exit_code, bool) or not isinstance(exit_code, int)):
            raise EvidenceError(f"check-report.checks[{check.get('name')}].exit_code 必须是整数或 null")
    required = [c for c in checks if c.get("required") is True]
    if not required:
        raise EvidenceError("check-report.checks 没有任何 required=true 的检查，不能作为门禁证据")
    recomputed_complete = all(
        c.get("exit_code") is not None and c.get("status") != "skipped" for c in required)
    if report["complete"] != recomputed_complete:
        raise EvidenceError("check-report 自相矛盾：complete 与 checks 的必需检查运行状态不一致")
    recomputed_coverage = {
        category: any(c.get("category") == category and c.get("status") != "skipped"
                      for c in required)
        for category in ("compile", "static")
    }
    for category in ("compile", "static"):
        if report["coverage"].get(category) != recomputed_coverage[category]:
            raise EvidenceError(
                f"check-report 自相矛盾：coverage.{category} 与 checks 不一致")
    issues = report["new_issues"]
    if not isinstance(issues, list):
        raise EvidenceError("check-report.new_issues 必须是列表")
    recomputed = {"compile": {"errors": 0, "warnings": 0},
                  "static": {"errors": 0, "warnings": 0}}
    for issue in issues:
        if not isinstance(issue, dict) or not isinstance(issue.get("fingerprint"), str):
            raise EvidenceError("check-report.new_issues 条目缺少 fingerprint")
        category = issue.get("category")
        severity = issue.get("severity")
        count = issue.get("new_count")
        if category not in ("compile", "static") or severity not in ("error", "warning"):
            raise EvidenceError("check-report.new_issues 条目的 category/severity 非法")
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise EvidenceError("check-report.new_issues.new_count 必须是非负整数")
        if count:
            recomputed[category]["errors" if severity == "error" else "warnings"] += count
    # 只要求 new 的编译/静态计数与 new_issues 一致（防止"自报 0 但明细非 0"被采信）
    for category in ("compile", "static"):
        for severity in ("errors", "warnings"):
            if recomputed[category][severity] != declared_new[category][severity]:
                raise EvidenceError(
                    "check-report 自相矛盾：new.%s.%s=%s 与 new_issues 汇总 %s 不一致" % (
                        category, severity, declared_new[category][severity],
                        recomputed[category][severity]))
    return report


def _report_gaps(label, report):
    """返回该报告对门禁证据完整性的缺口（未运行/失败/未覆盖）。"""
    gaps = []
    if report["complete"] is not True:
        gaps.append(f"{label}: check-result.complete=false（存在必需检查未运行或清单为空）")
    for check in report["checks"]:
        name = check.get("name", "?")
        if check.get("required") is not True:
            continue
        status = check.get("status")
        exit_code = check.get("exit_code")
        if exit_code is None or status == "skipped":
            gaps.append(f"{label}: 必需检查 {name} 未运行（status={status}, exit_code={exit_code}）")
        elif exit_code != 0:
            gaps.append(f"{label}: 必需检查 {name} 退出码={exit_code}（即使日志无 error/warning 文本也阻断）")
    new_total = sum(
        report["new"][category][severity]
        for category in ("compile", "static")
        for severity in ("errors", "warnings"))
    if report["ok"] is not True and not gaps and new_total == 0 \
            and report["coverage"].get("compile") and report["coverage"].get("static"):
        # 报告自报未通过，但完整覆盖且无新增问题，又找不到具体原因：不可信任，补缺口。
        # 只覆盖部分类别的报告（如 commit 只跑 checkpatch）由聚合后的 coverage 缺口统一处理。
        gaps.append(f"{label}: check-result.ok=false（报告未通过，原因未分类）")
    return gaps


def aggregate_check_reports(paths, reports=None):
    """校验并聚合一个或多个 check-result。返回 (gate_counts, gaps, evidence_summary)。

    gate_counts 使用 new（相对 baseline 的新增）计数，按 issue 指纹跨报告去重取最大计数。
    """
    if reports is None:
        reports = [load_check_report(path) for path in paths]
    aggregated = {}
    gaps = []
    summary_reports = []
    coverage = {"compile": False, "static": False}
    for path, report in zip(paths, reports):
        label = os.path.basename(path) or path
        gaps.extend(_report_gaps(label, report))
        for key in ("compile", "static"):
            coverage[key] = coverage[key] or bool(report["coverage"].get(key))
        for issue in report["new_issues"]:
            count = issue.get("new_count", 0)
            if not count:
                continue
            fp = issue["fingerprint"]
            entry = aggregated.get(fp)
            if entry is None:
                aggregated[fp] = {
                    "category": issue["category"],
                    "severity": issue["severity"],
                    "count": count,
                }
            else:
                entry["count"] = max(entry["count"], count)
        summary_reports.append({
            "path": os.path.abspath(path),
            "sha256": _sha256_file(path),
            "generated_at": report.get("generated_at"),
            "suite": report.get("suite"),
            "complete": report.get("complete"),
            "ok": report.get("ok"),
            "coverage": report.get("coverage"),
            "new": report.get("new"),
            "existing": report.get("existing"),
            "baseline": report.get("baseline"),
            "notes": report.get("notes", []),
            "checks": [
                {key: check.get(key) for key in
                 ("name", "category", "required", "status", "exit_code", "errors",
                  "warnings", "expected_excluded", "log", "log_sha256")}
                for check in report.get("checks", [])
            ],
        })
    for category, text in (("compile", "W=1 编译"), ("static", "静态检查")):
        if not coverage.get(category):
            gaps.append(f"证据未覆盖{text}（所有 check-report 的 coverage.{category} 均为 false）")
    gaps = list(dict.fromkeys(gaps))
    counts = {
        "compile_errors": 0,
        "compile_warnings": 0,
        "static_errors": 0,
        "static_warnings": 0,
    }
    for entry in aggregated.values():
        key = entry["category"] + ("_errors" if entry["severity"] == "error" else "_warnings")
        counts[key] += entry["count"]
    evidence = {
        "reports": summary_reports,
        "aggregated_new": counts,
        "coverage": coverage,
        "gaps": gaps,
    }
    return counts, gaps, evidence


# --------------------------------------------------------------------------- 轮次评分记录

def find_project_root(start=None):
    """默认记录落项目根：从 start（缺省 cwd）向上找项目标记，找不到则用 start。"""
    origin = os.path.abspath(start or os.getcwd())
    current = origin
    while True:
        if any(os.path.exists(os.path.join(current, marker)) for marker in PROJECT_MARKERS):
            return current
        # 内核源码树根：根 Makefile 同时定义 VERSION/PATCHLEVEL（无 git/config 时也能识别）
        makefile = os.path.join(current, "Makefile")
        try:
            with open(makefile, "r", encoding="utf-8", errors="replace") as fh:
                head = fh.read(4096)
            if re.search(r"^VERSION\s*=", head, re.M) and re.search(r"^PATCHLEVEL\s*=", head, re.M):
                return current
        except OSError:
            pass
        parent = os.path.dirname(current)
        if parent == current:
            return origin
        current = parent


def _safe_stage(stage):
    """stage → 目录名：可读 slug + 原文 sha256 前缀，确保清洗/大小写后仍不冲突。"""
    text = "" if stage is None else str(stage)
    if not text:
        text = "review"
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", text).strip("_-")[:48] or "stage"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    return f"{slug}--{digest}"


def _legacy_safe_stage(stage):
    """v1 的 stage 目录清洗规则（只用于兼容读取旧记录/计算轮次）。"""
    slug = re.sub(r"[^\w.-]+", "_", str(stage or "review"), flags=re.UNICODE).strip(".-_")
    return (slug or "review")[:80]


def _current_user():
    for key in ("USERNAME", "USER", "LOGNAME"):
        value = os.environ.get(key)
        if value:
            return value
    try:
        import getpass
        return getpass.getuser()
    except Exception:
        return None


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_environment(cwd):
    state = {"available": False, "head": None, "branch": None, "dirty": None, "dirty_entries": None}
    exe = shutil.which("git")
    if not exe:
        return state

    def run(*args):
        try:
            proc = subprocess.run([exe, *args], cwd=cwd, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=5)
            return proc.stdout.strip() if proc.returncode == 0 else None
        except Exception:
            return None

    head = run("rev-parse", "HEAD")
    if not head:
        return state
    state["available"] = True
    state["head"] = head
    state["branch"] = run("rev-parse", "--abbrev-ref", "HEAD")
    status = run("status", "--porcelain")
    if status is not None:
        entries = [line for line in status.splitlines() if line.strip()]
        state["dirty"] = bool(entries)
        state["dirty_entries"] = len(entries)
    return state


def _project_environment():
    """从 .embedded-kit.yaml / kitctx 读取评审相关的环境快照（只读）。"""
    info = {"config": None, "project": None}
    try:
        import kitctx  # noqa: F401  (与本脚本同目录)
        config_path = kitctx.find_config()
        if config_path:
            cfg = kitctx.load_yaml(config_path)
            info["config"] = os.path.abspath(config_path)
            keys = (
                ("name", "project.name"),
                ("arch", "project.arch"),
                ("soc", "project.soc"),
                ("board", "project.board"),
                ("kernel_version", "project.kernel.version"),
                ("kernel_version_confirmed", "project.kernel.version_confirmed"),
                ("vendor_tree", "project.kernel.vendor_tree"),
                ("source_path", "project.kernel.source_path"),
                ("build_system", "project.build_system"),
                ("cross_compile", "project.toolchain.cross_compile"),
                ("review_style", "review.style"),
            )
            info["project"] = {name: kitctx.dig(cfg, key) for name, key in keys}
    except Exception as exc:  # 环境采集失败不能影响评分
        info["error"] = f"{type(exc).__name__}: {exc}"
    return info


def _target_environment(targets):
    items = []
    for target in targets or []:
        entry = {"target": target, "exists": os.path.exists(target)}
        if entry["exists"]:
            absolute = os.path.abspath(target)
            entry["absolute"] = absolute
            if os.path.isfile(absolute):
                entry["size_bytes"] = os.path.getsize(absolute)
                try:
                    entry["sha256"] = _sha256_file(absolute)
                except OSError as exc:
                    entry["hash_error"] = str(exc)
        items.append(entry)
    return items


def capture_environment(targets=None, reviewer=None, cwd=None):
    """采集一轮评审的环境：时间、主机/OS/Python/用户、git、项目上下文、目标指纹。"""
    cwd = cwd or os.getcwd()
    now = datetime.datetime.now().astimezone()
    utc = now.astimezone(datetime.timezone.utc)
    project = _project_environment()
    return {
        "captured_at": now.isoformat(timespec="seconds"),
        "captured_at_utc": utc.isoformat(timespec="seconds"),
        "timezone": str(now.tzinfo),
        "hostname": socket.gethostname(),
        "os": platform.platform(),
        "system": platform.system(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "user": _current_user(),
        "reviewer": reviewer or _current_user(),
        "cwd": cwd,
        "git": _git_environment(cwd),
        "project_config": project.get("config"),
        "project": project.get("project"),
        "targets": _target_environment(targets),
        "scoring_profile": SCORING_PROFILE,
    }


def _make_modifications(changes, reasons, files):
    changes = list(changes or [])
    reasons = list(reasons or [])
    files = list(files or [])
    if len(changes) != len(reasons):
        raise ValueError("--change 与 --reason 必须一一对应且数量相同（每个修改点都要写修改原因）")
    modifications = []
    for index, (point, reason) in enumerate(zip(changes, reasons), 1):
        if not str(point).strip() or not str(reason).strip():
            raise ValueError(f"第 {index} 个 --change / --reason 不能为空")
        modifications.append({
            "index": index,
            "point": str(point),
            "reason": str(reason),
            "files": files,
        })
    return modifications


def _deduction_details(result):
    labels = {
        "critical": "Critical 级缺陷",
        "major": "Major 级缺陷",
        "minor": "Minor 级缺陷",
        "suggestion": "Suggestion 级建议",
        "compile_warnings": "W=1 编译新增 Warning",
        "static_warnings": "新增非预期静态 Warning",
    }
    return [
        {
            "key": key,
            "item": labels[key],
            "count": result["counts"][key],
            "unit_deduction": DEDUCTIONS[key],
            "subtotal": result["deductions"][key],
        }
        for key in LEVELS
    ]


class _StageRoundLock:
    """基于 os.mkdir 原子性的跨进程 stage 级互斥锁（Windows/POSIX 均可用）。

    round 的"读最大值 → 创建下一轮文件"必须在同一把锁内完成，否则并发调用会撞号。
    """

    def __init__(self, stage_dir, timeout=20.0, stale_after=10.0):
        self.lock_dir = os.path.join(stage_dir, ".round.lock")
        self.timeout = timeout
        self.stale_after = stale_after

    def __enter__(self):
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                os.mkdir(self.lock_dir)
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.lock_dir) > self.stale_after:
                        os.rmdir(self.lock_dir)
                        continue
                except OSError:
                    pass
                if time.monotonic() > deadline:
                    raise OSError(f"等待轮次锁超时: {self.lock_dir}")
                time.sleep(0.01 + random.random() * 0.02)
            except OSError as exc:
                raise OSError(f"无法创建轮次锁 {self.lock_dir}: {exc}")

    def __exit__(self, exc_type, exc, tb):
        try:
            os.rmdir(self.lock_dir)
        except OSError:
            pass
        return False


def _round_of(record, default=0):
    """把记录里的 round 安全转成 int；畸形值不抛异常。"""
    value = record.get("round", default) if isinstance(record, dict) else default
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value if value > 0 else default
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return default


def _existing_rounds(stage_dir, legacy_dir=None):
    numbers = []
    for directory in (stage_dir, legacy_dir):
        if not directory or not os.path.isdir(directory):
            continue
        try:
            names = os.listdir(directory)
        except OSError:
            continue
        for name in names:
            match = re.match(r"round-(\d+)_", name)
            if match and name.endswith(".json"):
                numbers.append(int(match.group(1)))
    return numbers


def write_round_record(record_dir, stage, result, targets=None, modifications=None,
                       changed_files=None, reviewer=None, evidence=None):
    """写入一个全新的轮次记录文件（独占创建，绝不覆盖已有轮次）。返回元数据。

    轮次号在 stage 级互斥锁内分配，保证并发进程得到不同的 round；stage 目录名带原文
    哈希，清洗后相同/大小写不同的 stage 不会共用目录或轮次序列。
    """
    stage_text = "review" if stage is None or str(stage) == "" else str(stage)
    base = os.path.abspath(record_dir or os.path.join(find_project_root(), DEFAULT_RECORD_REL))
    stage_dir = os.path.join(base, _safe_stage(stage_text))
    os.makedirs(stage_dir, exist_ok=True)
    legacy_dir = os.path.join(base, _legacy_safe_stage(stage_text))

    environment = capture_environment(targets=targets, reviewer=reviewer)
    with _StageRoundLock(stage_dir):
        round_no = max(_existing_rounds(stage_dir, legacy_dir), default=0) + 1
        record_id = uuid.uuid4().hex
        for _attempt in range(8):
            stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
            filename = f"round-{round_no:04d}_{stamp}_{record_id[:8]}.json"
            path = os.path.join(stage_dir, filename)
            record = {
                "schema": SCHEMA,
                "record_id": record_id,
                "record_file": filename,
                "round": round_no,
                "stage": stage_text,
                "stage_key": _safe_stage(stage_text),
                "recorded_at": environment["captured_at"],
                "recorded_at_utc": environment["captured_at_utc"],
                "scoring_profile": SCORING_PROFILE,
                "environment": environment,
                "evidence": evidence if evidence is not None else result.get("evidence"),
                "score": result["score"],
                "decision": result["decision"],
                "verdict": result["verdict"],
                "exit_code": result["exit_code"],
                "redline_hit": result["redline_hit"],
                "redline_reasons": result["redline_reasons"],
                "counts": result["counts"],
                "deductions": result["deductions"],
                "deduction_details": _deduction_details(result),
                "total_deducted": result["total_deducted"],
                "formula": result.get("formula") or deduction_formula(result),
                "thresholds": result["thresholds"],
                "waiver": result["waiver"],
                "waiver_policy": WAIVER_POLICY,
                "modifications": list(modifications or []),
                "changed_files": list(changed_files or []),
            }
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            except FileExistsError:
                record_id = uuid.uuid4().hex
                continue
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                    json.dump(record, fh, ensure_ascii=False, indent=2)
                    fh.write("\n")
            except Exception:
                try:
                    os.remove(path)
                except OSError:
                    pass
                raise
            return {"path": path, "round": round_no, "stage": stage_text, "record": record}
    raise OSError("无法分配唯一的轮次记录文件名")


def list_round_records(record_dir, stage=None):
    """读取已有轮次记录，按 stage / round / 时间排序。只读，不修改任何文件。

    畸形记录（round 非数字等）不会导致崩溃：round 仅在排序时降级为 -1。
    """
    base = os.path.abspath(record_dir or os.path.join(find_project_root(), DEFAULT_RECORD_REL))
    paths = []
    if os.path.isdir(base):
        for root, _dirs, files in os.walk(base):
            for name in files:
                if re.match(r"round-\d+_.*\.json$", name):
                    paths.append(os.path.join(root, name))
    records = []
    for path in sorted(set(paths)):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if stage is not None and data.get("stage") != stage:
            continue
        data = dict(data)
        data["file"] = path
        records.append(data)
    records.sort(key=lambda r: (str(r.get("stage", "")), _round_of(r, -1),
                                str(r.get("recorded_at_utc", ""))))
    return records


def main(argv=None):
    # Windows 管道/重定向时默认编码可能不是 UTF-8，中文判定会编码失败
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="质量门禁：红线一票否决 + 确定性扣分制（需 --check-report 证据）")
    ap.add_argument("--check-report", action="append", default=[],
                    help="本轮检查脚本生成的 check-result.json（可重复；正式判定必填）")
    ap.add_argument("--critical", type=int, default=0, help="Critical 条数，−40/个且命中红线")
    ap.add_argument("--major", type=int, default=0, help="Major 条数，−15/个且命中红线（不支持豁免）")
    ap.add_argument("--minor", type=int, default=0, help="Minor 条数，−3/个")
    ap.add_argument("--suggestion", type=int, default=0, help="Suggestion 条数，−1/个")
    # 以下手工检查计数参数已禁用：保留仅为给出清晰错误，防止模型自报检查结果
    ap.add_argument("--static-warnings", type=int, default=None,
                    help="[已禁用] 检查 Warning 只能来自 --check-report")
    ap.add_argument("--static-errors", type=int, default=None,
                    help="[已禁用] 检查 Error 只能来自 --check-report")
    ap.add_argument("--compile-errors", type=int, default=None,
                    help="[已禁用] 编译 Error 只能来自 --check-report")
    ap.add_argument("--compile-warnings", type=int, default=None,
                    help="[已禁用] 编译 Warning 只能来自 --check-report")
    ap.add_argument("--waived-major", type=int, default=None,
                    help="[已禁用] 自动门禁不支持 Major 豁免，Major 永远命中红线")
    ap.add_argument("--waiver-by", default=None,
                    help="[已禁用] 任意字符串不能解除红线")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--record-dir", default=None,
                    help=f"轮次评分记录目录（默认 <项目根>/{DEFAULT_RECORD_REL.replace(os.sep, '/')}）")
    ap.add_argument("--no-record", action="store_true",
                    help="仅计算、不写轮次记录（仅用于临时复算；正式评分轮次禁止使用）")
    ap.add_argument("--stage", default=None,
                    help="评审阶段/流程名（如 w1_review / w3_self_check / driver_build）；记录缺省为 review")
    ap.add_argument("--target", action="append", default=[],
                    help="被评对象（源文件 / patch / commit / 描述），可重复；文件会记录 sha256")
    ap.add_argument("--change", action="append", default=[],
                    help="本轮修改点（可重复；必须与 --reason 一一对应）")
    ap.add_argument("--reason", action="append", default=[],
                    help="对应修改点的修改原因（可重复；与 --change 一一对应）")
    ap.add_argument("--files", nargs="*", default=[],
                    help="本轮修改涉及的文件列表（写入每条 modification.files 与 changed_files）")
    ap.add_argument("--reviewer", default=None, help="评审人/操作者（缺省当前系统用户）")
    ap.add_argument("--list-records", action="store_true",
                    help="只读列出 --record-dir 中已有轮次记录后退出")
    args = ap.parse_args(argv)
    record_dir = args.record_dir or os.path.join(find_project_root(), DEFAULT_RECORD_REL)

    if args.list_records:
        records = list_round_records(record_dir, args.stage)
        if args.json:
            print(json.dumps(records, ensure_ascii=False, indent=2))
        elif not records:
            print("暂无评分记录")
        else:
            for rec in records:
                print(
                    f"[第 {rec.get('round', '?')} 轮] {rec.get('recorded_at', '-')} "
                    f"{rec.get('stage', '-')} | {rec.get('score', '?')}/100 | "
                    f"{rec.get('decision', '-')} | {rec.get('verdict', '-')} | {rec.get('file', '')}"
                )
        return 0

    try:
        modifications = _make_modifications(args.change, args.reason, args.files)
    except ValueError as exc:
        print(f"[quality_gate] 参数错误: {exc}", file=sys.stderr)
        return 2

    if args.waived_major is not None or args.waiver_by is not None:
        print("[quality_gate] 参数错误: 自动门禁不支持 Major 豁免（--waived-major/--waiver-by 已禁用）。"
              "Major 永远命中红线；人工豁免走独立审批流程，不改变本工具判定。", file=sys.stderr)
        return 2
    manual_flags = [name for name in ("static_warnings", "static_errors", "compile_errors",
                                      "compile_warnings") if getattr(args, name) is not None]
    if manual_flags:
        print("[quality_gate] 参数错误: 不接受手工填写检查计数（"
              + ", ".join("--" + name.replace("_", "-") for name in manual_flags)
              + "）。请用检查脚本生成 check-result，并通过 --check-report 提供。", file=sys.stderr)
        return 2
    if not args.check_report:
        print("[quality_gate] 参数错误: 正式判定必须提供 --check-report <check-result.json>"
              "（由检查脚本/check_result.py 产出）；没有本轮真实验证证据一律阻断。"
              " 仅做算术可用 evaluate() API 或运行单元测试。", file=sys.stderr)
        return 2

    try:
        reports = []
        for path in args.check_report:
            if not os.path.isfile(path):
                raise EvidenceError(f"check-report 不存在: {path}")
            reports.append(load_check_report(path))
        counts, gaps, evidence = aggregate_check_reports(args.check_report, reports)
        result = evaluate(
            critical=args.critical,
            major=args.major,
            minor=args.minor,
            suggestion=args.suggestion,
            compile_errors=counts["compile_errors"],
            compile_warnings=counts["compile_warnings"],
            static_errors=counts["static_errors"],
            static_warnings=counts["static_warnings"],
        )
    except (ValueError, OSError) as exc:
        print(f"[quality_gate] 门禁阻断/证据错误: {exc}", file=sys.stderr)
        return 2

    result["evidence"] = evidence
    if gaps:
        result["redline_hit"] = True
        result["vetoed"] = True
        for gap in gaps:
            result["redline_reasons"].append("验证证据不足: " + gap)
        result["decision"] = "block"
        result["verdict"] = "强制阻断：验证证据不足或检查未通过（不可给出绿色通道）"
        result["exit_code"] = EXIT_CODES["block"]

    if not args.no_record:
        try:
            saved = write_round_record(
                record_dir, args.stage or "review", result,
                targets=args.target, modifications=modifications,
                changed_files=args.files, reviewer=args.reviewer, evidence=evidence,
            )
        except OSError as exc:
            print(f"[quality_gate] 轮次记录写入失败: {exc}", file=sys.stderr)
            return 2
        result["record"] = {
            "path": saved["path"],
            "round": saved["round"],
            "stage": saved["stage"],
        }

    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else render_text(result))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
