# CPU 锁死与看门狗复位解读（soft lockup / hard lockup / 硬件看门狗）

## 1. 检测机制对比

| 检测器 | 原理 | 默认阈值 | 能发现 | 能拿到现场吗 |
|---|---|---|---|---|
| soft lockup | 每个 CPU 上的 hrtimer 检查 stopper 线程是否被调度过 | `2 × watchdog_thresh` = 20 秒 | CPU 长时间不调度（中断仍开启） | 能，hrtimer 中断直接打印本 CPU 栈 |
| hard lockup | 用 NMI（或其他 CPU）检查 hrtimer 中断是否在走 | `watchdog_thresh` = 10 秒 | CPU 长时间关中断 | 有真 NMI 时能；否则通常拿不到卡住 CPU 的栈 |
| RCU stall | 宽限期无法推进 | 21 秒 | 见 rcu-stall.md | 视情况 |
| hung task | D 状态任务超时 | 120 秒 | 见 hung-task.md | 能 |
| 硬件看门狗 | SoC 内部定时器，超时没人喂就复位 | 驱动或 DTS 配置 | **一切导致喂狗停止的情况**，包括总线卡死 | **默认不能**，需要 pretimeout 或 pstore |

### hard lockup 检测在 ARM 上的可用性

| 平台 | 情况 |
|---|---|
| x86 | perf NMI，默认可用 |
| ARM64，主线约 6.4 起 | perf 型检测器，需要 pseudo-NMI：`CONFIG_ARM64_PSEUDO_NMI` + 启动参数 `irqchip.gicv3_pseudo_nmi=1`（仅 GICv3+） |
| ARM64/ARM32，主线 6.7 起 | buddy 检测器 `CONFIG_HARDLOCKUP_DETECTOR_BUDDY`：由相邻 CPU 检查，**单核无效**，且没有 NMI 时拿不到被检测 CPU 的栈 |
| 更早的主线 ARM | **通常没有 hard lockup 检测**；原厂 BSP（尤其 Android）可能自带实现 |

**结论**：在大多数 ARM 嵌入式板上，"关中断死循环"不会产生任何日志，最终表现为**硬件看门狗复位**或**彻底死机**。

## 2. soft lockup

### 2.1 报告示例

```
watchdog: BUG: soft lockup - CPU#2 stuck for 23s! [foo_app:412]          ◀ ① 卡住的 CPU、时长、当前任务
Modules linked in: foo_sensor(O)
irq event stamp: 0
...
CPU: 2 PID: 412 Comm: foo_app Tainted: G           O    L  6.1.75 #1     ◀    L：已发生过 soft lockup
pstate: 20400005 (nzCv daif +PAN -UAO -TCO -DIT -SSBS BTYPE=--)          ◀ ② daif 小写：中断开启（否则 hrtimer 无法触发）
pc : foo_wait_ready+0x2c/0x60 [foo_sensor]                               ◀ ③ 卡住的位置
lr : foo_wait_ready+0x1c/0x60 [foo_sensor]                               ◀    pc/lr 在同一函数相邻偏移 → 循环
...
Call trace:
 foo_wait_ready+0x2c/0x60 [foo_sensor]
 foo_ioctl+0x120/0x2a0 [foo_sensor]                                      ◀    调用者持有 spin_lock 后调用了它
 __arm64_sys_ioctl+0xb0/0x100
 invoke_syscall+0x50/0x120
 ...
```

### 2.2 解读要点

- **soft lockup 的调用栈就是卡住 CPU 的现场**，可以直接定位
- 中断是开的（hrtimer 能触发），但 CPU 不调度：关抢占（持有 spinlock、`preempt_disable`）的长循环，或非抢占内核中的长循环
- pc 位置的典型含义：

| pc 所在 | 含义 | 下一步 |
|---|---|---|
| 驱动的轮询循环（`readl` 附近） | 等硬件状态位，没有超时 | `readl_poll_timeout`，去掉持锁轮询 |
| `queued_spin_lock_slowpath` / `do_raw_spin_lock` | **在等一把自旋锁** | 找持有者：`softlockup_all_cpu_backtrace=1`，看其他 CPU 在做什么 |
| `console_unlock` / `*_console_write` | 串口打印洪泛 | 限速打印，降低 loglevel |
| `__do_softirq` / `net_rx_action` | 软中断过载 | 网络收包风暴、tasklet 过重 |
| `smp_call_function_many_cond` / `csd_lock_wait` | 等其他 CPU 响应 IPI | 目标 CPU 关中断卡死，**真正的问题在目标 CPU** |
| 遍历链表的函数 | 链表成环（被破坏）或过长 | 链表损坏（KASAN、DEBUG_LIST）或缺 `cond_resched()` |
| `multi_cpu_stop` | stop_machine 期间某个 CPU 迟迟不到 | 看其他 CPU |

- 连续多次报告中 `stuck for` 递增且 pc 不变 → 死循环；pc 每次不同 → 长时间工作但不让出 CPU

## 3. hard lockup

### 3.1 报告示例

```
Watchdog detected hard LOCKUP on cpu 1                                    ◀ perf 型：由 NMI 在卡住的 CPU 上打印
...
pc : foo_irq_handler+0x88/0x120 [foo_sensor]
...
```

buddy 型（由相邻 CPU 打印）：

```
watchdog: CPU0: Watchdog detected hard LOCKUP on cpu 1
...
（如果没有 NMI，接下来可能只有 CPU0 自己的栈，没有 CPU1 的栈）
```

### 3.2 常见原因

| 原因 | 说明 |
|---|---|
| `spin_lock_irqsave` 死锁 | 两个 CPU 关中断互相等锁；或同一 CPU 中断中再次获取被打断代码持有的锁（缺少 irqsave） |
| 关中断后的死循环 | 关中断轮询硬件，硬件不响应 |
| 卡在中断处理函数中 | 中断处理函数中等待硬件或 `mdelay` 过长 |
| 中断风暴 | 处理完一个中断立刻来下一个，hrtimer 得不到运行 |
| **总线卡死** | CPU 对某个外设的读访问一直得不到应答，CPU 停在这条 load 指令上，NMI 也可能无法处理；最终只能靠硬件看门狗 |

## 4. 硬件看门狗复位（无日志的随机重启）

### 4.1 第一步：确认是看门狗复位

| 方法 | 说明 |
|---|---|
| `/sys/class/watchdog/watchdog0/bootstatus` | 含 `WDIOF_CARDRESET`（0x20）表示上次由看门狗复位（需驱动支持） |
| SoC 复位原因寄存器 | i.MX 的 `SRC_SRSR`（U-Boot 会打印 `Reset cause: WDOG`）、各家 SoC 的 reset status 寄存器；部分 BSP 在 `/proc` 或 sysfs 中导出 |
| PMIC 复位/上电原因 | 区分看门狗复位、掉电、过温、按键 |
| 现象 | 掉电重启通常伴随所有电源轨重新上电；看门狗复位通常更"干净" |

**不是看门狗复位**时（掉电、PMIC 保护、过温），重点转向硬件：电源纹波、负载瞬态、温度。

### 4.2 第二步：确定谁负责喂狗

| 喂狗方 | 停止喂狗的常见原因 |
|---|---|
| 内核驱动（打开 `CONFIG_WATCHDOG_HANDLE_BOOT_ENABLED` 或驱动内部定时器） | 内核整体卡死、所有 CPU 关中断、总线卡死 |
| systemd（`RuntimeWatchdogSec=`） | PID 1 卡在 D 状态、系统极度卡顿（无 swap 时内存耗尽前的抖动） |
| watchdog 守护进程 / 业务进程 | 进程被 OOM 杀掉、崩溃、被实时任务饿死、在 I/O 上阻塞 |
| U-Boot 阶段开启、内核未接管 | 内核启动时间超过看门狗超时；驱动没有加载或没有设置 `handle_boot_enabled` |

先确认这一点，就能区分"**用户态喂狗方出了问题**"和"**整个系统卡死**"。

### 4.3 第三步：想办法拿到现场

| 方法 | 配置 | 说明 |
|---|---|---|
| **pretimeout + panic** | `CONFIG_WATCHDOG_PRETIMEOUT_GOV_PANIC`；`echo panic > /sys/class/watchdog/watchdog0/pretimeout_governor`；设置 `pretimeout` | 复位前先触发中断并 panic，打印栈；需要看门狗硬件和驱动支持 pretimeout；所有 CPU 都关中断时无效 |
| pstore / ramoops | 见 boot-failure.md 与 log-taxonomy.md | **必须先验证看门狗复位后 DDR 内容能否保留**（部分 SoC 看门狗会复位 DDR 控制器或全芯片断电；SPL 初始化 DDR 时可能清内存） |
| 串口持续记录 | — | 最可靠，至少能看到复位前最后的输出 |
| 加大可观测性 | `softlockup_panic=1`、`hung_task_panic=1`、`panic_on_rcu_stall=1`、`panic=5` | 让软件检测器先于硬件看门狗动作（各检测器阈值要小于看门狗超时） |
| 心跳日志 | 业务进程或内核线程周期性打印时间戳 | 通过"心跳停止的时刻"判断卡死时间点 |
| JTAG / CoreSight | 卡死时用调试器暂停 CPU 读 PC；或读取其他核的 `EDPCSR`/`DBGPCSR` 采样寄存器 | **总线卡死时几乎是唯一的手段** |
| 互连超时 | 部分 SoC 的 NoC/AXI 支持超时与错误记录 | 让总线卡死变成可报告的总线错误（SError / 外部中止） |

### 4.4 验证 pstore 在看门狗复位下是否可用

```bash
# 1. 确认 ramoops 已注册
dmesg | grep -i ramoops
# 2. 主动触发 panic，panic 后由看门狗复位（或设置 panic=0 等看门狗）
echo c > /proc/sysrq-trigger
# 3. 重启后检查
mount -t pstore pstore /sys/fs/pstore 2>/dev/null; ls /sys/fs/pstore
```

看不到 `dmesg-ramoops-*`，说明该复位路径下 DDR 内容无法保留，pstore 方案不可用。

## 5. 相关参数

| 参数 | 作用 |
|---|---|
| `watchdog_thresh=N` | 检测阈值（秒），soft lockup 为其 2 倍 |
| `nowatchdog` / `nosoftlockup` | 关闭检测（**只用于排除检测器本身的问题**） |
| `softlockup_panic=1` / `kernel.softlockup_panic` | soft lockup 时 panic |
| `hardlockup_panic=1` / `kernel.hardlockup_panic` | hard lockup 时 panic |
| `softlockup_all_cpu_backtrace=1` | soft lockup 时打印所有 CPU 栈（找锁持有者） |
| `hardlockup_all_cpu_backtrace=1` | hard lockup 时打印所有 CPU 栈 |
| `kernel.watchdog_cpumask` | 限定检测的 CPU（隔离核场景） |
| `irqchip.gicv3_pseudo_nmi=1` | ARM64 启用 pseudo-NMI（需 `CONFIG_ARM64_PSEUDO_NMI`） |
| 硬件看门狗 `nowayout` | 打开后无法停止喂狗；调试时注意 |

## 6. "随机重启 / 死机"排查流程

1. 确认复位原因（4.1）：看门狗、掉电、PMIC 保护、软件主动重启（`reboot` 日志、`emergency_restart`）
2. 开启串口持续记录，配置 pstore，并**验证**其可用
3. 打开各软件检测器的 panic 开关，阈值小于硬件看门狗超时
4. 有日志后，按首个异常走对应文档
5. 仍然完全没有日志：
   - 怀疑关中断死锁、总线卡死、硬件问题
   - 尝试 pretimeout、JTAG
   - 交叉验证：最近改动了哪个驱动？禁用可疑驱动或外设后是否消失？`maxcpus=1` 后是否变化？降频、提高电压、降温后是否变化？
   - 换板交叉验证，区分个体硬件问题

## 7. 常见原因总表

| 现象 | 最可能的原因 |
|---|---|
| soft lockup，pc 在驱动轮询 | 持锁轮询硬件、无超时 |
| soft lockup，pc 在 spin_lock 慢路径 | 其他 CPU 持锁不放或死锁 |
| soft lockup，pc 在 `csd_lock_wait` | 目标 CPU 关中断卡死 |
| soft lockup，pc 在控制台写函数 | 打印洪泛 |
| hard lockup / 无日志看门狗复位 | 关中断死锁、中断处理函数卡死、中断风暴、总线卡死 |
| 只在 suspend/resume 时复位 | 访问已断电外设导致总线卡死；resume 时看门狗未恢复喂狗 |
| 启动早期（约固定时间）复位 | U-Boot 开启了看门狗，内核没有接管喂狗 |
| 高负载或高温时复位 | 电源、DDR 稳定性等硬件问题 |
| 用户态喂狗进程被杀后复位 | OOM，见 oom.md |

## 8. 禁止事项

- 不要用 `touch_softlockup_watchdog()`/`touch_nmi_watchdog()` 掩盖长循环（只有确实无法避免的合法长操作才可使用，例如打印大量调试信息）
- 不要关闭看门狗或调大超时来"解决"复位
- 不要在中断处理函数中喂狗来"保持系统存活"
