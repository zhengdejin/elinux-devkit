---
name: bsp-bringup
description: 新板启动与板级移植（BSP bring-up）：BootROM/SPL/U-Boot/内核/rootfs 启动链路适配，板级 DTS 与 defconfig，Buildroot/Yocto 构建系统，新 SoC 板卡（如 RK3588、i.MX8、全志、TI）从零启动。当用户说"新板子起不来"、"适配XX板子"、"移植U-Boot/内核到新板"、"DDR初始化"、"做rootfs"、"启动链路检查"时使用。已有系统运行中出现的崩溃/死机转 elinux-bug-analysis；外设驱动开发转 elinux-driver-dev。
---

# BSP 新板启动与板级移植

## 四条原则

1. **分级推进，逐级确认**：BootROM → SPL → U-Boot → Kernel → rootfs，每一级看到预期现象并经用户确认后，才推进下一级（W5 关卡）。跳级排查会同时引入多个变量。
2. **硬件事实以手册/原理图为准**：DDR 参数、引脚复用、电源轨、时钟树、启动引脚都来自芯片手册与原理图。不确定的值标 `TODO` 并列入"待确认硬件项"，**不编造**。
3. **先参考板，后差异**：从 SoC 原厂参考板（EVB/DK）的 BSP 出发，逐项列出本板与参考板的差异（DDR 型号/容量、存储介质、串口、电源、外设），只改差异项。**DDR 不是可以直接改的普通差异项**：只要颗粒/容量/位宽/拓扑/PCB 任一不同，就必须用原厂工具按本板实际条件重新生成并上板验证（见 2.2）。
4. **故障与适配分流**：适配过程中出现的崩溃/Oops/卡死，生成交接卡转 elinux-bug-analysis（`boot-failure.md`）；分析结论回来后继续适配。不在 bring-up 流程里做深度故障分析。

## 第 0 步：确认输入

| 材料 | 必要性 | 缺失时的处理 |
|---|---|---|
| SoC 型号、参考板型号 | 必需 | 问清楚；决定 BSP 基线 |
| 原厂 BSP 版本（U-Boot/内核/构建系统） | 必需 | 从 el-project-context 或用户获取；无 BSP 时评估主线支持度 |
| 原理图（DDR、存储、串口、电源、启动引脚） | 必需 | 列出需要确认的连接关系；缺项标 TODO |
| DDR 颗粒型号（含 revision）/容量/位宽拓扑/颗粒数、PCB 走线与目标频率 | 必需（SPL 阶段） | 查颗粒手册；准备 SoC 原厂 DDR 配置/训练工具；缺项标 TODO，不用参考板参数猜 |
| 本板与参考板差异清单 | 强烈建议 | 主动逐项询问并成表 |
| 串口连接与波特率 | 必需 | 确认调试串口是哪个 UART、电平是否匹配 |

> **SoC 知识库**：项目配置 `project.soc` 或用户说出的芯片型号命中 `$KIT_ROOT/shared/soc/README.md` 的别名表（如 `ti-am62ax`、`ti-j722s`）时，第 1 步前先读对应 `shared/soc/<soc>.md`——里面已有该平台的启动链、Pinmux 域规则、TISCI 资源分区等踩坑清单。SoC 与外围器件（DDR 颗粒、PHY、PMIC、Codec 等）的 datasheet/TRM/spec 参数一律委派 `elinux-devkit:datasheet-lookup` 子代理检索，不整读手册 PDF（路径/章节线索见知识库文档）。

## 第 1 步：启动链路与各级职责

| 级 | 职责 | 本板适配点 | 成功标志 |
|---|---|---|---|
| BootROM | 按启动引脚/efuse 选介质，加载 SPL | 启动引脚拨码、介质烧录布局 | 串口出现 SPL 首条输出 |
| SPL/TPL | DDR 初始化、时钟、加载 U-Boot | DDR 参数、SPL 设备树、存储驱动 | U-Boot banner 出现 |
| U-Boot | 设备初始化、加载内核/DTB、bootargs | board 文件、defconfig、DT、环境变量 | `Starting kernel ...` |
| Kernel | 解压、start_kernel、驱动 probe、挂载根 | defconfig、板级 DTS、earlycon、存储/调节器驱动 | 内核日志到 `Run /init` / 挂载根 |
| rootfs | init、getty、应用 | Buildroot/Yocto 配置、tty 名、fstab | shell 登录提示 |

**先向用户输出这张表 + 本板差异清单，确认从哪一级开始**（全新板从 BootROM；已有 U-Boot 的板从 Kernel）。

## 第 2 步：各级适配清单

### 2.1 BootROM / 烧录

- 启动引脚/efuse 配置与目标介质一致（SD/eMMC/SPI NAND/USB 下载模式）
- 烧录布局：SPL 偏移、U-Boot 偏移由 SoC BootROM 规定（查手册，各 SoC 不同）
- 无串口输出时：先确认串口硬件（TX/RX 交叉、电平、波特率 115200 常见），再确认 BootROM 是否进入下载模式（USB 枚举）

### 2.2 SPL / DDR

- **默认路径：用 SoC 原厂 DDR 配置工具按本板实际条件重新生成并上板验证**。生成输入至少包括：颗粒型号与 revision、rank/位宽/颗粒数拓扑、PCB 走线与负载、目标 DDR 频率、温度范围；记录工具名称/版本、输入项、生成的配置/寄存器序列与输出文件。
- **只有同颗粒（含 revision）、同拓扑（rank/位宽/颗粒数）、同板型（PCB 与走线）且已有上板验证证据时，才可直接复用参考板参数**。容量/位宽/颗粒数/PCB/频率任一变化，都不得把参考板参数按新容量或位宽"改一改"来使用，也不得把这种改法列为生成路径或交付项；必须用原厂工具按本板实际条件重新生成并验证。
- SPL 设备树：DDR 控制器节点、时钟、串口（SPL 串口用于早期调试）
- `CONFIG_SPL_SERIAL`、`CONFIG_SPL_DRIVERS_MISC` 等按需开启
- DDR 训练失败现象：SPL 卡住/反复重启 → 转 bug-analysis；参数核对走本流程
- DDR 配置变更后的上板验证（缺一不可，证据留档）：
  1. **训练日志**：SPL/U-Boot 串口各训练阶段（read/write leveling、gate、DLL 等）结果无错误、覆盖率符合原厂工具预期；
  2. **内存测试**：`memtester` 或原厂内存测试工具跑 full 测试并多轮通过，记录轮次与耗时；
  3. **压力/温度/电压留量**：高低温（及可用时的电压拉偏）下重复冷启动 + 内存压力测试，长时间稳定性测试通过；量产前按批量抽检；
  4. 任一项失败：回到原厂工具重新生成或调整，不靠盲改时序、放松训练或碰运气过训练。
- **TODO 项**：DDR 时序参数无手册/原厂工具依据时全部标注，不用"看起来像"或"从参考板抄来再改"的值

### 2.3 U-Boot

- 从参考板 defconfig 派生：`configs/<soc>_<refboard>_defconfig` → 本板 defconfig
- board 目录：`board/<vendor>/<board>/`，MAINTAINERS 条目
- U-Boot DT：串口、存储（eMMC/SD/SPI）、电源（PMIC）、pinctrl；与内核 DTS 独立维护
- 环境变量：`bootcmd`（加载内核/DTB 的地址与介质）、`bootargs`（console=、root=、rootwait）
- `console=` 的 tty 名必须与内核 DTS 串口节点一致（`ttyS2`/`ttyFIQ0`/`ttymxc0` 等，SoC 相关）
- 验证命令：`mmc list`/`mmc dev`、`sf probe`、`printenv`、`bdinfo`

### 2.4 Kernel

- defconfig：`ARCH_<soc>`、SoC 支持、串口 console、存储控制器、调节器/时钟/pinctrl 驱动、根文件系统类型
- 板级 DTS（从参考板 dts 派生）：
  - `memory@...` 实际容量
  - `chosen`：`stdout-path`、`bootargs`
  - 串口节点 status okay + pinctrl
  - 存储节点（eMMC/SD 控制器 + 调节器 + 引脚）
  - 电源树：PMIC/regulator 节点、各轨电压与使能 GPIO
  - 启动必需外设先使能，其余 disabled 逐个开
- earlycon：`earlycon` 启动参数 + DTS `stdout-path`；早期无输出时先解决 earlycon
- DTB 加载地址与内核 `TEXT_OFFSET`/内存布局不冲突（查 SoC 内存映射）
- 内核段卡住 → 交接卡转 bug-analysis `boot-failure.md`（含最后日志、initcall_debug 输出）

### 2.5 rootfs（Buildroot / Yocto）

| 项 | Buildroot | Yocto |
|---|---|---|
| 配置入口 | `make <soc>_<refboard>_defconfig` 派生 | MACHINE=<board>，meta-<soc> BSP layer |
| 本板差异 | BR2_EXTERNAL 放板级补丁/配置 | 自建 meta-<board> layer |
| 内核/DTB | BR2_LINUX_KERNEL_CUSTOM_DTS_PATH | KERNEL_DEVICETREE |
| 根类型 | ext4/squashfs/ubifs/ initramfs | IMAGE_FSTYPES |
| 常见坑 | getty tty 名（BR2_TARGET_GENERIC_GETTY_PORT）、fstab 分区、模块未打包 | machine 配置串口 SERIAL_CONSOLES、镜像与烧录布局匹配 |

- 挂载根失败：`root=` 设备名（mmcblk0p2 vs mmcblk1p2 随探测顺序变）→ 用 PARTUUID/UUID；`rootwait` 必加
- 无登录提示：getty tty 名与 console 不一致（boot-failure.md 第 7 节有案例）

### 2.6 构建系统排错（Yocto / Buildroot / Kbuild）

排错先区分三类根因，再给清理/单包重编命令：

- **Host 工具污染**：`PATH` 混入宿主 gcc/pkg-config/python；Yocto 看 `bitbake -e` 的 `export` 值，Buildroot 看 `host-*` 是否命中系统库。
- **交叉编译 flags 缺失**：`--sysroot`、`CC`/`CFLAGS` 被包覆盖；Yocto 查 `do_configure` 日志与 `bbappend` 的 `EXTRA_OECONF`，Buildroot 查 `<pkg>.mk` 的 `*_CONF_OPTS`。
- **依赖顺序 / 死锁**：Kconfig `depends on` vs `select` 的循环；Yocto `bitbake -g` 看依赖环，Buildroot 看 `make graph-depends`。

| 构建系统 | 单包重编 | 注意点 |
|---|---|---|
| Yocto | `bitbake -c cleansstate <pkg> && bitbake <pkg>` | 最小侵入：优先 `.bbappend` / 自建 layer，不改原厂层；`OVERRIDES`、`SRC_URI` 补丁顺序决定 `do_patch` 冲突 |
| Buildroot | `make <pkg>-dirclean && make <pkg>` | 优先 `BR2_EXTERNAL` 外部树 + rootfs overlay + post-build 脚本，不直接改 `output/` |
| Kbuild | `make <obj> M=...` / `make clean` | `CONFIG_*` 依赖选错先 `make olddefconfig` 核对；链接错误查 `.lds` 与内存布局 |

工具链问题：glibc/musl 符号不兼容、sysroot 路径污染、32/64 位混合 → 先确认 `CROSS_COMPILE` 与 `--sysroot` 指向同一套工具链。

## 第 3 步：外设逐个点亮（启动到 shell 后）

顺序建议：电源/时钟/pinctrl 基础 → 存储 → 网络 → USB → 显示 → 其余。每个外设：

1. DTS 节点使能 + 引脚/电源/时钟核对
2. 驱动就绪确认（probe 日志、`/sys/bus/.../devices`）
3. 功能验证命令
4. 需要新驱动/驱动适配 → 交接卡转 elinux-driver-dev（W5 阶段 2）

## 第 4 步：交付物

> **落盘位置**：本步的报告、检查清单、差异清单等非代码文档统一写入 `eldk-output/reports/bsp-bringup/`（见 `shared/output-layout.md`）；DTS、defconfig 等实际代码按工程真实源码目录输出。

1. **启动链路检查清单**（第 1 步表 + 各级实际状态与证据日志）
2. **本板差异清单**（与参考板逐项对照，含 TODO 待确认硬件项；责任人/联系方式取自用户配置 `user.todo_owner` / `user.todo_contact`，未配置写 `TODO(OWNER)`）
3. **板级 DTS 与 defconfig**（完整文件或可应用补丁）
4. **构建与烧录命令**（Buildroot/Yocto 构建、烧录布局、串口命令）
5. **各级验证方法**（成功标志 + 失败时的下一步）
6. **DDR 配置生成与验证记录**（原厂工具/版本、输入、生成配置、训练日志、memtester/压力/温度留量结果）
7. **交接卡**（转 bug-analysis / driver-dev 时，按 handoff-card.md 格式）

## 关卡与禁止事项

- 每一级成功后向用户确认实际现象，再推进下一级（W5）
- 不要编造 DDR 参数、引脚号、寄存器值、烧录偏移
- 不要把"参考板 DDR 参数改容量/位宽"当作默认或优先方案；未经原厂工具重新生成并上板验证的参数不得交付
- 不要同时改多级（一次只推进一级的变量）
- 不要把运行中系统的崩溃当 bring-up 问题（转 bug-analysis）
- 不要跳过 earlycon 直接排查"内核无输出"
- 不要建议 `clk_ignore_unused`、关闭 lockdep 作为启动问题的解决方案
