# RCU stall 解读

## 1. 检测机制

- RCU 宽限期（grace period）要求**每个 CPU 都经历一次静止状态**（quiescent state）：上下文切换、进入用户态、进入 idle，或在可抢占 RCU 中离开读侧临界区
- 如果某个 CPU 或某个任务在 `rcu_cpu_stall_timeout`（默认 21 秒）内一直没有报告静止状态，宽限期无法结束，就会打印 RCU stall
- 后果：`synchronize_rcu()` 的调用者被阻塞（引发 hung task）；`call_rcu()` 的回调无法执行，内存得不到释放（最终可能 OOM）

**RCU stall 的含义**：某个 CPU 长时间**没有调度**（关抢占、关中断、死循环），或者某个 RCU 读者长时间不退出，或者负责推进宽限期的内核线程得不到运行。

## 2. 报告类型

| 首行 | 含义 | 重点 |
|---|---|---|
| `rcu: INFO: rcu_preempt self-detected stall on CPU` | 卡住的 CPU 自己检测到 | **后面的调用栈就是卡住 CPU 的现场**，最有价值 |
| `rcu: INFO: rcu_preempt detected stalls on CPUs/tasks:` | 由其他 CPU 检测到 | 看 `detected by N` 和后续的 `Task dump for CPU` / `NMI backtrace for cpu` |
| `Tasks blocked on level-0 rcu_node (CPUs 0-3): P1234` | 可抢占 RCU 中有任务在读侧被阻塞或抢占 | 查看 P 后面的任务在做什么 |
| `rcu_preempt kthread starved for N jiffies!` | RCU 宽限期内核线程得不到 CPU | 实时任务霸占 CPU，或 CPU 无法被调度 |
| `rcu_preempt kthread timer wakeup didn't happen for N jiffies!` | RCU 线程的定时器没有触发 | 定时器、时钟源、idle 唤醒问题 |
| `detected expedited stalls on CPUs/tasks` | 加速宽限期（`synchronize_rcu_expedited`）超时 | 超时更短（Android 常配为 20ms），原因同普通 stall |

> `rcu_preempt` 用于可抢占内核（`CONFIG_PREEMPT`），`rcu_sched` 用于非抢占内核。

## 3. 报告示例（self-detected）

```
rcu: INFO: rcu_preempt self-detected stall on CPU                          ◀ ① 自己检测到
rcu:     1-....: (5249 ticks this GP) idle=8a4c/1/0x4000000000000002 softirq=10214/10214 fqs=2592   ◀ ② CPU 1 的状态
        (t=5250 jiffies g=34561 q=1423 ncpus=4)                            ◀ ③ 持续 5250 jiffies（HZ=250 时约 21 秒）
CPU: 1 PID: 87 Comm: kworker/1:1 Tainted: G           O       6.1.75 #1
Hardware name: Rockchip RK3588 EVB1 V10 Board (DT)
Workqueue: events foo_poll_work [foo_sensor]
pstate: 80400005 (Nzcv daif +PAN -UAO -TCO -DIT -SSBS BTYPE=--)            ◀ ④ daif 小写：中断开启
pc : foo_poll_work+0x5c/0xd0 [foo_sensor]                                  ◀ ⑤ 卡住的位置
lr : foo_poll_work+0x48/0xd0 [foo_sensor]                                  ◀    pc 与 lr 在同一函数内相邻 → 循环
...
Call trace:
 foo_poll_work+0x5c/0xd0 [foo_sensor]
 process_one_work+0x2a8/0x6c0
 worker_thread+0x80/0x500
 kthread+0x10c/0x110
 ret_from_fork+0x10/0x20
```

**演示结论**：`foo_poll_work` 持有 spin_lock（关抢占）轮询寄存器状态位，没有超时；硬件一直不置位，CPU 1 在关抢占状态下空转 21 秒。修复：去掉持锁轮询，改用 `readl_poll_timeout()` 并处理超时。

> 如果 pc 每次都在同一个函数的几个相邻偏移之间，是死循环的典型特征。多次报告（每隔一段时间会重复打印）中 pc 变化很大，则可能是"大量工作但没有让出 CPU"。

## 4. 字段解读

| 字段 | 含义 | 分析价值 |
|---|---|---|
| `1-....` | CPU 号，后面的标志位描述在线、热插拔等状态 | `.` 一般表示正常；细节见 `Documentation/RCU/stallwarn.rst` |
| `(N ticks this GP)` | 本次宽限期中该 CPU 经历了多少个时钟中断 | 与 t 接近 → 时钟中断正常，**中断是开的**，但 CPU 不调度 |
| `(N GPs behind)` | 该 CPU 落后了几个宽限期 | 较大时说明 CPU 很久没有处理 RCU |
| `idle=` | dynticks 计数与嵌套状态 | 格式随版本变化，一般不需要深究 |
| `softirq=A/B` | 宽限期开始时 / 当前的软中断计数 | **A == B 表示期间软中断完全没有执行**：CPU 一直关着软中断，或卡在中断上下文中 |
| `fqs=N` | 宽限期线程强制扫描的次数 | **远小于预期（甚至为 0）表示 RCU 线程自身没有运行**，看是否有 kthread starved |
| `t=` | stall 持续了多少 jiffies | 除以 HZ 得到秒数 |
| `g=` | 宽限期序号 | 多次报告中 g 不变表示同一个宽限期一直卡着 |
| `q=` | 等待中的回调数量 | 很大说明内存压力可能随之上升 |

较新内核（启用 `CONFIG_RCU_CPU_STALL_CPUTIME`，约 6.6 起）还会打印 hardirq、softirq、上下文切换次数，以及各类时间占比，能直接看出时间花在硬中断、软中断还是任务上。

## 5. 分析流程

1. **找到卡住的 CPU**：self-detected 直接给出；detected by 的报告中，看列出的 CPU 号
2. **获取卡住 CPU 的调用栈**：
   - self-detected：报告自带
   - detected by：看后续的 `NMI backtrace for cpu N` 或 `Task dump for CPU N`
   - **没有 NMI 的 ARM 平台**上，如果卡住的 CPU 关了中断，IPI 无法送达，可能拿不到它的栈 → 这本身就是"该 CPU 关中断卡死"的证据
3. **看 pstate / Flags**：中断是否开启
   - 中断开启 + ticks 正常 → 关抢占的死循环（持有 spin_lock、preempt_disable），或非抢占内核中的长循环
   - 中断关闭 → `spin_lock_irqsave` 中的死循环或死锁；通常也伴随 hard lockup
4. **检查同时出现的 soft lockup**：两者经常一起出现，soft lockup 的调用栈也能用来定位
5. **检查 Tasks blocked**：如果是任务而不是 CPU 被列出，查看该任务在读侧做什么
6. **检查 kthread starved**：查看有哪些实时任务（`SCHED_FIFO`/`SCHED_RR`）在 busy loop

## 6. 常见原因

| 原因 | 特征 | 修复方向 |
|---|---|---|
| 持有自旋锁或关抢占时忙等硬件 | pc 在驱动轮询循环中，`readl` 附近 | `readl_poll_timeout(_atomic)` 加超时；能睡眠时去掉自旋锁 |
| 自旋锁死锁（另一个 CPU 持有不放） | pc 在 `queued_spin_lock_slowpath` | 找到持有者 CPU 的栈（`softlockup_all_cpu_backtrace=1`），参考 lockdep.md |
| 非抢占内核中长循环 | 大量数据处理、遍历长链表 | 循环中加 `cond_resched()`（不能在持锁时调用） |
| **中断风暴** | 卡住的 CPU 栈在中断处理中；`/proc/interrupts` 某中断计数暴涨；softirq 计数不变 | 电平触发中断没有清除中断源；触发类型配置错误（应为电平却配成边沿或反之）；中断处理函数返回 `IRQ_HANDLED` 却没有处理 |
| **串口控制台日志洪泛** | 栈在 `console_unlock`、`serial8250_console_write`、`univ8250_console_write` 等 | 低波特率串口上大量 printk（尤其在中断中）；改用 `dev_*_ratelimited`、降低 `loglevel`、调高波特率 |
| 软中断处理过多 | 栈在 `__do_softirq`、`net_rx_action` | 网络收包风暴、tasklet 中长时间处理；考虑 NAPI 预算、线程化 |
| RCU 读侧睡眠或长时间持有 | `Tasks blocked on ...`，或 `suspicious RCU usage` | 不要在 `rcu_read_lock()` 中睡眠；缩短读侧临界区 |
| 实时任务霸占 CPU | `kthread starved`，有 `SCHED_FIFO` 任务长时间运行 | 实时任务必须让出 CPU；检查 `sched_rt_runtime_us` 是否被设为 -1 |
| **CPU idle 状态问题** | 卡住的 CPU 栈在 `cpuidle_enter_state`、`psci_cpu_suspend_enter`；`timer wakeup didn't happen` | 深度 idle 状态下本地定时器不能唤醒 CPU，且没有配置 timer broadcast；PSCI 固件问题。验证：`cpuidle.off=1` 或在 DTS 中去掉深度 idle 状态后是否消失 |
| 时钟源 / 定时器问题 | 定时器不触发、jiffies 不前进 | DTS 中 arch timer 频率错误、定时器中断配置错误 |
| 虚拟化或调试器暂停 | 宿主机抢占、JTAG 暂停 CPU | 不是内核问题；JTAG 调试时可以暂时提高超时 |

## 7. 相关参数

| 参数 | 作用 |
|---|---|
| `rcupdate.rcu_cpu_stall_timeout=N` | stall 超时（秒），默认值由 `CONFIG_RCU_CPU_STALL_TIMEOUT` 决定（通常为 21） |
| `rcupdate.rcu_exp_cpu_stall_timeout=N` | 加速宽限期的超时（毫秒） |
| `rcupdate.rcu_cpu_stall_suppress=1` | 关闭 stall 报告（**仅用于 JTAG 调试等特殊场景**） |
| `rcupdate.rcu_cpu_stall_ftrace_dump=1` | stall 时导出 ftrace 缓冲区 |
| `sysctl kernel.panic_on_rcu_stall=1` | stall 时 panic，配合 kdump 或 pstore 保存现场 |
| `softlockup_all_cpu_backtrace=1` | soft lockup 时打印所有 CPU 的栈，帮助找到锁持有者 |

## 8. 与 soft lockup 的关系

| 对比 | RCU stall | soft lockup |
|---|---|---|
| 默认阈值 | 21 秒 | 20 秒（`2 × watchdog_thresh`） |
| 检测内容 | 宽限期无法推进 | CPU 长时间没有调度 |
| 同时出现时 | 两者描述的通常是同一个问题 | 优先看 self-detected 或 soft lockup 中给出的调用栈 |
| 只有 RCU stall 没有 soft lockup | 可能是 RCU 读者被阻塞、RCU 线程饥饿，或 soft lockup 检测器未开启 | — |

参考 watchdog.md。

## 9. 禁止事项

- 不要通过增大 `rcu_cpu_stall_timeout` 或关闭 stall 报告来"解决"问题
- 不要在持有自旋锁时调用 `cond_resched()` 来"让 RCU 前进"（会触发 sleeping in atomic）
- 不要在中断处理函数中用 `mdelay` 等待硬件，这会直接导致 stall