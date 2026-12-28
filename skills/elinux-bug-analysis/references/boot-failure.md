# 启动卡死与启动失败

## 1. 启动阶段与"最后一行日志"定位

**先确定卡在哪个阶段**。最后看到的输出决定了排查方向：

| 最后看到的输出 | 所处阶段 | 常见原因 | 首要动作 |
|---|---|---|---|
| 完全没有输出 | BootROM / SPL | 启动介质、启动引脚、DDR 初始化、串口引脚复用或波特率 | 确认波特率（RK 常为 1500000）；示波器看 TX；换启动介质 |
| SPL/TPL 有输出，U-Boot 没有 | SPL → ATF/OP-TEE → U-Boot | DDR 参数、ATF 加载地址、U-Boot 镜像损坏 | 查看 SPL 最后的打印 |
| `Starting kernel ...` 后没有任何输出 | 内核解压或早期初始化 | **最常见**，见第 2 节 | 开启 earlycon |
| `Booting Linux on physical CPU ...` 后不久停止 | `setup_arch`、DTB 解析、内存初始化 | DTB 错误、memory 节点错误、预留内存冲突 | 核对 DTB 与 `Machine model:` |
| `smp: Bringing up secondary CPUs ...` 后停止 | 次级 CPU 启动 | PSCI/ATF 问题、`enable-method` 错误 | `maxcpus=1` 或 `nosmp` 验证 |
| 某个驱动的打印之后停止 | initcall / 驱动 probe | probe 中等待硬件、访问未上电外设导致总线卡死 | `initcall_debug` |
| `clk: Disabling unused clocks` 附近停止 | late_initcall 关闭未使用时钟 | 某个在用的时钟没有被驱动声明，被关闭 | `clk_ignore_unused` 验证 |
| 启动后约 30 秒死机或某功能失效 | regulator 延迟清理（`regulator_init_complete_work`） | 某个在用的电源没有被声明或没有 `regulator-always-on` | 检查 DTS 中的 regulator 约束 |
| `Waiting for root device ...` | 挂载根文件系统 | 存储驱动未 probe、分区号或 PARTUUID 错误 | 见第 5 节 |
| `VFS: Unable to mount root fs` | 挂载根文件系统 | 见第 5 节 | — |
| `Run /sbin/init as init process` 后无输出 | 用户态 | init 卡住、控制台 tty 配置不对、getty 没起 | `init=/bin/sh` |
| `Kernel panic - not syncing: Attempted to kill init!` | 用户态 | init 崩溃，见第 6 节 | — |

## 2. "Starting kernel ..." 之后无输出

### 2.1 开启早期打印

内核 `console=` 对应的驱动在较晚阶段才注册，之前的崩溃看不到。**先开 earlycon**：

```
# ARM64：DTS 中 /chosen 有 stdout-path 时，直接写 earlycon 即可
earlycon console=ttyS2,1500000n8 keep_bootcon ignore_loglevel

# 显式指定（示例，地址以芯片手册和 DTS 为准）
earlycon=uart8250,mmio32,0xfeb50000        # RK3588 UART2
earlycon=ec_imx6q,0x02020000               # i.MX6 UART1
earlycon=ec_imx6q,0x30890000               # i.MX8M UART2
earlycon=pl011,0x09000000                  # PL011（QEMU virt）
```

- 需要 `CONFIG_SERIAL_EARLYCON` 和对应驱动的 earlycon 支持
- ARM32 也可以使用 `CONFIG_DEBUG_LL` + `CONFIG_EARLY_PRINTK` + 启动参数 `earlyprintk`（需要在配置中选对 `DEBUG_UART_PHYS/VIRT`）
- `keep_bootcon`：正式控制台注册后不关闭 earlycon，用于排查"控制台切换后就没输出"（通常是 `console=` 写错或串口驱动 probe 失败）

### 2.2 开了 earlycon 仍然没有输出

| 原因 | 检查方法 |
|---|---|
| 内核镜像、DTB、initramfs 加载地址重叠 | 在 U-Boot 中核对 `kernel_addr_r`、`fdt_addr_r`、`ramdisk_addr_r` 的间隔是否大于各文件大小；ARM64 `Image` 解压后很大，`Image.gz` 还需要 `kernel_comp_addr_r`/`kernel_comp_size` |
| 加载了错误的 DTB 或 DTB 损坏 | U-Boot 中 `fdt addr ${fdt_addr_r}; fdt print /chosen`、`fdt print /memory` |
| memory 节点错误 | DTS 中的内存大小或地址与实际不符；U-Boot `bdinfo` 对照 |
| ATF / OP-TEE 使用的内存没有在 DTS `reserved-memory` 中保留 | 内核覆盖了安全世界内存 → 异常或卡死；核对 ATF/OP-TEE 的内存布局 |
| 镜像格式错误 | U-Boot 报 `Bad Linux ARM64 Image magic!`；ARM32 zImage 用 `bootz`，ARM64 Image 用 `booti` |
| 内核配置中缺少 SoC 支持 | `CONFIG_ARCH_ROCKCHIP` / `CONFIG_ARCH_MXC` 等未开启；或 ARM32 多平台内核缺少对应的 machine |
| 页大小 / VA 配置与 ATF 或硬件不兼容 | 少见；对照原厂 defconfig |

### 2.3 用 U-Boot 读出内核日志缓冲区

内核在 earlycon 生效前或串口不可用时已经写入了 `__log_buf`。若复位后 DDR 内容保留（热复位），可以在 U-Boot 中直接读取：

```bash
# 1. 找到 __log_buf 的虚拟地址（同一次编译的 System.map）
grep -w __log_buf System.map
# 2. 换算物理地址
#    ARM64（建议加 nokaslr）：phys = __log_buf - _text + 内核镜像加载的物理地址
#    ARM32：               phys = __log_buf - PAGE_OFFSET + PHYS_OFFSET
# 3. 在 U-Boot 中按字节查看
=> md.b <phys> 0x4000
```

5.10 起 printk 环形缓冲区为结构化格式，但正文仍以可读文本形式保存在 `__log_buf` 中，可以直接看到日志片段。

## 3. 驱动初始化阶段卡住

### 3.1 initcall_debug

启动参数加 `initcall_debug ignore_loglevel`：

```
calling  foo_driver_init+0x0/0x1000 [foo_sensor] @ 1
initcall foo_driver_init+0x0/0x1000 [foo_sensor] returned 0 after 1234 usecs
calling  bar_init+0x0/0x30 @ 1                      ◀ 只有 calling 没有 returned → 卡在这里
```

- 最后一个"只有 calling、没有 returned"的 initcall 就是嫌疑对象
- 同时会打印每个驱动 probe 的耗时（5.x+ 的 `probe of xxx returned 0 after N usecs`），也可以用来排查启动慢
- 异步 probe（`PROBE_PREFER_ASYNCHRONOUS`）会让卡住点不在 initcall 本身，此时看最后的 probe 打印；调试时可用 `driver_async_probe=` 控制

### 3.2 常见原因

| 原因 | 特征 | 验证 |
|---|---|---|
| 访问未开时钟或未上电外设导致总线卡死 | 卡在某驱动 probe 的寄存器访问附近，没有任何报错 | 检查 probe 中 clk/regulator/reset/power-domain 是否先于寄存器访问；`clk_ignore_unused pd_ignore_unused` |
| probe 中无超时等待硬件 | 卡住但其他 CPU 仍正常（多核时可能还能看到其他打印） | sysrq-l 或 soft lockup 栈 |
| probe 同步等待另一个设备 | hung task 报告中出现 `__device_attach`、`wait_for_device_probe` | 见 hung-task.md H5 |
| 固件加载等待用户态 | 卡约 60 秒后继续 | 关闭 `CONFIG_FW_LOADER_USER_HELPER`，或把固件编进 initramfs |
| 中断风暴 | 某个驱动 request_irq 后系统停止响应 | 先在硬件层面清除中断状态，再注册中断；核对触发类型 |

### 3.3 deferred probe（不卡死，但设备不工作）

```bash
cat /sys/kernel/debug/devices_deferred     # 列出仍在 defer 的设备及原因（较新内核会打印等待的供应者）
dmesg | grep -i defer
```

| 原因 | 处理 |
|---|---|
| 依赖的供应者（clk、regulator、gpio、pinctrl、phy）驱动没编进内核或没加载 | 检查 `.config`；模块是否在 initramfs 中 |
| DTS 中引用错误（phandle 指向未使能的节点） | 检查被引用节点的 `status = "okay"` |
| fw_devlink 推断的依赖成环或过严 | 调试时尝试 `fw_devlink=permissive`；问题消失说明是依赖关系问题，应修正 DTS 而不是长期保留该参数 |
| 等待超时 | `deferred_probe_timeout=` 控制等待多久后放弃可选依赖 |

## 4. 时钟与电源的"延迟清理"陷阱

| 机制 | 时机 | 现象 | 验证参数 | 正确修复 |
|---|---|---|---|---|
| 关闭未使用的时钟 | late_initcall（`clk: Disabling unused clocks`） | 某外设或总线在此时停止工作，或整机卡死 | `clk_ignore_unused` | 使用该时钟的驱动正确 `clk_prepare_enable`；必须常开的时钟在 DTS 中用 `assigned-clocks` 或时钟驱动标记 `CLK_IS_CRITICAL` |
| 关闭未使用的电源域 | late_initcall | 同上 | `pd_ignore_unused` | 驱动正确使用 runtime PM / `dev_pm_domain_attach` |
| 关闭未使用的 regulator | 启动约 30 秒后 | 30 秒左右某功能失效或死机 | 临时在 DTS 中对可疑电源加 `regulator-always-on` | 消费者驱动正确 `regulator_enable`；确实常开的电源加 `regulator-always-on` |

**这些调试参数只用于确认原因，不能作为最终方案**。

## 5. 根文件系统挂载失败

### 5.1 典型日志

```
Waiting for root device /dev/mmcblk0p2...                                   ◀ 有 rootwait，一直等待
VFS: Cannot open root device "mmcblk0p2" or unknown-block(0,0): error -6
Please append a correct "root=" boot option; here are the available partitions:
                                                                            ◀ 列表为空：没有任何块设备
Kernel panic - not syncing: VFS: Unable to mount root fs on unknown-block(0,0)
```

### 5.2 对照表

| 日志 | 含义 | 处理 |
|---|---|---|
| `unknown-block(0,0)`，分区列表为空 | **存储驱动没有工作**（未编译、未 probe、在 initramfs 外的模块中） | 检查 mmc/ufs/nvme/usb 控制器驱动、PHY、时钟、regulator；看驱动 probe 是否报错 |
| 分区列表中有设备，但没有 `root=` 指定的那个 | 设备名或分区号不对（例如 eMMC 与 SD 卡编号互换） | 改用 `root=PARTUUID=...`；用列表中实际的名字 |
| `unknown-block(179,2)` 等非 0 设备号 | 设备存在，但无法挂载 | 文件系统驱动未编进内核（ext4/squashfs/ubifs），或文件系统损坏；指定 `rootfstype=` |
| 一直 `Waiting for root device` | 设备始终没有出现 | 同第一行；USB/SD 设备枚举慢时需要 `rootwait` 或 `rootdelay=` |
| `No filesystem could mount root, tried: ...` | 尝试的文件系统类型都失败 | 文件系统类型不支持或镜像损坏 |
| `Initramfs unpacking failed: ...` | initramfs 损坏或压缩格式不支持 | 检查 `CONFIG_RD_*` 压缩支持、加载地址是否被覆盖、U-Boot 中传入的大小是否正确 |
| UBI/UBIFS 相关错误 | NAND 分区、ECC 配置不一致 | 检查 `ubi.mtd=`、`root=ubi0:rootfs rootfstype=ubifs`，ECC 布局需与烧写工具一致 |

## 6. init 相关失败

### 6.1 找不到或无法执行 init

```
Run /sbin/init as init process
Starting init: /sbin/init exists but couldn't execute it (error -8)
...
Kernel panic - not syncing: No working init found.  Try passing init= option to kernel.
```

| 错误码 | 含义 | 常见原因 |
|---|---|---|
| `-2`（ENOENT） | 文件不存在 | init 本身不存在；**或者动态链接器不存在**（例如 `/lib/ld-linux-aarch64.so.1` 缺失、32/64 位不匹配） |
| `-8`（ENOEXEC） | 格式无法执行 | 架构不匹配（x86 程序、ARM32 程序在未开 `CONFIG_COMPAT` 的 ARM64 内核上）；脚本缺少 `#!` 行 |
| `-13`（EACCES） | 没有权限 | 文件没有执行权限；分区以 noexec 挂载 |

### 6.2 init 退出

```
Kernel panic - not syncing: Attempted to kill init! exitcode=0x0000000b
```

`exitcode` 的低 7 位是信号，次低字节是退出码：

| exitcode | 含义 | 常见原因 |
|---|---|---|
| `0x0000000b` | SIGSEGV | init 或其依赖库崩溃；库版本不匹配 |
| `0x00000004` | SIGILL | 用户态程序使用了 CPU 不支持的指令：`-march` 过高、硬浮点/软浮点 ABI 不匹配 |
| `0x00000007` | SIGBUS | 非对齐访问（ARMv5）、访问 mmap 文件越界 |
| `0x00000100` | `exit(1)` | init 脚本出错退出 |
| `0x00007f00` | `exit(127)` | 脚本中的命令不存在 |
| `0x00000009` | SIGKILL | 通常被 OOM 杀掉，往前查 OOM 日志 |

**绕过 init 排查**：`init=/bin/sh`（根文件系统）或 `rdinit=/bin/sh`（initramfs），能进入 shell 说明内核没问题，问题在 init 系统或用户态。

## 7. 用户态启动卡住

| 现象 | 方向 |
|---|---|
| systemd 卡在某个服务 | `systemd.log_level=debug systemd.log_target=console`；`systemd.unit=rescue.target` 进入救援模式；之后用 `systemd-analyze blame/critical-chain` |
| 有日志但没有登录提示 | 控制台 tty 名字与 getty 配置不一致（`ttyS2` vs `ttyFIQ0` vs `ttymxc0`） |
| 进入 emergency mode | 查看 `journalctl -xb`，常见是 fstab 中的分区不存在 |
| 启动很慢但能起来 | 属性能问题，转 elinux-code-optimize（W2）；数据用 `initcall_debug` + `scripts/bootgraph.pl`、`systemd-analyze` 采集 |

## 8. 常用启动参数汇总

| 参数 | 作用 |
|---|---|
| `earlycon` / `earlycon=<驱动>,<地址>` | 早期串口输出 |
| `keep_bootcon` | 保留早期控制台 |
| `ignore_loglevel` / `loglevel=8` | 输出全部日志 |
| `initcall_debug` | 打印每个 initcall 和 probe |
| `printk.time=1` | 带时间戳 |
| `log_buf_len=4M` | 增大日志缓冲区，避免启动日志被覆盖 |
| `nokaslr` | 关闭 KASLR，方便地址换算 |
| `maxcpus=1` / `nosmp` | 排除多核启动问题 |
| `clk_ignore_unused` / `pd_ignore_unused` | 排除时钟、电源域被关闭（仅调试） |
| `fw_devlink=permissive` | 排除 fw_devlink 依赖问题（仅调试） |
| `cpuidle.off=1` | 排除 CPU idle 问题 |
| `init=/bin/sh` / `rdinit=/bin/sh` | 绕过 init |
| `rootwait` / `rootdelay=N` | 等待根设备出现 |
| `panic=5` | panic 后 5 秒自动重启（量产常用；调试时设为 0 便于观察） |

## 9. 禁止事项

- 不要把 `clk_ignore_unused`、`pd_ignore_unused`、`fw_devlink=off/permissive` 作为量产修复
- 不要在不确认原因时盲目更换 DTB 或内核配置的多个选项（一次只改一处，才能定位）
- 不要用"加大 rootdelay"掩盖存储驱动 probe 失败