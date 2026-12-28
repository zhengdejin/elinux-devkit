"""Yocto 一层关联分析（基于目标提交快照）。只输出文件清单，不输出文件内容。

输出格式: '<relation>: <path> <path> ...'，每种关系一行；外部引用汇总为一行 '#' 提示。
"""
import posixpath
import re
from pathlib import PurePosixPath as P

MAX_REVERSE = 10
RECIPE_EXT = (".bb", ".bbappend", ".inc")
META_EXT = RECIPE_EXT + (".bbclass", ".conf")
META_GLOBS = ["*.bb", "*.bbappend", "*.inc", "*.conf", "*.bbclass"]
RE_REQ = re.compile(r"^\s*(?:require|include|include_all)\s+(\S+)", re.M)
RE_INH = re.compile(r"^\s*(?:inherit|inherit_defer)\s+(.+)$", re.M)
RE_FILE = re.compile(r"file://([^\s;\"'\\]+)")


def _stem(p):
    return P(p).name.rsplit(".", 1)[0]


def _pn_pv(path):
    name = P(path).name
    for ext in RECIPE_EXT:
        if name.endswith(ext):
            name = name[: -len(ext)]
            break
    pn, _, pv = name.partition("_")
    return pn, pv


def _expand(s, pn, pv):
    s = (s.replace("${PN}", pn).replace("${BPN}", pn)
          .replace("${BP}", f"{pn}-{pv}").replace("${PV}", pv))
    return None if "${" in s else s


def _append_matches(app, bb):
    return bb.startswith(app.split("%", 1)[0]) if "%" in app else app == bb


def analyze(snap):
    changed, deleted = snap.changed("d"), snap.changed("D")
    tracked = snap.tracked()
    tset = set(tracked)
    roots = sorted({str(P(f).parent.parent) for f in tracked
                    if f == "conf/layer.conf" or f.endswith("/conf/layer.conf")},
                   key=len, reverse=True)
    recipes = [f for f in tracked if f.endswith(RECIPE_EXT)]
    groups, seen = {}, set(changed) | set(deleted)
    ext_inh, ext_req, notes = set(), set(), []

    def emit(rel, path):
        path = posixpath.normpath(path)
        if path in tset and path not in seen:
            seen.add(path)
            groups.setdefault(rel, []).append(path)

    def read(path):
        return re.sub(r"\\\n", " ", snap.read(path))  # 合并续行

    def layer_of(path):
        for lr in roots:
            if lr == "." or path.startswith(lr + "/"):
                return lr
        return None

    def reverse(word, regex, skip):
        return [f for f in snap.grep("-l", "-w", "-F", word, paths=META_GLOBS)
                if f not in skip and regex.search(read(f))]

    def emit_reverse(rel, word, regex):
        hits = reverse(word, regex, seen)
        for h in hits[:MAX_REVERSE]:
            emit(rel, h)
        if len(hits) > MAX_REVERSE:
            notes.append(f"# {word}: {len(hits)} reverse refs, listed {MAX_REVERSE}")

    def owner_recipes(path):
        """找出通过 SRC_URI 引用某个非元数据文件（如补丁）的配方。"""
        parts = P(path).parts
        for i in range(len(parts) - 2, 0, -1):
            rdir, tail = str(P(*parts[:i])), parts[i + 1:]
            recs = [f for f in recipes if str(P(f).parent) == rdir]
            if not recs:
                continue
            tails = {"/".join(tail[:k]) for k in range(1, len(tail) + 1)}
            return [r for r in recs if any(f"file://{t}" in read(r) for t in tails)]
        return []

    for f in changed:
        lr = layer_of(f)
        if lr is not None:
            emit("layer-conf", posixpath.join(lr, "conf/layer.conf"))
        if not f.endswith(META_EXT):
            for r in owner_recipes(f):
                emit("used-by-recipe", r)
            continue

        text, (pn, pv) = read(f), _pn_pv(f)
        for inc in RE_REQ.findall(text):
            inc2 = _expand(inc, pn, pv)
            if not inc2:
                notes.append(f"# {f}: unresolved require {inc}")
                continue
            cands = [posixpath.join(posixpath.dirname(f), inc2)] + [posixpath.join(lr, inc2) for lr in roots]
            hit = next((c for c in cands if posixpath.normpath(c) in tset), None)
            if hit:
                emit("require", hit)
            else:
                ext_req.add(inc2)
        for line in RE_INH.findall(text):
            for cls in line.split("#")[0].split():
                if "${" in cls:
                    continue
                hit = next((c for lr in roots
                            for d in ("classes", "classes-recipe", "classes-global")
                            for c in [posixpath.normpath(posixpath.join(lr, d, cls + ".bbclass"))]
                            if c in tset), None)
                if hit:
                    emit("inherit", hit)
                else:
                    ext_inh.add(cls)
        if f.endswith(RECIPE_EXT):
            d = posixpath.dirname(f)
            prefix = f"{d}/" if d else ""
            for raw in sorted(set(RE_FILE.findall(text))):
                name = _expand(raw, pn, pv)
                if not name:
                    notes.append(f"# {f}: unresolved file://{raw}")
                    continue
                name = name.rstrip("/")
                hits = [t for t in tracked if t.startswith(prefix)
                        and ((tail := t[len(prefix):].partition("/")[2]) == name
                             or tail.startswith(name + "/"))]
                if not hits:
                    notes.append(f"# {f}: file://{name} not found")
                for h in hits[:MAX_REVERSE]:
                    emit("src-uri", h)

        if f.endswith(".bb"):
            for a in tracked:
                if a.endswith(".bbappend") and _append_matches(_stem(a), _stem(f)):
                    emit("bbappend", a)
        elif f.endswith(".bbappend"):
            bases = [b for b in tracked if b.endswith(".bb") and _append_matches(_stem(f), _stem(b))]
            for b in bases:
                emit("base-recipe", b)
            if not bases:
                notes.append(f"# {f}: base recipe not in this repo")
        elif f.endswith(".inc"):
            b = P(f).name
            emit_reverse("required-by", b, re.compile(
                rf"^\s*(?:require|include)\s+\S*{re.escape(b)}\s*$", re.M))
        elif f.endswith(".bbclass"):
            c = _stem(f)
            emit_reverse("inherited-by", c, re.compile(
                rf"^\s*inherit(?:_defer)?\s+.*\b{re.escape(c)}\b", re.M))

    # 已删除的文件（含重命名的旧路径）：检查是否仍被引用，变更文件也要检查
    dangling = []
    for f in deleted:
        if f.endswith(".inc"):
            b = P(f).name
            dangling += reverse(b, re.compile(
                rf"^\s*(?:require|include)\s+\S*{re.escape(b)}\s*$", re.M), set(deleted))
        elif f.endswith(".bbclass"):
            c = _stem(f)
            dangling += reverse(c, re.compile(
                rf"^\s*inherit(?:_defer)?\s+.*\b{re.escape(c)}\b", re.M), set(deleted))
        elif not f.endswith(META_EXT):
            dangling += owner_recipes(f)

    out = []
    if dangling:
        out.append("dangling: " + " ".join(dict.fromkeys(dangling)))
    out += [f"{rel}: {' '.join(ps)}" for rel, ps in groups.items()]
    if ext_inh:
        out.append("# external inherit (not read): " + " ".join(sorted(ext_inh)))
    if ext_req:
        out.append("# external require (not read): " + " ".join(sorted(ext_req)))
    return out + notes
