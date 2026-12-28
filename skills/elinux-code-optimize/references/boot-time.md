# 启动时间优化

## 1. 启动链路分段与测量口径

```
BootROM → SPL/TPL → U-Boot → 内核解压 → start_kernel/initcall → 用户态 init → shell/应用就绪
```

**先分段定位大头，再深入对应段。** 各段测量方法：

| 段 | 测量方法 | 口径说明 |
|---|---|---|
| BootROM + SPL | 串口最早输出时间戳 / 示波器 GPIO 翻转 | 通常固定，优化空间小（除非换启动介质） |
| U-Boot | 串口时间戳；`CONFIG_BOOTSTAGE`（记录各阶段耗时，`bootstage report`） | 从 SPL 交接 to U-Boot 到 `bootm`/`booti` |
| 内核解压 | `CONFIG_PRINTK_TIME` 下第一条内核日志前的间隙；解压算法对比 | 与镜像大小、算法、CPU 频率相关 |
| initcall/probe | `initcall_debug printk.time=1` + `scripts/bootgraph.pl` 或本技能脚本 | 每个 initcall 与 probe 的耗时 |
| 用户态 init | `systemd-analyze`（systemd）； BusyBox init 看各脚本时间戳 | 到 shell/getty/关键应用就绪 |

**目标口径必须与用户确认**："启动到 shell" ≠ "启动到应用出图"。报告"基线数据"表中写明口径。

## 2. 内核段：initcall 与 probe

### 2.1 采集与解析

```bash
# 启动参数（U-Boot bootargs）
initcall_debug printk.time=1 ignore_loglevel
# 启动后
dmesg > boot.log
# 内核自带可视化
${KDIR}/scripts/bootgraph.pl < boot.log > boot.svg
# 本技能脚本：Top N 耗时 + 时间间隙
python3 scripts/boot_time_analyze.py boot.log --top 20
```

日志特征：`calling  xxx+0x0/0x... @ 1`、`initcall xxx+0x0/0x... returned 0 after N usecs`、`probe of xxx returned 0 after N usecs`。

### 2.2 常见大头与对策

| 瓶颈 | 证据特征 | 对策 | 风险 |
|---|---|---|---|
| probe 中 msleep/长延时 | 单 probe 耗时 ≈ 延时值 | 查手册确认最短稳定时间；改 `readl_poll_timeout` 等状态而非死等 | 时序不足导致硬件初始化失败（必须实测） |
| 同步等待固件/外设就绪 | probe 耗时大且日志有 retry | 异步 probe；固件加载改 `request_firmware` 异步路径 | 依赖顺序 |
| 串行 probe 链 | bootgraph 中大量首尾相接的 probe | `PROBE_PREFER_ASYNCHRONOUS`（无依赖的驱动）；确认 fw_devlink 依赖已表达 | 隐式依赖被打破 → 用 device link 显式表达 |
| deferred probe 反复重试 | `devices_deferred` 有残留；probe 多次出现 | 修正供应者驱动/DT；`deferred_probe_timeout` 调整 | 掩盖真实依赖问题 |
| 串口 console 打印 | 大量日志时启动显著变慢（115200 下每行 ~1ms） | 量产 `quiet loglevel=3`；开发期保留 | 丢失调试信息（保留 pstore/ramoops） |
| 解压慢 | 解压段占比高 | LZ4（快）替代 gzip；减小镜像（CONFIG 裁剪） | 压缩率下降 → 存储读取时间增加，需整体测 |
| 内建驱动过多 | initcall 数量大 | 非启动必需驱动改模块，启动后加载 | 模块加载时机与 udev 配合 |

### 2.3 异步 probe 的正确用法

```c
static struct platform_driver foo_driver = {
	.driver = {
		.name = "foo",
		.of_match_table = foo_of_match,
		.probe_type = PROBE_PREFER_ASYNCHRONOUS,
	},
};
```

- 只用于**无隐式启动顺序依赖**的驱动；有依赖用 DT phandle（fw_devlink 自动建链）或 `device_link_add`
- 异步 probe 不改变"资源先就绪后可见"原则
- 验证：启动后 `cat /sys/kernel/debug/devices_deferred` 应为空；功能回归

## 3. 用户态段

| 瓶颈 | 测量 | 对策 |
|---|---|---|
| initramfs 解压/过大 | 内核日志 "Unpacking initramfs" 耗时 | 裁剪 initramfs 内容；只保留挂载根必需 |
| systemd 串行服务 | `systemd-analyze blame`、`systemd-analyze critical-chain` | 解除不必要的 After/Requires；socket 激活；并行化 |
| udev settle 等待 | `systemd-analyze blame` 中 systemd-udev-settle | 删除 settle 依赖（多数服务不需要） |
| 文件系统检查/挂载 | critical-chain 中 mount/fsck | 只读根 + overlay；ext4 关 journal（按需评估可靠性）；f2fs 针对 flash |
| getty/登录服务 | blame | 产品形态去掉多余 getty；直接启动应用 |
| 应用自身初始化 | 应用日志时间戳 | 懒加载、预链接、减少启动时 I/O |

BusyBox init：在 `/etc/init.d/rcS` 各步骤间打时间戳（`date +%s.%N` 或串口标记），定位后再优化。

## 4. U-Boot 段

| 瓶颈 | 对策 |
|---|---|
| bootdelay 等待 | `bootdelay=0`（保留按键中断 autoboot 能力） |
| 网络 autoload/DHCP | `autoload=no`；不需要网络启动时关掉 |
| USB/存储扫描 | 只扫描启动介质；`CONFIG_USB_STORAGE` 按需 |
| 镜像加载慢 | 启动介质换更快接口（eMMC HS400 vs SD）；镜像放连续区域 |
| 校验开销 | 安全启动要求不能关；评估哈希算法硬件加速 |

## 5. 测量命令汇总（第 2 步"测量方案"直接引用）

```bash
# 1) 启动参数
initcall_debug printk.time=1 ignore_loglevel
# 2) 启动后采集
dmesg > boot.log
cat /sys/kernel/debug/devices_deferred > deferred.txt
# 3) 用户态（systemd）
systemd-analyze > systemd_summary.txt
systemd-analyze blame > systemd_blame.txt
systemd-analyze critical-chain > systemd_chain.txt
# 4) 重复 ≥10 次冷启动，记录每次 boot→shell 总时间（串口时间戳）
```

回传：boot.log、deferred.txt、systemd_*.txt（如适用）、10 次总时间表。

## 6. 常见误区

| 误区 | 事实 |
|---|---|
| 只看 initcall 总时间 | 用户态段可能才是大头；先分段 |
| 用热启动测启动时间 | 页缓存/频率状态不同；必须冷启动 |
| 关串口 console 后无法调试 | 保留 ramoops/pstore，崩溃日志可回读 |
| 异步 probe 万能 | 打破隐式依赖会引入启动竞态；先表达依赖 |
| 压缩算法越激进越好 | 解压快但镜像大 → 读取慢；测整体 |

## 7. 检查清单

- [ ] 口径与用户确认（到 shell / 到应用就绪）
- [ ] 分段数据齐全，大头段明确
- [ ] ≥10 次冷启动，报告 min/median/p95/max
- [ ] 每个方案有证据行号与估算依据
- [ ] 异步化改动确认依赖表达，devices_deferred 为空
- [ ] 时序类改动（去延时）有硬件手册依据 + 实测验证