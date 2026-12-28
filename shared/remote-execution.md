# 远程执行约定（Windows 工作机 + SSH 编译服务器）

本文档是"Windows 控制端 + Linux 编译端"模式下脚本执行与路径换算的**唯一权威来源**。
各技能（el-project-context / el-router / elinux-bug-analysis / elinux-driver-dev / elinux-code-review）在远程模式下均按本文档执行。

## 1. 适用条件

- `.embedded-kit.yaml` 中存在 `build_host` 段，且当前主机不是源码所在机（典型：Windows 工作机，源码经 Samba 挂载，编译经 SSH 在 Linux 服务器进行）。
- **无 `build_host` 段 = 本机 Linux 模式**，一切按各技能原有方式执行，本文档不生效。

## 2. 路径换算

yaml 中 `project.kernel.*` 等路径**一律为服务器路径**（脚本直接消费）。换算规则：

- 执行脚本前：本地路径 → 服务器路径（local→remote）；
- Claude 读/改文件前：服务器路径 → 本地路径（remote→local）；
- 统一为正斜杠后做**最长前缀匹配**（`build_host.path_map`，可多条）；Windows 侧盘符与路径大小写不敏感。

示例（`path_map: [{local: "Z:/", remote: "/work"}]`）：

```
Z:/kernel/drivers/foo.c  ↔  /work/kernel/drivers/foo.c
```

## 3. 双 kit_root

- **本地套件根**：按 el-project-context 现有规则定位（`EL_KIT_ROOT` / yaml `kit_root` / 技能目录相对），用于读取 `shared/` 模板等本地资源。
- **`build_host.kit_root`**：套件在服务器上的部署路径，仅用于拼远程脚本路径。
- 两者并存、互不覆盖。detect_env 在服务器运行时探测出的 kit_root 是服务器路径，应归入 `build_host.kit_root`。

## 4. 执行模板

**首选包装脚本 `shared/scripts/elrun.py`**（读 `build_host`、自动做 local→remote 最长前缀换算、处理 Windows 引号与 MSYS 路径误转、stdin 管道）：

```bash
# 本地路径/服务器路径混用均可，自动换算；脚本路径相对套件根（KIT_ROOT）
python3 shared/scripts/elrun.py skills/elinux-bug-analysis/scripts/symbolize.sh \
    -e Z:/kernel/vmlinux -k Z:/kernel Z:/logs/oops.log

# 日志经 stdin 送入
python3 shared/scripts/elrun.py --stdin oops.log \
    skills/elinux-bug-analysis/scripts/symbolize.sh -e /work/kernel/vmlinux -k /work/kernel

# 只看将执行的命令（不执行）；映射自检；连续映射多个路径
python3 shared/scripts/elrun.py --dry-run <script-rel> <args...>
python3 shared/scripts/elrun.py check
python3 shared/scripts/elrun.py map Z:/kernel/a.c Z:/logs/oops.log
python3 shared/scripts/elrun.py unmap /work/kernel/a.c
```

- 无 `build_host` 段时 elrun 自动退化为本机执行（Windows 上用 `python` 跑 `.py`）；脚本后缀决定用 bash / python3 / node。
- `--no-convert` 关闭参数路径换算（只修 MSYS 误转）。

手动拼 SSH 的原始模板（elrun 不可用时）：

```bash
ssh <alias> "bash <build_host.kit_root>/skills/<skill>/scripts/<script>.sh <服务器路径参数>"
```

- `<alias>` 取 `build_host.ssh.alias`；无 alias 时用 `ssh -p <port> <user>@<host>`。
- 用 Windows 自带的 OpenSSH 客户端即可，无需额外安装。
- Git Bash 下注意引号：外层双引号、内层单引号，避免 `$`、反引号被本地 shell 先行展开。
- 编译类检查（W=1、sparse、smatch）耗时较长，SSH 命令需设置长超时；失败时先取回服务器日志再下结论。

## 5. 首次引导

1. 向用户询问 SSH 目标（别名或 host/user/port）与 Samba↔服务器路径映射。
2. 把套件一次性部署到服务器（git clone 或 scp），路径记入 `build_host.kit_root`。
3. 远程执行 `detect_env.sh -w`：先 cd 到服务器项目根（或用 `-p <项目根>` 指定），否则 yaml 会写进 SSH 登录 home。yaml 落在项目根后经 Samba 在 Windows 侧可见。
4. 人工补写 `build_host` 段，并核对 `soc`、`board` 字段；把生成 yaml 的顶层 `kit_root`（服务器路径）移入 `build_host.kit_root`，顶层 `kit_root` 改为本地 Windows 套件路径或删除（回退 EL_KIT_ROOT/相对定位）。

## 6. 各脚本要点

| 脚本 | 要点 |
|---|---|
| elrun.py | 远程执行通用入口：`python3 shared/scripts/elrun.py <script-rel> <args...>`，自动换算路径 |
| detect_env.sh | 远程执行（host 模式）；`-t` 板端模式不变，仍按 `board_access` 在开发板上运行 |
| symbolize.sh | Windows 本地日志经 stdin 管道送入（`elrun.py --stdin oops.log ...`），输出直接回流本地 |
| check_driver.sh | 远程执行；用 `-o` 把日志目录指到 Samba 导出内（如 `/work/logs/check-xxx`），Windows 侧直接读日志 |
| run_static_checks.sh | 同上；`-p/-f/-d` 三种输入模式的对象路径均用服务器路径 |

检查类日志取回本地后，先跑 `shared/scripts/filter_expected.py --dir <日志目录> --outdir <精简目录>` 折叠团队约定预期告警（oem 前缀、`-gpio` 单数），只读精简日志。

symbolize  stdin 示例（本地 oops.log 不在服务器上时）：

```bash
ssh devserver "bash /opt/elinux-devkit/skills/elinux-bug-analysis/scripts/symbolize.sh -e /work/kernel/vmlinux -k /work/kernel" < oops.log
```

## 7. CRLF 防护

Windows 侧编辑器/git 可能给源码引入 CRLF 行尾，服务器端编译与 checkpatch 都会报错。约定：

- Windows 侧编辑过的文件，远程构建/检查前先清理 CR：

```bash
ssh <alias> "sed -i 's/\r$//' <files>"
```

- 建议：编辑器对内核源码保持 LF；仓库 git 配置 `core.autocrlf=false`。

## 8. 连通性校验

加载配置时可选执行 `ssh <alias> true` 探测连通性；失败时提示用户（检查网络/密钥/alias），但不中断流程。