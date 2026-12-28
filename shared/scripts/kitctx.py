#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""
kitctx.py —— .embedded-kit.yaml 解析 / 上下文卡片 / 配置校验

用法:
  kitctx.py [--config FILE] card              输出一行项目上下文卡片
  kitctx.py [--config FILE] validate [--check-ssh] [--strict]
                                              按 el-project-context 第 4 节逐项校验
  kitctx.py [--config FILE] get KEY [--default V] [--json]
                                              取单个字段（点号路径，如 project.kernel.version）
  kitctx.py [--config FILE] env [--prefix P]  输出 shell 可 eval 的变量（默认前缀 KIT_）
  kitctx.py [--config FILE] json              输出完整配置 JSON
  kitctx.py [--config FILE] [--user-config FILE] user [--json]
                                              输出个人定制信息（姓名/邮箱/自定义键值）
  kitctx.py where                             输出解析到的配置文件路径

配置查找顺序（与 el-project-context SKILL.md 一致，且 --config / EL_KIT_CONFIG 优先）:
  当前目录 .embedded-kit.yaml → 逐级向上直到 git 顶层目录 → ~/.config/embedded-kit/default.yaml

个人定制配置（--user-config / EL_KIT_USER_CONFIG 优先）:
  起点目录及上级目录的 .embedded-kit.user.yaml → ~/.config/embedded-kit/user.yaml
  用于 user.name / user.email / user.todo_owner / user.todo_contact 与 custom 自定义键值，
  供作者信息与 TODO 待确认项填充；不存在时不影响其他命令。

依赖: 标准库。有 PyYAML 时用 PyYAML，否则使用内置的 YAML 子集解析器
     （覆盖 .embedded-kit.yaml 的写法：嵌套映射、列表、行内列表、引号、布尔、null、整数、注释）。
     内置解析器只接受上述子集：块标量（| / >）、锚点/别名、标签、Tab 缩进、
     多行标量、重复键等不支持的写法会抛 YamlSubsetError 并给出所在行，
     不会静默误解析；需要完整 YAML 支持时安装 PyYAML。
"""
import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys

CONFIG_NAME = ".embedded-kit.yaml"
USER_CONFIG_NAME = ".embedded-kit.user.yaml"


def eprint(*a):
    print(*a, file=sys.stderr)


# --------------------------------------------------------------------------- YAML 子集解析


class YamlSubsetError(ValueError):
    """内置 YAML 子集解析器遇到不支持或不合法的语法。"""


_KEY_RE = re.compile(r"^([A-Za-z0-9_.-]+)\s*:(?:[ \t]+|$)")
_DQ_ESCAPES = {
    "\\": "\\", '"': '"', "/": "/", "n": "\n", "t": "\t", "r": "\r",
    "0": "\0", "b": "\b", "f": "\f", "a": "\a", "v": "\v", "e": "\x1b", " ": " ",
}


def _strip_comment(s):
    """去掉注释；只有位于标量开头的引号才进入引号状态（don't 里的 ' 是普通字符）。"""
    out, quote, token_start, i = [], None, True, 0
    while i < len(s):
        c = s[i]
        if quote:
            out.append(c)
            if quote == '"' and c == "\\" and i + 1 < len(s):
                out.append(s[i + 1])
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in "\"'" and token_start:
            quote = c
            out.append(c)
        elif c == "#" and (i == 0 or s[i - 1] in " \t"):
            break
        else:
            out.append(c)
        token_start = (quote is None) and c in " \t[{,:"
        i += 1
    if quote:
        raise YamlSubsetError("未闭合的引号")
    return "".join(out).rstrip()


def _parse_quoted(s, i):
    """解析从 s[i] 开始的带引号字符串，返回 (value, next_index)。"""
    q = s[i]
    i += 1
    out = []
    while i < len(s):
        c = s[i]
        if q == "'":
            if c == "'":
                if i + 1 < len(s) and s[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                return "".join(out), i + 1
            out.append(c)
            i += 1
            continue
        if c == '"':
            return "".join(out), i + 1
        if c == "\\":
            if i + 1 >= len(s):
                raise YamlSubsetError("双引号字符串以反斜杠结尾")
            e = s[i + 1]
            if e in _DQ_ESCAPES:
                out.append(_DQ_ESCAPES[e])
                i += 2
                continue
            if e in "xuU":
                n = {"x": 2, "u": 4, "U": 8}[e]
                hexs = s[i + 2:i + 2 + n]
                if len(hexs) != n or any(h not in "0123456789abcdefABCDEF" for h in hexs):
                    raise YamlSubsetError(f"非法的 \\{e} 转义")
                out.append(chr(int(hexs, 16)))
                i += 2 + n
                continue
            raise YamlSubsetError(f"双引号字符串中不支持的转义 \\{e}")
        out.append(c)
        i += 1
    raise YamlSubsetError("未闭合的引号")


def _split_inline(s, lineno=0):
    """按顶层逗号切分 flow 集合；严格检查引号/括号是否闭合。"""
    parts, depth, quote, cur, i = [], 0, None, [], 0
    while i < len(s):
        c = s[i]
        if quote:
            cur.append(c)
            if quote == '"' and c == "\\" and i + 1 < len(s):
                cur.append(s[i + 1])
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in "\"'":
            quote = c
            cur.append(c)
        elif c in "[{":
            depth += 1
            cur.append(c)
        elif c in "]}":
            depth -= 1
            if depth < 0:
                raise YamlSubsetError(f"第 {lineno} 行: 不匹配的 {c}" if lineno else f"不匹配的 {c}")
            cur.append(c)
        elif c == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    if quote:
        raise YamlSubsetError(f"第 {lineno} 行: 未闭合的引号" if lineno else "未闭合的引号")
    if depth != 0:
        raise YamlSubsetError(f"第 {lineno} 行: 未闭合的 flow 集合" if lineno else "未闭合的 flow 集合")
    tail = "".join(cur).strip()
    if tail or parts:
        parts.append(tail)
    if parts and parts[-1] == "":
        parts.pop()  # YAML 允许 [a, b,] 这样的尾逗号
    if any(p == "" for p in parts):
        raise YamlSubsetError(f"第 {lineno} 行: flow 集合中存在空项" if lineno else "flow 集合中存在空项")
    return parts


def _find_flow_colon(s):
    depth, quote, i = 0, None, 0
    while i < len(s):
        c = s[i]
        if quote:
            if quote == '"' and c == "\\":
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif c in "[{":
            depth += 1
        elif c in "]}":
            depth -= 1
        elif c == ":" and depth == 0:
            return i
        i += 1
    return -1


def _parse_inline_value(v, lineno=0):
    """解析 flow 集合或单行标量；不支持的写法抛 YamlSubsetError。"""
    v = v.strip()
    if not v:
        return None
    prefix = f"第 {lineno} 行: " if lineno else ""
    if v[0] in "\"'":
        val, used = _parse_quoted(v, 0)
        if v[used:].strip():
            raise YamlSubsetError(prefix + "引号字符串后有多余字符")
        return val
    if v[0] == "[":
        if not v.endswith("]"):
            raise YamlSubsetError(prefix + "未闭合的流式列表")
        inner = v[1:-1].strip()
        if not inner:
            return []
        return [_parse_inline_value(p, lineno) for p in _split_inline(inner, lineno)]
    if v[0] == "{":
        if not v.endswith("}"):
            raise YamlSubsetError(prefix + "未闭合的流式映射")
        inner = v[1:-1].strip()
        if not inner:
            return {}
        out = {}
        for part in _split_inline(inner, lineno):
            ci = _find_flow_colon(part)
            if ci <= 0:
                raise YamlSubsetError(prefix + "流式映射项缺少 ':'")
            ktxt, vtxt = part[:ci].strip(), part[ci + 1:].strip()
            if ktxt[:1] in "\"'":
                key, used = _parse_quoted(ktxt, 0)
                if ktxt[used:].strip():
                    raise YamlSubsetError(prefix + "流式映射的键后有多余字符")
            else:
                key = ktxt
            if not key:
                raise YamlSubsetError(prefix + "流式映射的键为空")
            if key in out:
                raise YamlSubsetError(prefix + f"重复的键 {key!r}")
            out[key] = _parse_inline_value(vtxt, lineno) if vtxt else None
        return out
    if v[0] in "|>":
        raise YamlSubsetError(prefix + "不支持 YAML 块标量（| / >）；请改用单行字符串或安装 PyYAML")
    if v[0] in "&*!":
        raise YamlSubsetError(prefix + "不支持 YAML 锚点/别名/标签；请改用普通字符串或安装 PyYAML")
    if v == "-" or v.startswith("- ") or v.startswith("? "):
        raise YamlSubsetError(prefix + "标量位置出现列表/映射指示符，语法不受支持")
    if v[0] in "%@`":
        raise YamlSubsetError(prefix + f"YAML 保留字符 {v[0]!r} 不能作为标量开头")
    if ": " in v or v.endswith(":"):
        raise YamlSubsetError(prefix + "普通标量中不能出现 ': ' 或以 ':' 结尾（请加引号）")
    low = v.lower()
    if low in ("null", "~"):
        return None
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    if re.fullmatch(r"-?\d+\.\d+", v):
        return float(v)
    return v


def _scalar(v):
    return _parse_inline_value(v)


def parse_yaml_subset(text):
    """严格解析 .embedded-kit.yaml 用的 YAML 子集；不支持的语法直接报错。"""
    lines = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        body = raw.lstrip(" \t")
        if body.startswith("#"):
            continue
        ws = raw[: len(raw) - len(body)]
        if "\t" in ws:
            raise YamlSubsetError(f"第 {lineno} 行: 不支持用 Tab 缩进")
        try:
            content = _strip_comment(body).strip()
        except YamlSubsetError as exc:
            raise YamlSubsetError(f"第 {lineno} 行: {exc}") from None
        if not content:
            continue
        if content in ("---", "..."):
            raise YamlSubsetError(f"第 {lineno} 行: 不支持 YAML 文档标记 {content}")
        if content.startswith("%"):
            raise YamlSubsetError(f"第 {lineno} 行: 不支持 YAML 指令")
        lines.append((len(ws), content, lineno))
    idx = [0]

    def fail(msg, lineno=None):
        raise YamlSubsetError((f"第 {lineno} 行: " if lineno else "") + msg)

    def is_seq(content):
        return content == "-" or content.startswith("- ")

    def split_key(content, lineno):
        if content[:1] in "\"'":
            try:
                key, used = _parse_quoted(content, 0)
            except YamlSubsetError as exc:
                fail(str(exc), lineno)
            rest = content[used:].lstrip()
            if not rest.startswith(":"):
                fail("引号键后缺少 ':'", lineno)
            after = rest[1:]
            if after and not after[0].isspace():
                fail("':' 后需要空格或行尾", lineno)
            return key, after.strip()
        m = _KEY_RE.match(content)
        if not m:
            fail("不支持的 YAML 语法（期望 'key: value'）", lineno)
        return m.group(1), content[m.end():].strip()

    def looks_like_map_entry(s):
        if not s:
            return False
        if s[:1] in "\"'":
            try:
                _, used = _parse_quoted(s, 0)
            except YamlSubsetError:
                return False
            rest = s[used:].lstrip()
            return rest.startswith(":") and (len(rest) == 1 or rest[1].isspace())
        return bool(_KEY_RE.match(s))

    def parse_value(valtxt, indent, lineno):
        if valtxt == "":
            if idx[0] < len(lines) and lines[idx[0]][0] > indent:
                return parse_block(lines[idx[0]][0])
            return None
        val = _parse_inline_value(valtxt, lineno)
        if idx[0] < len(lines) and lines[idx[0]][0] > indent:
            fail("不支持的 YAML 多行标量或非法缩进", lines[idx[0]][2])
        return val

    def parse_map(indent):
        out = {}
        while idx[0] < len(lines):
            ind, content, lineno = lines[idx[0]]
            if ind < indent:
                break
            if ind > indent:
                fail("缩进不符合 YAML 子集（此处不应出现更深缩进）", lineno)
            if is_seq(content):
                fail("映射块内不能混入列表项", lineno)
            key, valtxt = split_key(content, lineno)
            if key in out:
                fail(f"重复的键 {key!r}", lineno)
            idx[0] += 1
            out[key] = parse_value(valtxt, indent, lineno)
        return out

    def parse_seq(indent):
        seq = []
        while idx[0] < len(lines):
            ind, content, lineno = lines[idx[0]]
            if ind < indent:
                break
            if ind > indent:
                fail("列表块内缩进不一致", lineno)
            if not is_seq(content):
                break
            rest = content[1:].strip()
            idx[0] += 1
            if not rest:
                if idx[0] < len(lines) and lines[idx[0]][0] > indent:
                    seq.append(parse_block(lines[idx[0]][0]))
                else:
                    seq.append(None)
                continue
            if rest[0] in "|>":
                fail("不支持 YAML 块标量（| / >）", lineno)
            if rest.startswith("- ") or rest == "-":
                fail("不支持嵌套的行内列表项", lineno)
            if looks_like_map_entry(rest):
                pos = content.find(rest)
                key_col = ind + pos
                try:
                    key, valtxt = split_key(rest, lineno)
                except YamlSubsetError:
                    raise
                item = {}
                item[key] = parse_value(valtxt, key_col, lineno)
                while idx[0] < len(lines):
                    ind2, content2, lineno2 = lines[idx[0]]
                    if ind2 < key_col:
                        break
                    if ind2 > key_col:
                        fail("列表项映射的缩进不一致", lineno2)
                    if is_seq(content2):
                        fail("列表项映射内不能混入列表项", lineno2)
                    key2, valtxt2 = split_key(content2, lineno2)
                    if key2 in item:
                        fail(f"重复的键 {key2!r}", lineno2)
                    idx[0] += 1
                    item[key2] = parse_value(valtxt2, key_col, lineno2)
                seq.append(item)
            else:
                val = _parse_inline_value(rest, lineno)
                if idx[0] < len(lines) and lines[idx[0]][0] > indent:
                    fail("不支持的 YAML 多行标量或非法缩进", lines[idx[0]][2])
                seq.append(val)
        return seq

    def parse_block(indent):
        if idx[0] >= len(lines):
            return None
        ind, content, lineno = lines[idx[0]]
        if ind != indent:
            fail("缩进不一致", lineno)
        if is_seq(content):
            return parse_seq(indent)
        return parse_map(indent)

    if not lines:
        return {}
    data = parse_block(lines[0][0])
    if idx[0] < len(lines):
        ind, content, lineno = lines[idx[0]]
        fail(f"不支持的 YAML 语法或缩进（{content!r}）", lineno)
    if not isinstance(data, dict):
        fail("顶层必须是映射")
    return data


def load_yaml(path):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    try:
        import yaml  # type: ignore
    except ImportError:
        return parse_yaml_subset(text)
    try:
        data = yaml.safe_load(text)
    except Exception as exc:  # PyYAML 的 YAMLError 不在标准库 typing 范围内
        raise YamlSubsetError(f"YAML 解析失败: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise YamlSubsetError("顶层必须是映射")
    return data


# --------------------------------------------------------------------------- 配置定位

def find_config(explicit=None, start=None):
    if explicit:
        if not os.path.isfile(explicit):
            raise FileNotFoundError(f"指定的配置文件不存在: {explicit}")
        return os.path.abspath(explicit)
    env = os.environ.get("EL_KIT_CONFIG")
    if env:
        if not os.path.isfile(env):
            raise FileNotFoundError(f"环境变量 EL_KIT_CONFIG 指向的配置文件不存在: {env}")
        return os.path.abspath(env)
    cur = os.path.abspath(start or os.getcwd())
    while True:
        cand = os.path.join(cur, CONFIG_NAME)
        if os.path.isfile(cand):
            return cand
        if os.path.isdir(os.path.join(cur, ".git")):
            break
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    home = os.path.expanduser("~")
    cand = os.path.join(home, ".config", "embedded-kit", "default.yaml")
    return cand if os.path.isfile(cand) else None


def find_user_config(explicit=None, start=None):
    """定位个人定制配置，顺序见模块文档。返回绝对路径或 None。"""
    if explicit:
        if not os.path.isfile(explicit):
            raise FileNotFoundError(f"指定的个人定制配置不存在: {explicit}")
        return os.path.abspath(explicit)
    env = os.environ.get("EL_KIT_USER_CONFIG")
    if env:
        if not os.path.isfile(env):
            raise FileNotFoundError(f"环境变量 EL_KIT_USER_CONFIG 指向的个人定制配置不存在: {env}")
        return os.path.abspath(env)
    cur = os.path.abspath(start or os.getcwd())
    while True:
        cand = os.path.join(cur, USER_CONFIG_NAME)
        if os.path.isfile(cand):
            return cand
        if os.path.isdir(os.path.join(cur, ".git")):
            break
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    home = os.path.expanduser("~")
    cand = os.path.join(home, ".config", "embedded-kit", "user.yaml")
    return cand if os.path.isfile(cand) else None


USER_CONFIG_KEYS = ("user", "custom")


def merge_user_config(cfg, user_doc):
    """把个人定制配置合并进项目配置。

    只允许覆盖 ``user`` / ``custom`` 两个顶层段（白名单），其它段（project /
    build_host / confidentiality 等）一律忽略，避免个人文件整块替换项目配置。
    """
    if not isinstance(user_doc, dict):
        return cfg
    for key in USER_CONFIG_KEYS:
        val = user_doc.get(key)
        if not isinstance(val, dict):
            continue
        base = cfg.get(key)
        merged = dict(base) if isinstance(base, dict) else {}
        merged.update(val)
        cfg[key] = merged
    return cfg


def normalize_user(cfg):
    """TODO 责任人/联系方式缺省回退到 user.name / user.email。"""
    user = cfg.get("user")
    if isinstance(user, dict):
        if not user.get("todo_owner") and user.get("name"):
            user["todo_owner"] = user["name"]
        if not user.get("todo_contact") and user.get("email"):
            user["todo_contact"] = user["email"]
    return cfg


def kit_root(config, config_path):
    env = os.environ.get("EL_KIT_ROOT")
    if env:
        return env
    if config:
        kr = config.get("kit_root")
        if kr:
            return str(kr)
    # 本文件位于 <KIT_ROOT>/shared/scripts/kitctx.py
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(os.path.dirname(here))


def dig(data, dotted, default=None):
    cur = data
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return default
        else:
            return default
    return default if cur is None else cur


# --------------------------------------------------------------------------- 磁盘探测（只读）

def has_debug_info(vmlinux):
    """返回 True/False/None（None=文件不存在或无法读取）。优先解析 ELF 节名，回退 file 命令。"""
    if not vmlinux or not os.path.isfile(vmlinux):
        return None
    try:
        with open(vmlinux, "rb") as fh:
            ident = fh.read(16)
            if ident[:4] == b"\x7fELF":
                cls = ident[4]            # 1=32bit, 2=64bit
                endian = "<" if ident[5] == 1 else ">"
                import struct
                if cls == 2:
                    fh.seek(0x28)
                    shoff = struct.unpack(endian + "Q", fh.read(8))[0]
                    fh.seek(0x3A)
                    shentsize, shnum, shstrndx = struct.unpack(endian + "HHH", fh.read(6))
                    ent_fmt, off_pos, size_pos, name_pos = endian + "IIQQQQIIQQ", 0x18, 0x20, 0
                    ent_size = 64
                else:
                    fh.seek(0x20)
                    shoff = struct.unpack(endian + "I", fh.read(4))[0]
                    fh.seek(0x2E)
                    shentsize, shnum, shstrndx = struct.unpack(endian + "HHH", fh.read(6))
                    ent_size = 40

                def read_sh(i):
                    fh.seek(shoff + i * shentsize)
                    b = fh.read(ent_size)
                    if len(b) < ent_size:
                        return None
                    if cls == 2:
                        name, _typ, _flags, _addr, off, size = struct.unpack(endian + "IIQQQQ", b[:40])
                    else:
                        name, _typ, _flags, _addr, off, size = struct.unpack(endian + "IIIIII", b[:24])
                    return name, off, size

                strtab = read_sh(shstrndx) if shnum and shstrndx < shnum else None
                if strtab:
                    _, str_off, str_size = strtab
                    fh.seek(str_off)
                    names = fh.read(str_size)
                    for i in range(shnum):
                        if i == shstrndx:
                            continue
                        sh = read_sh(i)
                        if not sh:
                            continue
                        nm_off = sh[0]
                        end = names.find(b"\0", nm_off)
                        nm = names[nm_off: end if end >= 0 else None].decode("ascii", "replace")
                        if nm == ".debug_info":
                            return True
                    return False
            # 非 ELF 或解析失败：回退 file 命令
        fh.close()
    except Exception:
        pass
    f = shutil.which("file")
    if f:
        try:
            r = subprocess.run([f, vmlinux], capture_output=True, text=True, timeout=10)
            out = (r.stdout or "") + (r.stderr or "")
            if "debug_info" in out:
                return True
            if "ELF" in out:
                return False
        except Exception:
            pass
    return None


ARCH_CONFIG = {
    "arm64": "CONFIG_ARM64", "arm": "CONFIG_ARM", "x86_64": "CONFIG_X86_64",
    "x86": "CONFIG_X86", "riscv": "CONFIG_RISCV", "mips": "CONFIG_MIPS",
    "powerpc": "CONFIG_PPC", "ppc": "CONFIG_PPC", "ppc64": "CONFIG_PPC64",
}

DEBUG_KEYS = [
    ("KASAN", "CONFIG_KASAN"),
    ("LOCKDEP", "CONFIG_LOCKDEP"),
    ("FTRACE", "CONFIG_FTRACE"),
    ("PSTORE", "CONFIG_PSTORE_RAM"),
]


def parse_kconfig(path):
    vals = {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if line.startswith("CONFIG_") and "=" in line:
                    k, _, v = line.partition("=")
                    vals[k] = v
                elif line.startswith("# CONFIG_") and line.endswith(" is not set"):
                    vals[line[2:].split()[0]] = "n"
    except OSError:
        return None
    return vals


def kernel_makefile_version(source_path):
    """从内核 Makefile 读取完整版本（VERSION.PATCHLEVEL.SUBLEVEL + EXTRAVERSION）。"""
    if not source_path or not os.path.isdir(source_path):
        return None
    mk = os.path.join(source_path, "Makefile")
    if not os.path.isfile(mk):
        return None
    kv = {}
    try:
        with open(mk, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = re.match(r"^(VERSION|PATCHLEVEL|SUBLEVEL|EXTRAVERSION)\s*=\s*(.*?)\s*$", line)
                if m:
                    kv[m.group(1)] = m.group(2)
                if all(k in kv for k in ("VERSION", "PATCHLEVEL", "SUBLEVEL", "EXTRAVERSION")):
                    break
    except OSError:
        return None
    if "VERSION" in kv and "PATCHLEVEL" in kv:
        return f"{kv['VERSION']}.{kv['PATCHLEVEL']}.{kv.get('SUBLEVEL', '0')}{kv.get('EXTRAVERSION', '')}"
    return None


def kernel_release_version(source_path):
    """读取构建产物 include/config/kernel.release（含 LOCALVERSION），没有则返回 None。"""
    if not source_path or not os.path.isdir(source_path):
        return None
    rel = os.path.join(source_path, "include", "config", "kernel.release")
    try:
        with open(rel, "r", encoding="utf-8", errors="replace") as fh:
            val = fh.read().strip()
    except OSError:
        return None
    return val or None


def kernel_base_version(version):
    """取 VERSION.PATCHLEVEL.SUBLEVEL 三段数值作为基础版本；无法解析返回 None。"""
    m = re.match(r"^\s*(\d+)\.(\d+)(?:\.(\d+))?", str(version or ""))
    if not m:
        return None
    return tuple(int(x) for x in (m.group(1), m.group(2), m.group(3) or "0"))


def is_remote_path(cfg):
    return bool(dig(cfg, "build_host.ssh.alias") or dig(cfg, "build_host.ssh.host"))


def ssh_target(cfg):
    alias = dig(cfg, "build_host.ssh.alias")
    if alias:
        return [str(alias)]
    host = dig(cfg, "build_host.ssh.host")
    if not host:
        return None
    user = dig(cfg, "build_host.ssh.user")
    port = dig(cfg, "build_host.ssh.port")
    dest = f"{user}@{host}" if user else str(host)
    return (["-p", str(port)] if port else []) + [dest]


# --------------------------------------------------------------------------- 子命令

def cmd_card(cfg, config_path):
    arch = dig(cfg, "project.arch", "arm64")
    soc = dig(cfg, "project.soc") or "?"
    kver = dig(cfg, "project.kernel.version") or "未确认"
    vendor = dig(cfg, "project.kernel.vendor_tree")
    vendor_tag = "原厂" if vendor is True else ("主线" if vendor is False else "原厂未知")
    cross = dig(cfg, "project.toolchain.cross_compile", "aarch64-linux-gnu-")
    build_sys = dig(cfg, "project.build_system", "未知")
    confirmed = dig(cfg, "project.kernel.version_confirmed") is True

    assumptions = []
    if not config_path:
        assumptions.append("无 .embedded-kit.yaml，使用默认假设（arch=arm64 等）")
    if not confirmed:
        assumptions.append("kernel.version 未确认（driver-dev 写代码前须提问）")

    print(f"[项目上下文] {arch} · {soc} · Linux {kver}({vendor_tag}) · {cross} · {build_sys}")

    # vmlinux 状态
    vmlinux = dig(cfg, "project.kernel.vmlinux")
    if not vmlinux:
        vml = "未配置 vmlinux"
    elif is_remote_path(cfg) and not os.path.isfile(vmlinux):
        vml = "vmlinux 在远程服务器（本地不校验）"
    else:
        dbg = has_debug_info(vmlinux)
        if dbg is None:
            vml = "vmlinux ❌ 不存在"
        elif dbg:
            vml = "vmlinux ✅ 含调试信息"
        else:
            vml = "vmlinux ⚠️ 缺调试信息（无 .debug_info）"

    # 调试配置
    kcfg_path = dig(cfg, "project.kernel.config")
    kcfg = None
    if kcfg_path and os.path.isfile(kcfg_path):
        kcfg = parse_kconfig(kcfg_path)
    elif kcfg_path and is_remote_path(cfg):
        kcfg = "__remote__"
    if kcfg == "__remote__":
        dbg_txt = "调试配置 在远程服务器（本地不校验）"
    elif kcfg:
        parts = [f"{name}{'✅' if kcfg.get(key) in ('y', 'm') else '❌'}" for name, key in DEBUG_KEYS]
        dbg_txt = "调试配置 " + " ".join(parts)
    else:
        dbg_txt = "调试配置 未配置 .config"

    print(f"  {vml} | {dbg_txt}")
    print(f"  假设项: {'；'.join(assumptions) if assumptions else '无'}")


def cmd_user(cfg, user_path, as_json):
    user = cfg.get("user") if isinstance(cfg.get("user"), dict) else {}
    custom = cfg.get("custom") if isinstance(cfg.get("custom"), dict) else {}
    if as_json:
        print(json.dumps({
            "config": user_path,
            "user": user,
            "custom": custom,
            "ready": bool(user.get("name") and user.get("email")),
        }, ensure_ascii=False, indent=2))
        return
    if not user and not custom:
        print("[用户配置] 未配置（复制 $KIT/.embedded-kit.user.yaml.example 为项目根 "
              ".embedded-kit.user.yaml 或 ~/.config/embedded-kit/user.yaml）")
        return
    name = user.get("name")
    email = user.get("email")
    who = str(name) if name else "未填写姓名"
    if email:
        who += f" <{email}>"
    line = f"[用户配置] {who}"
    if user.get("todo_owner") or user.get("todo_contact"):
        line += " · TODO 责任人: " + str(user.get("todo_owner") or "-")
        if user.get("todo_contact"):
            line += f" <{user['todo_contact']}>"
    if custom:
        line += " · 自定义: " + " ".join(f"{k}={v}" for k, v in custom.items())
    if user_path:
        line += f" · 来源: {user_path}"
    print(line)


def cmd_validate(cfg, config_path, check_ssh, strict):
    fails = warns = 0

    def emit(status, item, detail=""):
        nonlocal fails, warns
        if status == "FAIL":
            fails += 1
        elif status == "WARN":
            warns += 1
        print(f"[{status}] {item}: {detail}" if detail else f"[{status}] {item}")

    if not config_path:
        emit("FAIL", "配置文件", "未找到 .embedded-kit.yaml（可运行 detect_env.sh -w 生成）")
        return 1 if strict else 0

    if dig(cfg, "project.kernel.version_confirmed") is not True:
        emit("WARN", "version_confirmed", "未置 true；driver-dev 写代码前须向用户确认版本")

    remote = is_remote_path(cfg)

    # 1. 内核版本 vs Makefile
    ver = dig(cfg, "project.kernel.version")
    src = dig(cfg, "project.kernel.source_path")
    if not ver:
        emit("FAIL", "kernel.version", "未配置")
    elif not src:
        emit("WARN", "kernel.version", f"{ver}（未配置 source_path，无法核对 Makefile）")
    elif not os.path.isdir(src):
        emit("SKIP" if remote else "WARN", "kernel.version",
             f"source_path 不存在于本地（{src}）" + ("；远程模式可用 elrun.py 在服务器校验" if remote else ""))
    else:
        srcver = kernel_release_version(src) or kernel_makefile_version(src)
        if not srcver:
            emit("WARN", "kernel.version", f"{ver}（kernel.release/Makefile 中读不到版本）")
        elif srcver == str(ver):
            emit("PASS", "kernel.version", ver)
        elif kernel_base_version(srcver) is not None and kernel_base_version(srcver) == kernel_base_version(ver):
            # rc / localversion 等后缀差异不误判：只有基础三段不一致才 FAIL
            emit("WARN", "kernel.version",
                 f"配置 {ver} 与源码 {srcver} 基础版本一致，仅后缀不同（以源码实际版本为准）")
        else:
            emit("FAIL", "kernel.version", f"配置 {ver} ≠ 源码 {srcver}")

    # 2. vmlinux 存在与调试信息
    vmlinux = dig(cfg, "project.kernel.vmlinux")
    if not vmlinux:
        emit("WARN", "vmlinux", "未配置（符号化只能到函数级）")
    elif not os.path.isfile(vmlinux):
        emit("SKIP" if remote else "FAIL", "vmlinux",
             f"不存在: {vmlinux}" + ("（远程路径，本地跳过）" if remote else ""))
    else:
        dbg = has_debug_info(vmlinux)
        if dbg:
            emit("PASS", "vmlinux", "存在且含 debug_info")
        elif dbg is False:
            emit("WARN", "vmlinux", "存在但缺 .debug_info（行号不可信）")
        else:
            emit("WARN", "vmlinux", "存在但无法判断是否含调试信息")

    # 3. .config 架构一致
    arch = dig(cfg, "project.arch", "arm64")
    kcfg_path = dig(cfg, "project.kernel.config")
    if kcfg_path and os.path.isfile(kcfg_path):
        kcfg = parse_kconfig(kcfg_path) or {}
        want = ARCH_CONFIG.get(str(arch))
        if not want:
            emit("SKIP", "config.arch", f"未知架构 {arch}，不做核对")
        elif str(arch) == "x86" and kcfg.get("CONFIG_X86_64") in ("y", "m"):
            emit("FAIL", "config.arch", f".config 中 CONFIG_X86_64=y，与 project.arch=x86 不一致")
        elif kcfg.get(want) in ("y", "m"):
            emit("PASS", "config.arch", f"{want}=y 与 project.arch={arch} 一致")
        else:
            hit = sorted({k for k in ARCH_CONFIG.values() if kcfg.get(k) in ("y", "m")})
            emit("FAIL", "config.arch", f".config 中 {hit or '未找到架构配置'}，与 project.arch={arch} 不一致")
    elif kcfg_path and remote:
        emit("SKIP", "config.arch", "config 在远程服务器，本地跳过")
    else:
        emit("WARN", "config.arch", "未配置或不存在的 kernel.config")

    # 4. 交叉编译器可执行
    cross = dig(cfg, "project.toolchain.cross_compile")
    if not cross:
        emit("WARN", "toolchain", "未配置 cross_compile")
    else:
        gcc = shutil.which(str(cross) + "gcc")
        if gcc:
            emit("PASS", "toolchain", f"{cross}gcc → {gcc}")
        else:
            emit("WARN", "toolchain", f"{cross}gcc 不在 PATH" + ("（远程编译服务器上的工具链，本地跳过）" if remote else ""))

    # 5. build_host 连通性（可选）
    if remote:
        if check_ssh:
            target = ssh_target(cfg)
            if not target:
                emit("FAIL", "build_host", "ssh 配置不完整（缺 alias 或 host）")
            else:
                try:
                    r = subprocess.run(["ssh", "-o", "ConnectTimeout=8", *target, "true"],
                                       capture_output=True, text=True, timeout=15)
                    if r.returncode == 0:
                        emit("PASS", "build_host", "ssh 连通 " + " ".join(target))
                    else:
                        emit("WARN", "build_host", f"ssh 连通性失败: {(r.stderr or '').strip()[:120]}")
                except Exception as e:
                    emit("WARN", "build_host", f"ssh 执行失败: {e}")
        else:
            emit("PASS", "build_host", f"已配置（{ ' '.join(ssh_target(cfg) or []) }）；连通性用 validate --check-ssh 探测")
    else:
        emit("PASS", "build_host", "未配置（本机 Linux 模式）")

    print(f"\n汇总: {fails} FAIL · {warns} WARN")
    return 1 if (strict and fails) else 0


def cmd_get(cfg, key, default, as_json):
    val = dig(cfg, key, None)
    if val is None:
        val = default
    if as_json:
        print(json.dumps(val, ensure_ascii=False))
    elif isinstance(val, (dict, list)):
        print(json.dumps(val, ensure_ascii=False))
    elif isinstance(val, bool):
        print("true" if val else "false")
    elif val is not None:
        print(val)


ENV_KEYS = [
    ("ARCH", "project.arch"),
    ("SOC", "project.soc"),
    ("BOARD", "project.board"),
    ("KERNEL_VERSION", "project.kernel.version"),
    ("KERNEL_SOURCE", "project.kernel.source_path"),
    ("KERNEL_BUILD", "project.kernel.build_path"),
    ("VMLINUX", "project.kernel.vmlinux"),
    ("KCONFIG", "project.kernel.config"),
    ("MODULES_PATH", "project.kernel.modules_path"),
    ("CROSS_COMPILE", "project.toolchain.cross_compile"),
    ("BUILD_SYSTEM", "project.build_system"),
    ("BUILD_HOST_SSH", "build_host.ssh.alias"),
    ("BUILD_HOST_KIT_ROOT", "build_host.kit_root"),
    ("BOARD_SERIAL", "board_access.serial.device"),
    ("BOARD_SERIAL_BAUD", "board_access.serial.baudrate"),
    ("BOARD_SSH_HOST", "board_access.ssh.host"),
    ("BOARD_SSH_USER", "board_access.ssh.user"),
    ("USER_NAME", "user.name"),
    ("USER_EMAIL", "user.email"),
    ("USER_TODO_OWNER", "user.todo_owner"),
    ("USER_TODO_CONTACT", "user.todo_contact"),
]


def cmd_env(cfg, config_path, prefix):
    print(f"export {prefix}CONFIG={shlex.quote(config_path or '')}")
    print(f"export {prefix}ROOT={shlex.quote(kit_root(cfg, config_path))}")
    for suffix, key in ENV_KEYS:
        val = dig(cfg, key)
        if val is not None:
            print(f"export {prefix}{suffix}={shlex.quote(str(val))}")


# --------------------------------------------------------------------------- CLI

def usage():
    return __doc__.strip()


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=".embedded-kit.yaml 解析 / 上下文卡片 / 校验",
                                 epilog="子命令: card | validate | get | env | json | where | user")
    ap.add_argument("--config", help="显式指定 .embedded-kit.yaml 路径")
    ap.add_argument("--user-config", help="显式指定个人定制配置 .embedded-kit.user.yaml 路径")
    ap.add_argument("--debug-stack", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("cmd", nargs="?", choices=["card", "validate", "get", "env", "json", "where", "user"],
                    help="子命令")
    ap.add_argument("args", nargs="*", help="子命令参数")
    ap.add_argument("--default", help="get 的默认值")
    ap.add_argument("--json", action="store_true", help="get/json 输出 JSON")
    ap.add_argument("--strict", action="store_true", help="validate: 有 FAIL 时退出码 1")
    ap.add_argument("--check-ssh", action="store_true", help="validate: 探测 build_host SSH 连通性")
    ap.add_argument("--prefix", default="KIT_", help="env 变量前缀，默认 KIT_")
    a = ap.parse_args(argv)

    try:
        config_path = find_config(a.config)
        cfg = load_yaml(config_path) if config_path else {}
        user_start = os.path.dirname(os.path.abspath(config_path)) if config_path else None
        user_path = find_user_config(a.user_config, start=user_start)
        if user_path:
            merge_user_config(cfg, load_yaml(user_path))
    except (YamlSubsetError, OSError) as exc:
        eprint(f"配置错误: {exc}")
        return 2
    normalize_user(cfg)
    cmd = a.cmd or "card"

    if cmd == "where":
        if not config_path:
            eprint("未找到 .embedded-kit.yaml")
            return 1
        print(config_path)
        return 0
    if cmd == "card":
        cmd_card(cfg, config_path)
        return 0
    if cmd == "validate":
        return cmd_validate(cfg, config_path, a.check_ssh, a.strict)
    if cmd == "get":
        if not a.args:
            eprint("用法: kitctx.py get <dotted.key> [--default V] [--json]")
            return 2
        cmd_get(cfg, a.args[0], a.default, a.json)
        return 0
    if cmd == "env":
        cmd_env(cfg, config_path, a.prefix)
        return 0
    if cmd == "json":
        print(json.dumps(cfg, ensure_ascii=False, indent=2))
        return 0
    if cmd == "user":
        cmd_user(cfg, user_path, a.json)
        return 0
    eprint(usage())
    return 2


if __name__ == "__main__":
    sys.exit(main())
