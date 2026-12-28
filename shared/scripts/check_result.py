#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""check_result.py —— 把静态/构建检查日志整理成 quality_gate.py 可消费的证据 JSON。

背景：检查脚本的退出码只能说明"有没有发现失败项"，不能说明看了哪些工具、退出码是多少、
哪些是新引入的问题。quality_gate.py 的正式判定要求 --check-report 指向本工具生成的
check-result JSON，缺少该证据（或证据不完整）一律阻断。

输入：检查脚本写出的清单（TSV，每行一个工具运行记录）：
    name <TAB> category <TAB> exit_code <TAB> log_path <TAB> required <TAB> note <TAB> command
  - name       工具名（build_w1 / checkpatch / sparse / smatch / coccicheck / dt_binding:<file>）
  - category   compile 或 static
  - exit_code  工具/命令退出码；未运行写 `-`
  - log_path   原始日志路径；未运行留空
  - required   1 = 必需检查（未运行会导致 complete=false，门禁阻断）；0 = 适用性检查（如
               patch 模式不适用 sparse）
  - note       说明（未运行原因等）
  - command    实际执行的命令（审计用，可留空）

输出（schema: elinux-devkit/check-result/v1）关键字段：
  complete            所有 required 检查都已运行
  coverage.compile / coverage.static   是否覆盖了编译 / 静态检查证据
  counts(当前) / new / existing         去重后的 编译/静态 × error/warning 计数
  checks[]            每项工具：命令、日志路径+sha256、退出码、状态、原始 error/warning 数
  issues[] / new_issues[] / existing_issues[]  带指纹的问题明细（用于基线比较与跨工具去重）
  baseline            基线文件路径、sha256、生成时间；未指定时为 null
  ok / redline_hit    是否可作为绿色门禁证据

规则：
  * 工具退出码非 0 → 该检查 failed（即使日志没有 warning/error 文本），红线。
  * 任何新增 error 或 warning（W=1 编译 warning 也计入）→ 红线；旧的存量靠 --baseline 比较排除。
  * `filter_expected.py` 认定属于团队预期的告警不计入 error/warning（单独记 expected_excluded）。
  * 未提供基线时全部当前问题都算 new（保守）；基线文件无效直接报错，不静默忽略。
  * 同一问题（文件+严重级别+消息）在多个工具日志里出现只计一次（取各日志计数的最大值）。

用法：
  python check_result.py build --manifest tools.tsv --out check-result.json [--baseline prev.json]
                               [--suite review|driver|commit|generic]
退出码：0 可作为门禁绿色证据；1 证据不完整或命中红线；2 参数/IO/格式错误。
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:  # 同目录 helper，缺失时退化为"不扣除预期告警"（更保守，不会漏报）
    import filter_expected  # noqa: E402
except Exception:  # pragma: no cover - 仅在文件不完整时发生
    filter_expected = None

SCHEMA = "elinux-devkit/check-result/v1"
GENERATOR = "check_result.py"
GENERATOR_VERSION = "1.0.0"
CATEGORIES = ("compile", "static")

_GENERIC = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+):(?:(?P<col>\d+):)?\s*"
    r"(?P<sev>fatal error|error|warning|note):\s*(?P<msg>.*)$")
_CHECKPATCH = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+):\s+(?P<sev>ERROR|WARNING|CHECK):\s*"
    r"(?:(?P<type>[A-Za-z0-9_]+):\s*)?(?P<msg>.*)$")
_SMATCH = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+)\s+\S+\(\)\s+(?P<sev>warn|error):\s*(?P<msg>.*)$")
_COCCI = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+):(?P<col>\d+)(?:-\d+)?:\s*"
    r"(?P<sev>WARNING|ERROR)\s*:?\s*(?P<msg>.*)$")
_MODPOST = re.compile(r"^(?P<sev>ERROR|WARNING):\s+(?:modpost:\s+)?(?P<msg>.*)$")
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _norm_file(path):
    text = (path or "").strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.lower()


def _norm_msg(message):
    return re.sub(r"\s+", " ", (message or "").strip())


def _fingerprint(file, severity, message):
    raw = f"{_norm_file(file)}|{severity}|{_norm_msg(message)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def empty_counts():
    return {
        "compile": {"errors": 0, "warnings": 0},
        "static": {"errors": 0, "warnings": 0},
        "total": {"errors": 0, "warnings": 0},
    }


def _add_count(counts, category, severity, n):
    if n <= 0:
        return
    key = "errors" if severity == "error" else "warnings"
    counts[category][key] += n
    counts["total"][key] += n


def _log_kind(tool, log_path):
    if filter_expected is None:
        return None
    if log_path:
        kind = filter_expected.log_kind(log_path)
    else:
        kind = "any"
    low = (tool or "").lower()
    if kind == "any":
        if "checkpatch" in low:
            kind = "checkpatch"
        elif "dt_binding" in low or "binding" in low:
            kind = "binding"
    return kind


def parse_log(tool, category, text, log_path=""):
    """解析一份工具日志，返回 (issues, expected_excluded)。

    issue: {category, severity(error|warning), file, line, message, fingerprint, tool}
    这里只做"日志行 → 诊断"的解析；预期告警在此阶段扣除，基线比较在 build_result 中进行。
    """
    issues = []
    expected = 0
    low = (tool or "").lower()
    kind = _log_kind(tool, log_path)
    is_compile = category == "compile" or "build" in low
    for raw in (text or "").splitlines():
        line = _ANSI.sub("", raw).rstrip("\r")
        if not line.strip():
            continue
        match = None
        severity = None
        type_ = ""
        if "checkpatch" in low:
            match = _CHECKPATCH.match(line)
            if match:
                sev = match.group("sev")
                severity = "error" if sev == "ERROR" else "warning"  # CHECK 也按 warning 计
                type_ = match.group("type") or ""
        if match is None and "smatch" in low:
            match = _SMATCH.match(line)
            if match:
                severity = "error" if match.group("sev").lower() == "error" else "warning"
        if match is None:
            match = _GENERIC.match(line)
            if match:
                sev = match.group("sev").lower()
                if sev == "note":
                    match = None
                else:
                    severity = "error" if sev in ("error", "fatal error") else "warning"
        if match is None and "cocci" in low:
            match = _COCCI.match(line)
            if match:
                severity = "error" if match.group("sev") == "ERROR" else "warning"
        if match is None and is_compile:
            match = _MODPOST.match(line)
            if match:
                severity = "error" if match.group("sev") == "ERROR" else "warning"
        if match is None:
            continue
        if filter_expected is not None and kind is not None and \
                filter_expected.classify(line, kind):
            expected += 1
            continue
        groups = match.groupdict()
        file_ = groups.get("file") or ""
        line_no = int(groups.get("line") or 0)
        msg = _norm_msg(groups.get("msg") or "")
        if type_:
            msg = f"{type_}: {msg}"
        issues.append({
            "category": category,
            "severity": severity,
            "file": _norm_file(file_),
            "line": line_no,
            "message": msg,
            "fingerprint": _fingerprint(file_, severity, msg),
            "tool": tool,
        })
    return issues, expected


def read_manifest(text):
    """解析 TSV 清单。返回 entry dict 列表；格式错误抛 ValueError。"""
    entries = []
    for lineno, raw in enumerate((text or "").splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) < 6:
            raise ValueError(f"清单第 {lineno} 行字段不足（需要 6~7 个 TAB 分隔字段）")
        name, category, exit_code, log_path, required, note = parts[:6]
        command = parts[6] if len(parts) > 6 else ""
        name = name.strip()
        category = category.strip()
        if not name:
            raise ValueError(f"清单第 {lineno} 行缺少工具名")
        if category not in CATEGORIES:
            raise ValueError(f"清单第 {lineno} 行 category 必须是 compile/static: {category!r}")
        exit_text = exit_code.strip()
        if exit_text in ("", "-", "na", "NA", "None", "null"):
            parsed_exit = None
        else:
            try:
                parsed_exit = int(exit_text)
            except ValueError:
                raise ValueError(f"清单第 {lineno} 行 exit_code 不是整数: {exit_text!r}")
        entries.append({
            "name": name,
            "category": category,
            "exit_code": parsed_exit,
            "log": log_path.strip(),
            "required": required.strip().lower() in ("1", "true", "yes", "y"),
            "note": note.strip(),
            "command": command.strip(),
        })
    if not entries:
        raise ValueError("清单没有任何检查项")
    return entries


def _read_log(entry):
    path = entry.get("log") or ""
    if not path or not os.path.isfile(path):
        return None, None
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    return text, _sha256_file(path)


def build_result(manifest_text=None, entries=None, baseline=None, baseline_path=None,
                 suite="generic", generated_at=None):
    """核心构建函数。baseline 为已加载的基线 JSON dict（或 None）。"""
    if entries is None:
        entries = read_manifest(manifest_text)
    checks = []
    all_issues = []
    for entry in entries:
        text, log_sha = _read_log(entry)
        errors = warnings = expected = 0
        notes = [entry["note"]] if entry.get("note") else []
        issues = []
        status = "passed"
        log_missing = text is None
        if entry["exit_code"] is None:
            status = "skipped"
            if not notes:
                notes.append("未运行（清单未提供退出码）")
        elif log_missing:
            status = "failed"
            notes.append("日志缺失或不可读，无法核验输出")
        else:
            issues, expected = parse_log(entry["name"], entry["category"], text, entry["log"])
            errors = sum(1 for i in issues if i["severity"] == "error")
            warnings = sum(1 for i in issues if i["severity"] == "warning")
            if entry["exit_code"] != 0:
                status = "failed"
                notes.append(f"退出码={entry['exit_code']}（即使没有 error/warning 文本也判失败）")
            elif errors:
                status = "failed"
            elif warnings:
                status = "warning"
            elif "checkpatch" in entry["name"].lower() and not text.strip():
                status = "failed"
                notes.append("checkpatch 无输出，无法确认实际执行")
        for issue in issues:
            issue = dict(issue)
            issue["tool"] = entry["name"]
            all_issues.append(issue)
        checks.append({
            "name": entry["name"],
            "category": entry["category"],
            "required": bool(entry["required"]),
            "command": entry["command"],
            "log": os.path.abspath(entry["log"]) if entry.get("log") else None,
            "log_sha256": log_sha,
            "exit_code": entry["exit_code"],
            "status": status,
            "errors": errors,
            "warnings": warnings,
            "expected_excluded": expected,
            "issues": [
                {"fingerprint": i["fingerprint"], "severity": i["severity"],
                 "file": i["file"], "line": i["line"], "message": i["message"]}
                for i in issues
            ],
            "note": "；".join(notes),
        })

    # 跨工具去重：同一指纹取各检查计数的最大值（避免 W=1 与 sparse/smatch 的编译输出重复计数）
    per_fp = {}
    fp_order = []
    for issue in all_issues:
        fp = issue["fingerprint"]
        if fp not in per_fp:
            per_fp[fp] = {"issue": issue, "counts": {}}
            fp_order.append(fp)
        tool = issue["tool"]
        per_fp[fp]["counts"][tool] = per_fp[fp]["counts"].get(tool, 0) + 1
    current_issues = []
    for fp in fp_order:
        item = per_fp[fp]
        current_issues.append({
            "fingerprint": fp,
            "category": item["issue"]["category"],
            "severity": item["issue"]["severity"],
            "file": item["issue"]["file"],
            "message": item["issue"]["message"],
            "count": max(item["counts"].values()),
        })

    baseline_counts = {}
    baseline_meta = None
    if baseline is not None:
        if not isinstance(baseline, dict) or baseline.get("schema") != SCHEMA:
            raise ValueError("baseline 不是受支持的 check-result（schema 不匹配）")
        raw_issues = baseline.get("issues")
        if not isinstance(raw_issues, list):
            raise ValueError("baseline 缺少 issues 列表，无法比较")
        for item in raw_issues:
            if not isinstance(item, dict) or not isinstance(item.get("fingerprint"), str):
                raise ValueError("baseline issues 条目格式错误")
            count = item.get("count", 1)
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise ValueError("baseline issues.count 必须是非负整数")
            baseline_counts[item["fingerprint"]] = baseline_counts.get(item["fingerprint"], 0) + count
        baseline_meta = {
            "schema": baseline.get("schema"),
            "generated_at": baseline.get("generated_at"),
            "suite": baseline.get("suite"),
            "path": os.path.abspath(baseline_path) if baseline_path else None,
            "sha256": _sha256_file(baseline_path) if baseline_path and os.path.isfile(baseline_path) else None,
        }

    current_counts = empty_counts()
    new_counts = empty_counts()
    existing_counts = empty_counts()
    for issue in current_issues:
        count = issue["count"]
        _add_count(current_counts, issue["category"], issue["severity"], count)
        old = min(count, baseline_counts.get(issue["fingerprint"], 0)) if baseline is not None else 0
        new = count - old if baseline is not None else count
        issue["existing_count"] = old
        issue["new_count"] = new
        _add_count(existing_counts, issue["category"], issue["severity"], old)
        _add_count(new_counts, issue["category"], issue["severity"], new)

    required_checks = [c for c in checks if c["required"]]
    complete = bool(required_checks) and all(
        c["exit_code"] is not None and c["status"] != "skipped" for c in required_checks)
    coverage = {
        "compile": any(c["required"] and c["category"] == "compile" and c["status"] != "skipped"
                       for c in checks),
        "static": any(c["required"] and c["category"] == "static" and c["status"] != "skipped"
                      for c in checks),
    }
    failed_required = [c["name"] for c in required_checks if c["status"] == "failed"]
    incomplete = [c["name"] for c in required_checks if c["status"] == "skipped"]
    new_total = new_counts["total"]["errors"] + new_counts["total"]["warnings"]
    ok = (complete and coverage["compile"] and coverage["static"]
          and not failed_required and new_total == 0)
    notes = []
    if incomplete:
        notes.append("必需检查未运行: " + ", ".join(incomplete))
    if failed_required:
        notes.append("检查失败: " + ", ".join(failed_required))
    if not coverage["compile"]:
        notes.append("缺少 W=1 编译证据（check-result.coverage.compile=false）")
    if not coverage["static"]:
        notes.append("缺少静态检查证据（check-result.coverage.static=false）")
    if new_total:
        notes.append(f"新增 error/warning 共 {new_total} 条，命中红线")
    if baseline is None:
        notes.append("未提供 baseline：全部当前问题按 new 计（保守）")
    else:
        notes.append("已与 baseline 比较；已有存量问题计入 existing，不计入门禁红线")

    result = {
        "schema": SCHEMA,
        "generator": GENERATOR,
        "generator_version": GENERATOR_VERSION,
        "suite": suite,
        "generated_at": generated_at or _now(),
        "complete": complete,
        "coverage": coverage,
        "ok": ok,
        "redline_hit": not ok,
        "counts": current_counts,
        "new": new_counts,
        "existing": existing_counts,
        "expected_excluded": sum(c["expected_excluded"] for c in checks),
        "checks": checks,
        "issues": current_issues,
        "new_issues": [i for i in current_issues if i["new_count"] > 0],
        "existing_issues": [i for i in current_issues if i["existing_count"] > 0],
        "baseline": baseline_meta,
        "notes": notes,
    }
    return result


def load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def write_result(result, out):
    directory = os.path.dirname(os.path.abspath(out))
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp = out + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, out)


def render_summary(result, out=None):
    new = result["new"]
    lines = [
        "[check-result] 机器可读门禁证据"
        + (f": {out}" if out else ""),
        f"  complete={result['complete']} ok={result['ok']} "
        f"coverage.compile={result['coverage']['compile']} coverage.static={result['coverage']['static']}",
        f"  新增 compile errors={new['compile']['errors']} warnings={new['compile']['warnings']}；"
        f"static errors={new['static']['errors']} warnings={new['static']['warnings']}；"
        f"existing total={result['existing']['total']['errors']} errors/"
        f"{result['existing']['total']['warnings']} warnings",
    ]
    for note in result["notes"]:
        lines.append(f"  - {note}")
    return "\n".join(lines)


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="把检查日志整理成 quality_gate.py 的 check-result 证据 JSON")
    sub = ap.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="解析清单并生成 check-result.json")
    build.add_argument("--manifest", required=True, help="检查脚本写出的 TSV 清单")
    build.add_argument("--out", required=True, help="输出的 check-result.json")
    build.add_argument("--baseline", default=None, help="上一次 check-result.json，用于标记 new/existing")
    build.add_argument("--suite", default="generic", help="driver / review / commit / generic")
    args = ap.parse_args(argv)

    if args.command == "build":
        try:
            with open(args.manifest, "r", encoding="utf-8", errors="replace") as fh:
                manifest_text = fh.read()
            baseline = load_json(args.baseline) if args.baseline else None
            result = build_result(manifest_text=manifest_text, baseline=baseline,
                                  baseline_path=args.baseline, suite=args.suite)
            write_result(result, args.out)
        except (OSError, ValueError) as exc:
            print(f"[check-result] 错误: {exc}", file=sys.stderr)
            return 2
        print(render_summary(result, args.out))
        return 0 if result["ok"] else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
