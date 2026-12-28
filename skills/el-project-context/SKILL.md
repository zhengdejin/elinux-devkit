---
name: el-project-context
description: 加载和维护嵌入式Linux项目上下文（内核版本、架构、SoC、交叉工具链、构建系统、vmlinux路径、调试配置）。在执行任何嵌入式Linux技能前用于获取环境信息；或当用户说"配置项目"、"初始化套件"、"切换内核版本/SoC"、"检测开发环境"时使用。可运行脚本自动探测并生成 .embedded-kit.yaml。
---

# 项目上下文管理

## 何时使用

- **被动**：其他技能开始工作前需要环境信息（内核版本、架构等）
- **主动**：用户要求初始化、查看或修改项目配置

## 流程

> **首选工具**：`shared/scripts/kitctx.py` 已把下面"查找/校验/输出卡片"做成一条命令，不要再手工读 yaml 或逐项探测。
> 解释器：Windows 用 `python`，其他平台 `python3`（下同）；`KIT=<kit_root>`。
>
> ```bash
> python $KIT/shared/scripts/kitctx.py card      # 输出一行 [项目上下文] 卡片（含 vmlinux/.config 只读探测）
> python $KIT/shared/scripts/kitctx.py validate  # 第 4 节的逐项校验（PASS/WARN/SKIP/FAIL）
> python $KIT/shared/scripts/kitctx.py where     # 实际解析到的配置文件路径
> python $KIT/shared/scripts/kitctx.py get project.kernel.version [--default V]
> python $KIT/shared/scripts/kitctx.py user [--json]    # 个人定制信息（姓名/email/TODO 责任人/custom）
> ```
>
> 只有无命令执行能力时才人工执行下面的步骤。

### 1. 查找配置文件

`kitctx.py` 按以下顺序查找，找到第一个即停止：

1. 用户在对话中明确给出的信息（优先级最高，覆盖文件内容）
2. 当前工作目录的 `.embedded-kit.yaml`（或 `--config` / 环境变量 `EL_KIT_CONFIG`）
3. 向上逐级查找父目录，直到 git 顶层目录
4. `~/.config/embedded-kit/default.yaml`（个人全局默认）

显式指定（`--config FILE` / `EL_KIT_CONFIG`）的路径不存在时 `kitctx.py` 报错退出（退出码 2），不会回退到默认假设或当前目录配置；`--user-config` / `EL_KIT_USER_CONFIG` 同样如此。

**个人定制配置（与项目配置分离，不随项目共享）**：

- 查找顺序：`--user-config FILE` / 环境变量 `EL_KIT_USER_CONFIG` → 项目配置同目录及向上的 `.embedded-kit.user.yaml` → `~/.config/embedded-kit/user.yaml`
- 样例：套件根 `.embedded-kit.user.yaml.example`；复制为项目根 `.embedded-kit.user.yaml`（建议加入 `.gitignore`）或 `~/.config/embedded-kit/user.yaml` 后填写
- 字段：`user.name`（用户名）、`user.email`（邮箱）、`user.todo_owner` / `user.todo_contact`（TODO 待确认项责任人/联系方式，缺省回退 `name`/`email`）、任意 `custom.<key>` 自定义信息
- 合并边界：个人文件**只允许覆盖 `user` 与 `custom` 两个顶层段**（逐键合并）；`project` / `build_host` / `confidentiality` 等其它段即使写入个人文件也会被忽略，避免整块替换项目配置或降低保密级别
- 读取：`kitctx.py user --json`（含 `ready`/`config`/`user`/`custom`）、`kitctx.py get user.email`、`kitctx.py get custom.<key>`、`kitctx.py env`（`KIT_USER_NAME` / `KIT_USER_EMAIL` / `KIT_USER_TODO_OWNER` / `KIT_USER_TODO_CONTACT`）
- 用途：driver-dev 等技能的作者信息、`TODO(AUTHOR)` 占位与 `TODO(DEVICE-SPECIFIC)` 待确认项责任人优先取该配置；未配置时再回退 `git config` 探测并请用户确认，仍无则保留 `TODO(AUTHOR)` 占位

### 2. 配置不存在时

如果有命令执行能力，运行自动探测：

```bash
bash <本技能目录>/scripts/detect_env.sh            # 仅输出探测结果
bash <本技能目录>/scripts/detect_env.sh -w         # 写入 .embedded-kit.yaml
bash <本技能目录>/scripts/detect_env.sh -k /path/to/kernel -b /path/to/O
bash <本技能目录>/scripts/detect_env.sh -t         # 在开发板上运行
```

- 把探测结果展示给用户，提示人工核对 `soc`、`board` 两个字段（脚本只能推断 SoC 厂商系列）
- **明确请用户确认内核版本**：探测值作默认选项；Windows + SSH 远程场景须提示"探测到的可能是编译服务器内核，请确认目标板实际版本"。用户确认后写入 `kernel.version_confirmed: true`；未确认则不写该标记（driver-dev 写代码前会据此再次提问）
- 只有在用户同意后才写入文件（`-w`）

### 配置解析（YAML 子集）

- 有 PyYAML 时用 `yaml.safe_load`；没有时用 `kitctx.py` 内置的严格 YAML 子集解析器（嵌套映射、列表、行内列表/映射、引号、布尔、null、整数、注释）。
- 子集之外或不合法的写法（块标量 `|` / `>`、锚点/别名、标签、Tab 缩进、多行标量、重复键、未闭合引号等）会抛 `YamlSubsetError` 并给出所在行，`kitctx.py` 以退出码 2 报"配置错误"，不会静默丢弃或误解析。需要完整 YAML 支持时安装 PyYAML。
- 普通标量中的 `:` 只有后跟空格或位于行尾才是映射分隔符，所以 `- https://example.com/a`、`- 192.168.1.1:9000` 仍是字符串；`don't` 等含撇号的普通文本不会被当成引号开头。

没有命令执行能力（如网页端）时，**不要阻塞**，直接使用下面的默认假设。

用户环境为 Windows 工作机 + 远程编译服务器（源码经 Samba、编译经 SSH）时，不在本地跑探测脚本：
按 `shared/remote-execution.md` 的"首次引导"流程，经 SSH 在服务器上执行 `detect_env.sh -w`，
再人工补写 `build_host` 段（SSH 目标 + 路径映射），并把生成的顶层 `kit_root`（服务器路径）移入
`build_host.kit_root`，顶层改为本地套件路径或删除。无远程模式时按上述本机方式执行。

### 3. 默认假设（配置缺失时）

| 字段 | 默认值 | 影响 |
|---|---|---|
| arch | arm64 | 寄存器解读（ESR/FAR）、汇编分析 |
| kernel.version | 最近的 LTS（如 6.1/6.6），并提示确认；默认值**不视为已确认**（无 `version_confirmed: true`），driver-dev 写代码前仍须提问 | API 选择 |
| vendor_tree | 未知 | 不假设原厂私有接口存在 |
| toolchain.cross_compile | aarch64-linux-gnu- | 命令示例 |
| review.style | upstream | 审查标准 |
| output.language | zh-CN | 输出语言 |

**使用默认值时，必须在输出的"风险与假设"中逐条列出。**

### 4. 校验

由 `kitctx.py validate` 完成（只读探测，发现问题时提示但不中断）：

- `kernel.version` 与源码版本是否一致：优先读 `include/config/kernel.release`（含 `-rc`/LOCALVERSION），否则读 Makefile 的 `VERSION.PATCHLEVEL.SUBLEVEL` + `EXTRAVERSION`；**只对基础三段（VERSION.PATCHLEVEL.SUBLEVEL）不一致判 FAIL**，仅 `-rc1` / localversion 等后缀不同判 WARN（`--strict` 下不阻断）
- `vmlinux` 是否存在，以及是否带调试信息（ELF `.debug_info` 节）
- `.config` 中的架构与 `project.arch` 是否一致（映射含 arm64、arm、x86_64、x86、riscv、mips、powerpc/ppc；x86 配置为 64 位 `CONFIG_X86_64=y` 时对 `arch: x86` 判不一致）
- `card` 的调试配置里 `LOCKDEP` 以正确的 `CONFIG_LOCKDEP` 为准（不是仅 `CONFIG_PROVE_LOCKING`）；`detect_env.sh` 的 `detected.debug_configs` 同时输出 `LOCKDEP` 与 `PROVE_LOCKING`
- `cross_compile` 对应的 gcc 是否可执行
- 存在 `build_host` 时：加 `--check-ssh` 探测 `ssh <alias> true` 连通性，失败提示但不中断
- 远程模式下本地不存在的服务器路径标 SKIP（不误报 FAIL）

### 5. 输出上下文卡片

直接使用 `kitctx.py card` 的输出（一行上下文 + 一行 vmlinux/调试配置 + 一行假设项）：

```
[项目上下文] arm64 · RK3588 · Linux 6.1.75(原厂) · aarch64-linux-gnu- · Buildroot
  vmlinux ✅ 含调试信息 | 调试配置: KASAN✅ LOCKDEP❌ FTRACE✅ PSTORE✅
  假设项: 无
```

远程模式下 vmlinux/调试配置显示"在远程服务器（本地不校验）"，`validate --check-ssh` 可另行校验连通性。

## 各技能使用的字段

| 字段 | bug-analysis | driver-dev | optimize | review | bsp | patent | interview |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| arch | ● | ● | ● | ○ | ● | | |
| soc / board | ○ | ● | ● | | ● | ○ | |
| kernel.version | ● | ● | ● | ● | ● | | |
| vmlinux / modules_path | ● | | ○ | | | | |
| .config / detected.debug_configs | ● | ○ | ● | | ● | | |
| toolchain | ● | ● | ● | ○ | ● | | |
| build_system | | ○ | ● | | ● | | |
| rt_patch | ○ | ○ | ● | ○ | | | |
| review.* | | ○ | | ● | | | |
| patent.* | | | | | | ● | |
| interview.* | | | | | | | ● |

（● 必需 / ○ 有则更好）

**SoC 知识库**：`project.soc` 命中 `$KIT_ROOT/shared/soc/README.md` 别名表时，读对应 `shared/soc/<soc>.md`；`chip_docs.root` 指向本地芯片手册根目录（默认 `~/chip-docs`，存放 SoC 与外围器件手册），供 `elinux-devkit:datasheet-lookup` 子代理检索。

## 修改配置

用户说"切换到 5.10 内核"等时：

1. 展示变更前后的差异
2. 用户确认后再修改文件；切换内核版本经用户确认后同步更新 `kernel.version_confirmed: true`
3. 提醒受影响的内容，例如"驱动 API 会按 5.10 调整，之前生成的代码可能需要重新适配"

## 共享资源定位（KIT_ROOT）

1. 环境变量 `EL_KIT_ROOT`
2. 配置中的 `kit_root`
3. 本 SKILL.md 所在目录的上两级目录

以上定位的是**本地**套件根（读取 shared/ 模板等本地资源）。远程模式下经 SSH 执行脚本时，
脚本路径改用 `build_host.kit_root`（服务器上的部署路径），两者并存、互不覆盖，
详见 `shared/remote-execution.md`。
