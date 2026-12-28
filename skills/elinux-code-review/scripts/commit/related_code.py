"""代码仓库一层关联分析（作为 codegraph / kernel-analyze 的降级方案或补充）。

省 token 的做法:
  - 不输出 changed 列表（diff 中已有）
  - 只 grep 被删除或签名改变的符号；新增符号的使用点通常就在 diff 中
  - static 符号只在定义它的文件中查找
  - 过滤掉位于 diff 修改区间内的引用点，并直接附带该行内容（截断到 100 字符）
"""
import posixpath
import re
from pathlib import PurePosixPath as P

MAX_SYMBOLS, MAX_REFS_PER_SYMBOL, MAX_REFS = 20, 8, 60
C_EXT = {".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".S"}
CODE_EXT = C_EXT | {".py", ".go", ".rs", ".java", ".js", ".ts", ".sh"}
KEYWORDS = {"if", "for", "while", "switch", "return", "sizeof", "else", "case", "do",
            "defined", "def", "func", "fn", "class", "static", "inline", "const",
            "void", "int", "char", "struct"}
INC = re.compile(r'^\s*#\s*include\s+"([^"]+)"', re.M)
HUNK = re.compile(r"^@@ [^@]* @@ ?(.*)$")
CALL = re.compile(r"\b([A-Za-z_]\w*)\s*\(")
DEF_RES = [
    re.compile(r"^[+-]\s*(?:async\s+)?def\s+([A-Za-z_]\w*)"),                 # Python
    re.compile(r"^[+-]\s*class\s+([A-Za-z_]\w*)"),                            # Python/Java/TS
    re.compile(r"^[+-]\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)"),            # Go
    re.compile(r"^[+-]\s*(?:pub(?:\([^)]*\))?\s+)?fn\s+([A-Za-z_]\w*)"),      # Rust
    re.compile(r"^[+-]\s*#\s*define\s+([A-Za-z_]\w*)"),                       # C 宏
    re.compile(r"^[+-]\s*(?:typedef\s+)?(?:struct|enum|union)\s+([A-Za-z_]\w*)\s*\{"),
    re.compile(r"^[+-](?![\s#/{}*])[\w\s\*,]*?\b([A-Za-z_]\w*)\s*\([^;]*$"),  # 顶格的 C 函数定义
]


def analyze(snap):
    out = []
    changed = snap.changed()
    deleted = set(snap.changed("D"))
    code = [f for f in changed if P(f).suffix in CODE_EXT]
    if not code:
        return out
    tracked = set(snap.tracked())
    code_set = set(code)

    # 1) 头文件、配对文件、构建引用（只列文件名，按需查看）
    inc, pair, build = [], [], []
    for f in code:
        p = P(f)
        if f in deleted or p.suffix not in C_EXT:
            continue
        for i in INC.findall(snap.read(f)):
            c = posixpath.normpath(posixpath.join(str(p.parent), i))
            if c in tracked and c not in code_set and c not in inc:
                inc.append(c)
        for ext in (".h", ".c", ".cc", ".cpp"):
            pr = str(p.with_suffix(ext))
            if pr != f and pr in tracked and pr not in code_set and pr not in pair:
                pair.append(pr)
        if p.suffix in (".c", ".S", ".cc", ".cpp"):
            for mk in ("Makefile", "Kbuild"):
                mkp = str(p.parent / mk)
                if mkp in tracked and mkp not in code_set:
                    build += [":".join(l.split(":", 2)[:2])
                              for l in snap.grep("-n", "-F", p.stem + ".o", paths=[mkp])]

    # 2) 提取定义的变化：minus/plus 记录每个符号的旧、新定义行
    minus, plus, statics, touched = {}, {}, {}, []
    cur = old = None
    for line in snap.diff("-U0", "--no-renames", paths=code).splitlines():
        if line.startswith("--- "):
            old = cur = None if line == "--- /dev/null" else line[6:]
            continue
        if line.startswith("+++ "):
            cur = old if line == "+++ /dev/null" else line[6:]
            continue
        m = HUNK.match(line)
        if m:
            c = CALL.search(m.group(1))
            if c and c.group(1) not in KEYWORDS and c.group(1) not in touched:
                touched.append(c.group(1))
            continue
        if line[:1] in "+-":
            for r in DEF_RES:
                m = r.match(line)
                if m:
                    s = m.group(1)
                    (minus if line[0] == "-" else plus).setdefault(s, set()).add(" ".join(line[1:].split()))
                    if re.search(r"\bstatic\b", line) and cur:
                        statics[s] = cur
                    break

    syms = []
    for s, olds in minus.items():
        if s in KEYWORDS or len(s) < 3:
            continue
        news = plus.get(s)
        if news is None:
            syms.append((s, "removed"))
        elif news != olds:
            syms.append((s, "changed"))
        # 新旧定义完全相同（只是移动位置）的不追踪；只出现在 plus 中的新符号也不追踪

    # 3) 查找 diff 之外的残留引用
    refs, total = [], 0
    for s, kind in syms[:MAX_SYMBOLS]:
        paths = [statics[s]] if s in statics else []
        hits = []
        for l in snap.grep("-n", "-w", "-I", "-F", s, paths=paths):
            parts = l.split(":", 2)
            if len(parts) < 3 or not parts[1].isdigit() or P(parts[0]).suffix not in CODE_EXT:
                continue
            if snap.in_diff(parts[0], int(parts[1])):
                continue
            hits.append(f"    {parts[0]}:{parts[1]}| {parts[2].strip()[:100]}")
        if not hits:
            continue
        take = hits[:min(MAX_REFS_PER_SYMBOL, MAX_REFS - total)]
        refs.append(f"  {s} ({kind}, {len(hits)}):")
        refs += take
        total += len(take)
        if len(hits) > len(take):
            refs.append(f"    ... +{len(hits) - len(take)} more")
        if total >= MAX_REFS:
            refs.append("  # refs budget reached")
            break

    if deleted & code_set:
        out.append("deleted: " + " ".join(sorted(deleted & code_set)))
    if inc:
        out.append("include?: " + " ".join(inc[:15]))
    if pair:
        out.append("pair?: " + " ".join(pair[:10]))
    if build:
        out.append("build: " + " ".join(build[:10]))
    if touched:
        out.append("touched: " + " ".join(touched[:15]))
    if refs:
        out.append("refs (outside diff):")
        out += refs
    if len(syms) > MAX_SYMBOLS:
        out.append(f"# {len(syms)} changed symbols, only first {MAX_SYMBOLS} checked")
    return out
