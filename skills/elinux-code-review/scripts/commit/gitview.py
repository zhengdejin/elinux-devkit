"""基于目标提交快照的只读 git 视图（各脚本共用），与工作区和当前 HEAD 无关。"""
import os
import re
import subprocess
import sys

STD_DIFF = ["--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/"]
HUNK_NEW = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def git(*args, ok=(0,)):
    r = subprocess.run(["git", "-c", "core.quotepath=off", *args], capture_output=True)
    if r.returncode not in ok:
        sys.exit(f"ERROR: git {' '.join(args[:2])}: "
                 f"{r.stderr.decode('utf-8', 'replace').strip()}")
    return r.stdout.decode("utf-8", "replace")


def repo_root():
    r = subprocess.run(["git", "-c", "core.quotepath=off", "rev-parse", "--show-toplevel"],
                       capture_output=True)
    if r.returncode:
        sys.exit("ERROR: 当前目录不是 git 仓库")
    root = r.stdout.decode("utf-8", "replace").strip()
    os.chdir(root)
    return root


class Snapshot:
    def __init__(self, rev="HEAD"):
        self.root = repo_root()
        c = git("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}", ok=(0, 1)).strip()
        if not c:
            sys.exit(f"ERROR: 无法解析为提交: {rev}（可能拼写错误、短 ID 有歧义，或浅克隆中不存在该提交）")
        self.commit = c
        self.short = git("rev-parse", "--short", c).strip()
        self.parents = git("rev-list", "--parents", "-n", "1", c).split()[1:]
        self.is_merge = len(self.parents) > 1
        self.base = (self.parents[0] if self.parents
                     else git("hash-object", "-t", "tree", "/dev/null").strip())
        self._tracked, self._cache, self._ranges = None, {}, None

    def changed(self, flt=None):
        args = ["diff", "--name-only", "-z", "--no-renames"]
        if flt:
            args.append(f"--diff-filter={flt}")
        return [f for f in git(*args, self.base, self.commit).split("\0") if f]

    def tracked(self):
        if self._tracked is None:
            out = git("ls-tree", "-r", "-z", "--name-only", "--full-tree", self.commit)
            self._tracked = [f for f in out.split("\0") if f]
        return self._tracked

    def exists(self, path):
        return subprocess.run(["git", "cat-file", "-e", f"{self.commit}:{path}"],
                              capture_output=True).returncode == 0

    def read(self, path):
        if path not in self._cache:
            r = subprocess.run(["git", "cat-file", "-p", f"{self.commit}:{path}"],
                               capture_output=True)
            self._cache[path] = r.stdout.decode("utf-8", "ignore") if r.returncode == 0 else ""
        return self._cache[path]

    def grep(self, *args, paths=()):
        out = git("grep", *args, self.commit, "--", *paths, ok=(0, 1))
        p = self.commit + ":"
        return [l[len(p):] if l.startswith(p) else l for l in out.splitlines()]

    def diff(self, *args, paths=()):
        return git("diff", *STD_DIFF, *args, self.base, self.commit, "--", *paths)

    def new_ranges(self):
        """目标提交中被本次修改的行区间 {path: [(start, end)]}，用于过滤 diff 中已可见的引用点。"""
        if self._ranges is None:
            rs, cur = {}, None
            for line in self.diff("-U0", "--no-renames").splitlines():
                if line.startswith("+++ "):
                    cur = None if line == "+++ /dev/null" else line[6:]
                elif cur and (m := HUNK_NEW.match(line)):
                    s, n = int(m.group(1)), int(m.group(2) or 1)
                    rs.setdefault(cur, []).append((s, s + max(n, 1) - 1))
            self._ranges = rs
        return self._ranges

    def in_diff(self, path, line):
        return any(s <= line <= e for s, e in self.new_ranges().get(path, ()))
