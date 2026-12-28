#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""
elrun.py —— 按 shared/remote-execution.md 经 SSH 在编译服务器上执行套件脚本，并自动换算路径

用法:
  elrun.py [--config FILE] [--dry-run] [--stdin FILE|-] [--no-convert] <script-rel> [args...]
  elrun.py [--config FILE] map <path>...         本地路径 → 服务器路径（打印）
  elrun.py [--config FILE] unmap <path>...       服务器路径 → 本地路径（打印）
  elrun.py [--config FILE] check                 ssh 连通性 + 路径映射自检

  <script-rel>   相对套件根的脚本路径，如 skills/elinux-bug-analysis/scripts/symbolize.sh
                 （也接受 skills/... 开头的绝对路径）。
  args           参数中凡是命中的本地路径（存在，或其前缀匹配 build_host.path_map）自动换成服务器路径；
                 --no-convert 关闭换算。参数是 `file:12` 或 `file:10-20` 形式时只换算 file 部分。
  --stdin FILE   把本地文件内容经 stdin 送入远程命令（如 symbolize.sh 读日志）；`-` 为当前 stdin。
  --dry-run      只打印将执行的 ssh / 本地命令，不执行。

行为:
  - 配置有 build_host 段 → 远程模式：等价于
        ssh [-p PORT] [USER@]HOST "cd <remote_cwd> && bash <build_host.kit_root>/<script-rel> <server args...>"
    （build_host.kit_root 按 remote-execution.md 应为服务器上的套件部署路径；缺省回退本地 kit_root）
  - 无 build_host 段 → 本机模式：直接执行 <本地kit_root>/<script-rel>（路径不换算）。
  - 脚本后缀 .sh/.bash 用 bash；.py 用 python3；.mjs 用 node。
  - 退出码原样返回；ssh 连接失败返回 255。

依赖: 标准库。配置解析直接复用同目录 kitctx.py（含 PyYAML 缺失时的内置 YAML 子集解析）。
"""
import os
import re
import shlex
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kitctx  # noqa: E402


# --------------------------------------------------------------------------- 路径映射

def _norm(p):
    return str(p).replace("\\", "/")


def path_map_entries(cfg):
    entries = kitctx.dig(cfg, "build_host.path_map") or []
    out = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        local, remote = e.get("local"), e.get("remote")
        if not local or not remote:
            continue
        local = _norm(local)
        if not local.endswith("/"):
            local += "/"
        remote = _norm(remote)
        if not remote.endswith("/"):
            remote += "/"
        out.append((local, remote))
    # 最长前缀优先
    out.sort(key=lambda x: len(x[0]), reverse=True)
    return out


def _is_windows_abs(p):
    return bool(re.match(r"^[A-Za-z]:/", p))


def local_to_remote(p, cfg):
    """本地路径 → 服务器路径。不命中任何映射时原样返回。"""
    if not p:
        return p
    p = _fix_msys(p)
    n = _norm(p)
    # 已经是服务器绝对路径（以 / 开头且没有本地映射命中）→ 原样返回
    for local, remote in path_map_entries(cfg):
        if n.lower().startswith(local.lower()):
            rest = n[len(local):].lstrip("/")
            return remote.rstrip("/") + ("/" + rest if rest else "")
        # 目录本身不带尾部斜杠，例如 Z:/kernel 命中 local "Z:/"
    # 精确等于 local 去掉尾斜杠
    for local, remote in path_map_entries(cfg):
        if n.lower() + "/" == local.lower():
            return remote.rstrip("/")
    return p


def remote_to_local(p, cfg):
    if not p:
        return p
    p = _fix_msys(p)
    n = _norm(p)
    # 映射根目录本身（/work）也要能反向映射；否则 local_to_remote("Z:/") 不成对
    for local, remote in path_map_entries(cfg):
        if n.rstrip("/").lower() == remote.rstrip("/").lower():
            base = local.rstrip("/")
            return base + ("/" if re.fullmatch(r"[A-Za-z]:", base) else "")
    best = None
    for local, remote in path_map_entries(cfg):
        if n.lower().startswith(remote.lower()):
            cand = (len(remote), local, remote)
            if not best or cand[0] > best[0]:
                best = cand
    if best:
        _, local, remote = best
        rest = n[len(remote):].lstrip("/")
        base = local.rstrip("/")
        # Windows 盘符形态保留 `Z:/x` 而不是 `Z:/x` 多斜杠
        return (base + "/" + rest) if rest else (local if local.endswith("/") else base)
    return p


_SPLIT_LINE_RE = re.compile(r"^(.+?)(:\d+(?:-\d+)?)?$")


def _fix_msys(p):
    """Git Bash (MSYS) 会把 `/work/x` 参数自动转成 `C:/Program Files/Git/work/x`；还原为服务器路径。"""
    if os.name != "nt" or not _is_windows_abs(_norm(p)):
        return p
    n = _norm(p)
    low = n.lower()
    for pre in ("c:/program files/git/", "c:/program files (x86)/git/"):
        if low.startswith(pre):
            return "/" + n[len(pre):]
    return p


def convert_arg(arg, cfg, no_convert=False):
    """转换单个命令行参数；兼容 `path:line` / `path:10-20` 形式。no_convert 时只修 MSYS 误转。"""
    arg = _fix_msys(arg)
    if no_convert:
        return arg
    m = _SPLIT_LINE_RE.match(arg) if os.name == "nt" else None
    if m and not os.path.exists(arg):
        path_part, suffix = m.group(1), m.group(2) or ""
        conv = local_to_remote(path_part, cfg)
        if conv != path_part:
            return conv + suffix
    return local_to_remote(arg, cfg)


# --------------------------------------------------------------------------- 命令构造

def script_runner(rel, remote=False):
    ext = os.path.splitext(rel)[1].lower()
    if ext in (".sh", ".bash"):
        return ["bash"]
    if ext == ".py":
        # Windows 上 python3 是 Microsoft Store stub（exit 49）；本地模式用 python，远程 Linux 用 python3
        return ["python3"] if (remote or os.name != "nt") else ["python"]
    if ext in (".mjs", ".js"):
        return ["node"]
    return []


def ssh_base(cfg):
    alias = kitctx.dig(cfg, "build_host.ssh.alias")
    if alias:
        alias = str(alias)
        if alias.startswith("-") or any(c in alias for c in "\r\n\0"):
            raise ValueError("build_host.ssh.alias 非法：不能以 '-' 开头或包含控制字符")
        return ["ssh", alias]
    host = kitctx.dig(cfg, "build_host.ssh.host")
    if not host:
        return None
    user = kitctx.dig(cfg, "build_host.ssh.user")
    port = kitctx.dig(cfg, "build_host.ssh.port")
    host = str(host)
    if host.startswith("-") or any(c.isspace() or c in "\r\n\0" for c in host):
        raise ValueError("build_host.ssh.host 非法：不能以 '-' 开头或包含空白/控制字符")
    if user is not None:
        user = str(user)
        if user.startswith("-") or any(c.isspace() or c in "@\r\n\0" for c in user):
            raise ValueError("build_host.ssh.user 非法")
    dest = f"{user}@{host}" if user else host
    cmd = ["ssh"]
    if port:
        try:
            port_num = int(port)
        except (TypeError, ValueError) as exc:
            raise ValueError("build_host.ssh.port 必须是 1..65535 的整数") from exc
        if not 1 <= port_num <= 65535:
            raise ValueError("build_host.ssh.port 必须是 1..65535 的整数")
        cmd += ["-p", str(port_num)]
    cmd.append(dest)
    return cmd


def is_remote(cfg):
    return ssh_base(cfg) is not None


def build_command(cfg, kit_root, script_rel, args):
    """返回 (argv 列表, 是否远程, 展示用命令字符串)。"""
    script_rel = resolve_script(script_rel, kit_root)
    remote_mode = is_remote(cfg)
    runner = script_runner(script_rel, remote=remote_mode)
    if remote_mode:
        rkit = kitctx.dig(cfg, "build_host.kit_root") or kit_root
        rscript = _norm(rkit).rstrip("/") + "/" + script_rel.lstrip("/")
        remote_parts = runner + [rscript] + args
        # 远端工作目录：若当前目录在本地映射内，则换算出对应的服务器目录；否则留在 ssh 默认 home
        cur = os.getcwd()
        rcwd = local_to_remote(cur, cfg)
        if rcwd == _norm(cur) and os.path.isabs(cur) and not _is_windows_abs(_norm(cur)):
            rcwd = None  # 非映射目录不 cd
        elif _is_windows_abs(_norm(rcwd)) or not os.path.isabs(rcwd):
            rcwd = None
        inner = " ".join(shlex.quote(x) for x in remote_parts)
        if rcwd:
            inner = f"cd {shlex.quote(rcwd)} && {inner}"
        argv = ssh_base(cfg) + [inner]
        return argv, True, " ".join(shlex.quote(x) for x in argv)
    else:
        lscript = _norm(kit_root).rstrip("/") + "/" + script_rel.lstrip("/")
        argv = runner + [lscript] + args
        return argv, False, " ".join(shlex.quote(x) for x in argv)


def resolve_script(rel, kit_root):
    """把用户给的脚本参数规整为相对套件根的 posix 路径。"""
    if not isinstance(rel, str) or "\x00" in rel:
        raise ValueError("脚本路径非法")
    n = _norm(rel)
    root_abs = os.path.abspath(str(kit_root))
    root_real = os.path.realpath(root_abs)
    candidate = n if os.path.isabs(n) else os.path.join(root_abs, n)
    candidate = os.path.abspath(candidate)
    candidate_real = os.path.realpath(candidate)
    for root, cand in ((root_abs, candidate), (root_real, candidate_real)):
        try:
            inside = os.path.normcase(os.path.commonpath([root, cand])) == os.path.normcase(root)
        except ValueError:
            inside = False
        if not inside:
            raise ValueError(f"脚本路径逃出套件根: {rel}")
    rel_out = os.path.relpath(candidate_real, root_real)
    if rel_out in (".", "") or rel_out.startswith(".." + os.sep):
        raise ValueError(f"脚本路径非法: {rel}")
    return _norm(rel_out)


# --------------------------------------------------------------------------- 子命令

def cmd_map(cfg, paths, reverse=False):
    for p in paths:
        print(remote_to_local(p, cfg) if reverse else local_to_remote(p, cfg))
    return 0


def cmd_check(cfg, config_path):
    if not config_path:
        print("[FAIL] 未找到 .embedded-kit.yaml")
        return 1
    local = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    print(f"[info] kit_root(本地) = {kitctx.kit_root(cfg, config_path)}")
    if not is_remote(cfg):
        print("[PASS] build_host 未配置 → 本机模式")
        return 0
    try:
        tgt = ssh_base(cfg)
    except ValueError as exc:
        print(f"[FAIL] {exc}")
        return 2
    print(f"[info] ssh 目标: {' '.join(tgt)}")
    print(f"[info] build_host.kit_root = {kitctx.dig(cfg, 'build_host.kit_root') or '(缺省回退本地 kit_root)'}")
    for e in path_map_entries(cfg):
        print(f"[info] path_map: {e[0]} ↔ {e[1]}")
    try:
        r = subprocess.run([*tgt, "-o", "ConnectTimeout=8", "true"], capture_output=True, text=True, timeout=15)
        if r.returncode == 0:
            print("[PASS] ssh 连通")
        else:
            print(f"[WARN] ssh 连通失败: {(r.stderr or '').strip()[:160]}")
    except Exception as e:
        print(f"[WARN] ssh 执行失败: {e}")
    # 校验服务器上的脚本是否存在
    rkit = kitctx.dig(cfg, "build_host.kit_root")
    if rkit:
        probe = " ".join(shlex.quote(x) for x in ["ls", _norm(rkit).rstrip("/") + "/shared/scripts"])
        try:
            r = subprocess.run([*tgt, probe], capture_output=True, text=True, timeout=15)
            if r.returncode == 0:
                print("[PASS] 服务器套件脚本目录可达")
            else:
                print(f"[WARN] 服务器套件目录不可达: {(r.stderr or '').strip()[:160]}")
        except Exception as e:
            print(f"[WARN] 服务器目录探测失败: {e}")
    return 0


def cmd_run(cfg, config_path, kit_root, args, stdin_path, dry_run, no_convert):
    # 解析第一个非选项参数为脚本；其余原样
    script_arg = args[0]
    script_rel = resolve_script(script_arg, kit_root)
    rest = args[1:]
    if is_remote(cfg):
        rest = [convert_arg(a, cfg, no_convert) for a in rest]
    else:
        rest = [_fix_msys(a) for a in rest]
    argv, remote, pretty = build_command(cfg, kit_root, script_rel, rest)

    if dry_run:
        print(pretty)
        return 0

    data = None
    if stdin_path:
        if stdin_path == "-":
            data = sys.stdin.buffer.read()
        else:
            try:
                with open(stdin_path, "rb") as fh:
                    data = fh.read()
            except OSError as e:
                print(f"[elrun] 无法读取 stdin 文件: {e}", file=sys.stderr)
                return 2

    if remote:
        # ssh 会把 stdin 透传给远端进程
        if data is None:
            r = subprocess.run(argv)
        else:
            r = subprocess.run(argv, input=data)
        return r.returncode
    else:
        if data is None:
            r = subprocess.run(argv)
        else:
            r = subprocess.run(argv, input=data)
        return r.returncode


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    # 第一个位置参数是子命令或脚本
    # 采用手工拆分：所有以 - 开头直到第一个非选项的作为选项
    raw = list(sys.argv[1:] if argv is None else argv)
    opts = []
    pos = []
    i = 0
    while i < len(raw):
        a = raw[i]
        if a in ("--config", "--stdin") and i + 1 < len(raw):
            opts.append((a, raw[i + 1]))
            i += 2
            continue
        if a.startswith("-") and not pos:
            opts.append((a, True))
            i += 1
            continue
        pos.append(a)
        i += 1

    o = {"config": None, "dry_run": False, "stdin": None, "no_convert": False, "help": False}
    for k, v in opts:
        if k == "--config":
            o["config"] = v
        elif k == "--dry-run":
            o["dry_run"] = True
        elif k == "--stdin":
            o["stdin"] = v
        elif k == "--no-convert":
            o["no_convert"] = True
        elif k in ("-h", "--help"):
            o["help"] = True
    if o["help"] or not pos:
        print(__doc__.strip())
        return 0 if o["help"] else 2

    try:
        config_path = kitctx.find_config(o["config"])
        cfg = kitctx.load_yaml(config_path) if config_path else {}
    except (OSError, ValueError) as exc:
        print(f"[elrun] 配置错误: {exc}", file=sys.stderr)
        return 2
    kit_root = kitctx.kit_root(cfg, config_path)

    sub = pos[0]
    try:
        if sub == "map":
            return cmd_map(cfg, pos[1:])
        if sub == "unmap":
            return cmd_map(cfg, pos[1:], reverse=True)
        if sub == "check":
            return cmd_check(cfg, config_path)
        return cmd_run(cfg, config_path, kit_root, pos, o["stdin"], o["dry_run"], o["no_convert"])
    except (ValueError, OSError) as exc:
        print(f"[elrun] 错误: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
