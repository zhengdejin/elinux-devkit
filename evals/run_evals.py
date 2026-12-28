#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
r"""run_evals.py —— 套件回归检查与评测用例评分

用法:
    python evals/run_evals.py                     # 全套件结构回归
    python evals/run_evals.py --skill <name>      # 只检查指定技能
    python evals/run_evals.py --list-cases        # 列出评测用例
    python evals/run_evals.py --gen-prompts DIR   # 生成用例的执行提示词（交给 agent 跑）
    python evals/run_evals.py --score CASE_DIR OUTPUT_FILE [--workdir DIR] [--json]
                                                   # 对 agent 输出及落盘产物按 expected.json 断言评分

结构回归检查项:
    1. 无 0 字节文件
    2. 每个 SKILL.md 有合法 frontmatter（name + description）
    3. Markdown 中引用的套件内文件路径均存在（覆盖 references/scripts/templates/shared/evals/agents，含 .mjs）
       （内核自带工具 checkpatch.pl/decode_stacktrace.sh/bootgraph.pl/checkstack.pl/get_maintainer.pl
        属外部依赖，不在检查范围）
    4. .sh 脚本通过 bash -n；.py 脚本通过 built-in compile（不写 __pycache__）

评测用例格式见 evals/README.md。
退出码: 0 全部通过；1 存在失败；2 参数/环境错误
"""

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys

KIT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 内核自带工具（外部依赖，非套件文件）
KERNEL_TOOLS = {"checkpatch.pl", "decode_stacktrace.sh", "bootgraph.pl",
                "checkstack.pl", "get_maintainer.pl"}

REF_RE = re.compile(
    r"(?:references|scripts|templates|shared|evals|agents)/[A-Za-z0-9_./-]+\.(?:md|py|sh|mjs|c|json|yaml|yml|tmpl|pl)"
)
FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.S)


def iter_files(root):
    for dirpath, dirnames, filenames in os.walk(root):
        # external/ 是第三方技能（archify），整目录来源，不做套件结构检查
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__", "external")]
        for fn in sorted(filenames):
            yield os.path.join(dirpath, fn)


def skill_dirs():
    sroot = os.path.join(KIT_ROOT, "skills")
    if not os.path.isdir(sroot):
        return []
    return [os.path.join(sroot, d) for d in sorted(os.listdir(sroot))
            if os.path.isdir(os.path.join(sroot, d))]


def in_scope(path, skill):
    if skill is None:
        return True
    sdir = os.path.join(KIT_ROOT, "skills", skill)
    return path.startswith(sdir + os.sep) or path == sdir


def check_empty_files(skill):
    fails = []
    for p in iter_files(KIT_ROOT):
        if in_scope(p, skill) and os.path.getsize(p) == 0:
            fails.append(f"0 字节文件: {os.path.relpath(p, KIT_ROOT)}")
    return fails


def check_frontmatter(skill):
    fails = []
    for p in iter_files(KIT_ROOT):
        if os.path.basename(p) != "SKILL.md" or not in_scope(p, skill):
            continue
        with open(p, encoding="utf-8") as f:
            text = f.read()
        m = FRONTMATTER_RE.match(text)
        rel = os.path.relpath(p, KIT_ROOT)
        if not m:
            fails.append(f"缺少 frontmatter: {rel}")
            continue
        fm = m.group(1)
        if not re.search(r"^name:\s*\S", fm, re.M):
            fails.append(f"frontmatter 缺 name: {rel}")
        if not re.search(r"^description:\s*\S", fm, re.M):
            fails.append(f"frontmatter 缺 description: {rel}")
    return fails


def resolve_ref(ref, src_file):
    """ref 相对引用文件目录、各技能根目录、套件根目录解析；
    el-archify 以 $ARCHIFY/references/... 引用的 archify 文件按 external/archify/ 解析。"""
    candidates = [os.path.join(os.path.dirname(src_file), ref)]
    for sdir in skill_dirs():
        candidates.append(os.path.join(sdir, ref))
    candidates.append(os.path.join(KIT_ROOT, ref))
    candidates.append(os.path.join(KIT_ROOT, "external", "archify", ref))
    return any(os.path.isfile(c) for c in candidates)


def check_references(skill):
    fails = []
    for p in iter_files(KIT_ROOT):
        if not p.endswith((".md", ".tmpl")) or not in_scope(p, skill):
            continue
        rel = os.path.relpath(p, KIT_ROOT)
        # 设计/计划/ledger 文档描述未来状态，其中的路径引用不做存在性检查
        if rel.startswith("docs" + os.sep) or rel.startswith(".superpowers" + os.sep):
            continue
        with open(p, encoding="utf-8") as f:
            text = f.read()
        for ref in sorted(set(REF_RE.findall(text))):
            if os.path.basename(ref) in KERNEL_TOOLS:
                continue
            if not resolve_ref(ref, p):
                fails.append(f"引用不存在: {os.path.relpath(p, KIT_ROOT)} -> {ref}")
    return fails


def check_scripts(skill):
    fails, skipped = [], []
    bash = shutil.which("bash")
    for p in iter_files(KIT_ROOT):
        if not in_scope(p, skill):
            continue
        rel = os.path.relpath(p, KIT_ROOT)
        if p.endswith(".sh"):
            if not bash:
                skipped.append(f"{rel}（无 bash）")
                continue
            r = subprocess.run([bash, "-n", p], capture_output=True, text=True)
            if r.returncode != 0:
                fails.append(f"bash 语法错误: {rel}: {r.stderr.strip()[:200]}")
        elif p.endswith(".py"):
            try:
                # built-in compile 不写 __pycache__；只读安装也可做语法回归
                with open(p, "r", encoding="utf-8") as fh:
                    compile(fh.read(), p, "exec")
            except (SyntaxError, ValueError, UnicodeError) as e:
                fails.append(f"Python 语法错误: {rel}: {str(e)[:200]}")
    return fails, skipped


def find_cases():
    cases = []
    evals_dir = os.path.join(KIT_ROOT, "evals")
    for dirpath, _, filenames in os.walk(evals_dir):
        if "expected.json" in filenames and "input.md" in filenames:
            cases.append(dirpath)
    return sorted(cases)


def load_case(case_dir):
    with open(os.path.join(case_dir, "expected.json"), encoding="utf-8") as f:
        expected = json.load(f)
    with open(os.path.join(case_dir, "input.md"), encoding="utf-8") as f:
        inp = f.read()
    return expected, inp


def cmd_list_cases():
    cases = find_cases()
    if not cases:
        print("无用例。格式见 evals/README.md")
        return 0
    for c in cases:
        expected, _ = load_case(c)
        print(f"{os.path.relpath(c, KIT_ROOT)}  [{expected.get('skill', '?')}] "
              f"{expected.get('description', '')}")
    return 0


def cmd_gen_prompts(outdir):
    os.makedirs(outdir, exist_ok=True)
    cases = find_cases()
    if not cases:
        print("无用例", file=sys.stderr)
        return 1
    for c in cases:
        expected, inp = load_case(c)
        skill = expected.get("skill", "")
        sdir = os.path.join(KIT_ROOT, "skills", skill)
        name = f"{skill}__{os.path.basename(c)}.md"
        prompt = (
            f"读取并遵循技能 {sdir}/SKILL.md（按需读取其 references/ 与套件 shared/ 模板），"
            f"然后处理下面的用户请求。只输出最终交付物。\n\n---\n\n{inp}"
        )
        with open(os.path.join(outdir, name), "w", encoding="utf-8") as f:
            f.write(prompt)
        print(f"生成: {os.path.join(outdir, name)}")
    print(f"\n把每个提示词交给 agent 执行，输出存为文件后用 --score 评分。共 {len(cases)} 个。")
    return 0


def _match_workdir_files(workdir, pattern):
    full_pat = os.path.join(workdir, pattern)
    return sorted(p for p in glob.glob(full_pat, recursive=True) if os.path.isfile(p))


def _safe_relpath(path, start):
    try:
        return os.path.relpath(path, start)
    except ValueError:
        return os.path.abspath(path)


def score_case(case_dir, output_file, workdir="."):
    expected, _ = load_case(case_dir)
    with open(output_file, encoding="utf-8") as f:
        output = f.read()

    assertions = expected.get("assertions", {})
    results = []

    min_chars = assertions.get("min_output_chars")
    if min_chars is not None:
        ok = len(output.strip()) >= int(min_chars)
        results.append({"type": "min_output_chars", "target": int(min_chars),
                        "ok": ok, "actual": len(output.strip())})

    for pat in assertions.get("must_contain", []):
        ok = re.search(pat, output) is not None
        results.append({"type": "must_contain", "target": pat, "ok": ok})

    for pat in assertions.get("must_not_contain", []):
        ok = re.search(pat, output) is None
        results.append({"type": "must_not_contain", "target": pat, "ok": ok})

    for sec in assertions.get("sections", []):
        # sections 允许多个候选标题（正则 alternation），不是字面量标题
        ok = re.search(r"^#{1,6}.*(?:" + sec + r")", output, re.M) is not None
        results.append({"type": "section", "target": sec, "ok": ok})

    for pat in assertions.get("files_exist", []):
        matches = [m for m in _match_workdir_files(workdir, pat) if os.path.getsize(m) > 0]
        ok = len(matches) > 0
        results.append({"type": "files_exist", "target": pat, "ok": ok, "matches": len(matches)})

    for pat in assertions.get("files_not_exist", []):
        matches = _match_workdir_files(workdir, pat)
        ok = len(matches) == 0
        results.append({"type": "files_not_exist", "target": pat, "ok": ok, "matches": len(matches)})

    for chk in assertions.get("file_checks", []):
        pat = chk["pattern"]
        cmd_tpl = chk["cmd"]
        exp_exit = chk.get("expect_exit", 0)
        matches = _match_workdir_files(workdir, pat)
        if not matches:
            results.append({"type": "file_check", "target": f"{pat} -> {cmd_tpl}", "ok": False, "detail": "未匹配到文件"})
            continue
        all_ok = True
        detail = ""
        argv_tpl = chk.get("cmd")
        if not isinstance(argv_tpl, list) or not argv_tpl or not all(isinstance(x, str) for x in argv_tpl):
            results.append({"type": "file_check", "target": pat, "ok": False,
                            "detail": "cmd 必须是 argv 字符串数组，禁止 shell 字符串"})
            continue
        for mf in matches:
            argv = [arg.replace("{file}", mf).replace("{kit}", KIT_ROOT).replace("{python}", sys.executable)
                    for arg in argv_tpl]
            r = subprocess.run(argv, shell=False, cwd=workdir, capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            if r.returncode != exp_exit:
                all_ok = False
                detail = f"{os.path.basename(mf)} exit={r.returncode} (期望 {exp_exit}): {(r.stderr or '')[:200]}"
                break
        results.append({"type": "file_check", "target": f"{pat} -> {cmd_tpl}", "ok": all_ok, "detail": detail})

    for chk in assertions.get("commands", []):
        cmd_tpl = chk["cmd"]
        exp_exit = chk.get("expect_exit", 0)
        if not isinstance(cmd_tpl, list) or not cmd_tpl or not all(isinstance(x, str) for x in cmd_tpl):
            results.append({"type": "command", "target": str(cmd_tpl), "ok": False,
                            "detail": "cmd 必须是 argv 字符串数组，禁止 shell 字符串"})
            continue
        argv = [arg.replace("{kit}", KIT_ROOT).replace("{output}", os.path.abspath(output_file))
                .replace("{python}", sys.executable) for arg in cmd_tpl]
        r = subprocess.run(argv, shell=False, cwd=workdir, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        ok = (r.returncode == exp_exit)
        results.append({"type": "command", "target": " ".join(argv_tpl), "ok": ok,
                        "detail": f"exit={r.returncode}"})

    total = len(results)
    passed = sum(1 for r in results if r["ok"])
    return {
        "case": _safe_relpath(case_dir, KIT_ROOT),
        "skill": expected.get("skill", "?"),
        # 空断言集必须 fail-closed，不能 0/0 被当作通过
        "ok": total > 0 and passed == total,
        "passed": passed,
        "total": total,
        "results": results,
    }


def cmd_score(case_dir, output_file, workdir=".", as_json=False):
    try:
        report = score_case(case_dir, output_file, workdir=workdir)
    except (OSError, json.JSONDecodeError, KeyError) as e:
        print(f"错误: {e}", file=sys.stderr)
        return 2

    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for r in report["results"]:
            extra = f" ({r['detail']})" if r.get("detail") else ""
            print(f"[{'PASS' if r['ok'] else 'FAIL'}] {r['type']}: {r['target']}{extra}")
        print(f"\n{report['passed']}/{report['total']} 断言通过")
    return 0 if report["ok"] else 1


def cmd_structural(skill):
    if skill and not os.path.isdir(os.path.join(KIT_ROOT, "skills", skill)):
        print(f"技能不存在: {skill}", file=sys.stderr)
        return 2
    all_fails = []
    checks = [
        ("空文件", lambda: check_empty_files(skill)),
        ("frontmatter", lambda: check_frontmatter(skill)),
        ("文件引用", lambda: check_references(skill)),
    ]
    for name, fn in checks:
        fails = fn()
        all_fails += fails
        print(f"[{'FAIL' if fails else 'PASS'}] {name}: {len(fails)} 个问题")
        for x in fails:
            print(f"    - {x}")
    fails, skipped = check_scripts(skill)
    all_fails += fails
    print(f"[{'FAIL' if fails else 'PASS'}] 脚本语法: {len(fails)} 个问题"
          + (f"（跳过: {', '.join(skipped)}）" if skipped else ""))
    for x in fails:
        print(f"    - {x}")

    scope = f"技能 {skill}" if skill else "全套件"
    print(f"\n==== {scope}结构回归: {'失败 ' + str(len(all_fails)) + ' 项' if all_fails else '通过'} ====")
    print("提示: 行为回归用 --gen-prompts + --score（见 evals/README.md）。")
    return 1 if all_fails else 0


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="套件回归检查与评测评分")
    ap.add_argument("--skill", help="只检查指定技能")
    ap.add_argument("--list-cases", action="store_true")
    ap.add_argument("--gen-prompts", metavar="DIR")
    ap.add_argument("--score", nargs=2, metavar=("CASE_DIR", "OUTPUT_FILE"))
    ap.add_argument("--workdir", default=".", help="--score 时用于 files_exist/file_checks 的工作目录")
    ap.add_argument("--json", action="store_true", help="--score 时以 JSON 格式输出")
    args = ap.parse_args()

    if args.list_cases:
        return cmd_list_cases()
    if args.gen_prompts:
        return cmd_gen_prompts(args.gen_prompts)
    if args.score:
        return cmd_score(args.score[0], args.score[1], workdir=args.workdir, as_json=args.json)
    return cmd_structural(args.skill)


if __name__ == "__main__":
    sys.exit(main())
