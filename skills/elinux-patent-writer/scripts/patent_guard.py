#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""elinux-patent-writer 的专利受控写出守卫（审计 P1-14）。

背景：当前 Claude Code 插件格式没有可注册的写前 hook / 权限拦截点，无法在
操作系统层强制阻止任意 Write/Edit/Bash。本脚本提供**可测试的技术门禁**：
所有专利文件应经由它落盘；strict 且调用方未确认用户授权时，它在创建目录或
写文件之前直接拒绝，并以非零退出码结束。

用法（在项目根执行；KIT_ROOT 为套件根绝对路径）::

    # 1) 写前检查（不写文件）
    python "$KIT_ROOT/skills/elinux-patent-writer/scripts/patent_guard.py" check \\
      --target "eldk-output/patents/交底书.md"

    # 2) 受控写出：正文从 stdin 传入，脚本在确认授权后才创建父目录并写入
    python "$KIT_ROOT/skills/elinux-patent-writer/scripts/patent_guard.py" write \\
      --target "eldk-output/patents/交底书.md" --authorized <<'EOF'
    ...专利正文...
    EOF

模式解析（patent_mode 缺省即 strict）：
- 查找当前目录及其祖先的 .embedded-kit.yaml；`--config` 可显式指定（文件不存在则报错）。
- `confidentiality.patent_mode: strict` → 必须带 `--authorized` 才允许；
- 其他值 → 按用户指示（不要求 --authorized，但仍建议由用户明确要求后才写）。

退出码: 0=允许/写入成功；2=strict 拒绝；1=参数/配置/IO/空内容等错误。

限制：本脚本只能约束“走这个脚本”的写入路径；它不能阻止模型或其它工具直接
调用 Write/Edit/重定向绕过。因此 strict 仍是行为约定，不是安全沙箱；SKILL.md
已如实说明。
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_REFUSED = 2

DEFAULT_MODE = "strict"


class GuardError(Exception):
    pass


def _utf8_stdio():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                pass


def find_config(explicit=None):
    """返回 .embedded-kit.yaml 路径；找不到返回 None。显式路径不存在则报错。"""
    if explicit:
        p = Path(explicit).expanduser()
        if not p.is_file():
            raise GuardError(f"--config 指定的配置文件不存在: {p}")
        return p.resolve()
    cur = Path.cwd().resolve()
    for d in (cur, *cur.parents):
        p = d / ".embedded-kit.yaml"
        if p.is_file():
            return p
    return None


def read_patent_mode(config_path):
    """读取 confidentiality.patent_mode；缺失/文件缺失一律按 strict（默认）。"""
    if config_path is None:
        return DEFAULT_MODE
    try:
        text = Path(config_path).read_text(encoding="utf-8-sig")
    except OSError as e:
        raise GuardError(f"无法读取配置 {config_path}: {e}") from e

    in_conf = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        stripped = line.strip()
        if not in_conf:
            if indent == 0 and re.match(r"^confidentiality\s*:\s*$", stripped):
                in_conf = True
            continue
        if indent == 0:
            break  # 离开 confidentiality 块
        m = re.match(r"^patent_mode\s*:\s*(.*)$", stripped)
        if m:
            val = m.group(1).strip().strip("'\"")
            if val.lower() in ("", "null", "~", "none"):
                return DEFAULT_MODE
            return val
    return DEFAULT_MODE


def is_strict(mode):
    return str(mode).strip().lower() == "strict"


def _refusal_message(abs_target, config_path, mode):
    where = f"（配置: {config_path}）" if config_path else "（未找到 .embedded-kit.yaml，默认 strict）"
    return (
        f"拒绝落盘：{abs_target}\n"
        f"confidentiality.patent_mode={mode}{where}，且调用方未传 --authorized。\n"
        "strict 模式下，只有用户在本轮明确要求把该专利内容写入此路径，"
        "主会话确认后才能带 --authorized 重试。\n"
        "本次调用未创建任何目录或文件（已写入的既有文件未被改动）。"
    )


def gate(args):
    """返回 (allowed, abs_target, mode, config_path)。"""
    abs_target = Path(args.target).expanduser().resolve()
    config_path = find_config(args.config)
    mode = read_patent_mode(config_path)
    allowed = not (is_strict(mode) and not args.authorized)
    return allowed, abs_target, mode, config_path


def cmd_check(args):
    allowed, abs_target, mode, config_path = gate(args)
    if not allowed:
        print(_refusal_message(abs_target, config_path, mode), file=sys.stderr)
        return EXIT_REFUSED
    if is_strict(mode):
        print(f"允许落盘（strict，已确认用户授权）: {abs_target}")
    else:
        print(f"允许落盘（patent_mode={mode}，非 strict）: {abs_target}")
    return EXIT_OK


def _read_stdin_utf8():
    if sys.stdin is None:
        raise GuardError("write 需要从 stdin 传入专利正文")
    if hasattr(sys.stdin, "isatty") and sys.stdin.isatty():
        raise GuardError("write 需要从 stdin 管道/heredoc 传入专利正文；检测到交互终端，拒绝空写")
    data = sys.stdin.buffer.read()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise GuardError(f"stdin 不是合法 UTF-8: {e}") from e
    if not text.strip():
        raise GuardError("stdin 内容为空，拒绝写入空文件")
    return text


def cmd_write(args):
    # 先过门禁：strict 未授权时任何目录/文件操作都不得发生
    allowed, abs_target, mode, config_path = gate(args)
    if not allowed:
        print(_refusal_message(abs_target, config_path, mode), file=sys.stderr)
        return EXIT_REFUSED

    try:
        content = _read_stdin_utf8()
    except GuardError as e:
        print(f"错误：{e}", file=sys.stderr)
        return EXIT_ERROR

    if is_strict(mode):
        # SKILL 要求 strict 授权写入前复述将写入的绝对路径
        print(f"strict 授权落盘（用户已明确要求）: {abs_target}")

    parent = abs_target.parent
    tmp = None
    try:
        parent.mkdir(parents=True, exist_ok=True)
        tmp = parent / f".{abs_target.name}.tmp-{os.getpid()}"
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        os.replace(tmp, abs_target)
        tmp = None
    except OSError as e:
        print(f"错误：写入 {abs_target} 失败: {e}", file=sys.stderr)
        return EXIT_ERROR
    finally:
        if tmp is not None:
            try:
                tmp.unlink()
            except OSError:
                pass

    print(f"已写入: {abs_target}")
    return EXIT_OK


def build_parser():
    p = argparse.ArgumentParser(
        prog="patent_guard.py",
        description="elinux-patent-writer 受控写出守卫：strict 未授权时拒绝落盘")
    sub = p.add_subparsers(dest="command", required=True)

    for name, help_text in (("check", "只做写前检查，不写文件"),
                            ("write", "受控写出，正文从 stdin 读取（UTF-8）")):
        sp = sub.add_parser(name, help=help_text)
        sp.add_argument("--target", required=True, help="要写入的目标文件路径")
        sp.add_argument("--config", default=None,
                        help=".embedded-kit.yaml 路径；缺省从 cwd 向上查找")
        sp.add_argument("--authorized", action="store_true",
                        help="确认用户已在本轮明确要求写入该路径（strict 必需）")
        sp.set_defaults(func=cmd_check if name == "check" else cmd_write)
    return p


def main(argv=None):
    _utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except GuardError as e:
        print(f"错误：{e}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
