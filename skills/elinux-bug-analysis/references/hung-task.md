# hung task 与 workqueue lockup 解读

## 1. 检测机制

- `khungtaskd` 内核线程定期扫描处于 **D 状态（TASK_UNINTERRUPTIBLE）** 的任务，如果某个任务在 `hung_task_timeout_secs`（默认 120 秒）内**上下文切换次数没有变化**，就打印报告
- `TASK_KILLABLE` 也会被检测；`TASK_IDLE` 不会
- 默认最多报告 10 次（`kernel.hung_task_warnings`），之后不再打印
- hung task 说明**任务在等某样东西，而这样东西一直没来**。分析的核心是回答：**它在等什么？谁应该提供这样东西？提供者现在在干什么？**

## 2. 报告示例

```
INFO: task foo_app:412 blocked for more than 122 seconds.                   ◀ ① 任务名、PID、阻塞时长
      Tainted: G           O       6.1.75 #1
"echo 0 > /proc/sys/kernel/hung_task_timeout_secs" disables this message.
task:foo_app         state:D stack:0     pid:412   ppid:1      flags:0x00000004   ◀ ② D 状态
Call trace:
 __switch_to+0xe8/0x150
 __schedule+0x2e0/0x790
 schedule+0x5c/0xd0
 schedule_timeout+0x154/0x180
 wait_for_completion+0x84/0x14c                                             ◀ ③ 等待原语：在等 completion
 foo_xfer+0xb0/0x1f0 [foo_sensor]                                           ◀ ④ 第一个业务函数：谁在等
 foo_ioctl+0x98/0x2a0 [foo_sensor]
 __arm64_sys_ioctl+0xb0/0x100
 invoke_syscall+0x50/0x120
 el0_svc_common.constprop.0+0x48/0xf0
 do_el0_svc+0x24/0x30
 el0_svc+0x2c/0x84
 el0t_64_sync_handler+0xbc/0x140
 el0t_64_sync+0x18c/0x190                                                   ◀    用户态 ioctl 触发
```

开启 lockdep 时，报告之后通常还有：

```
Showing all locks held in the system:
1 lock held by khungtaskd/38:
 #0: ... (rcu_read_lock){....}-{1:2}, at: debug_show_all_locks+0x18/0x1b0
1 lock held by foo_app/412:
 #0: ffff000102c450a8 (&priv->hw_lock){+.+.}-{3:3}, at: foo_ioctl+0x5c/0x2a0 [foo_sensor]
```

**这个列表非常重要**：它直接告诉你哪个任务持有哪把锁，经常能一眼看出持有者和等待者。

## 3. 等待原语 → 查找"持有者 / 唤醒者"

在调用栈中找到 `schedule` 上方的第一个等待函数：

| 栈特征 | 等待对象 | 如何找到持有者或唤醒者 |
|---|---|---|
| `__mutex_lock` / `mutex_lock` | mutex | lockdep 的 "Showing all locks held"；crash 中查看 `struct mutex` 的 `owner`（低 3 位是标志位，需要清零） |
| `rwsem_down_read_slowpath` / `rwsem_down_write_slowpath` | rw_semaphore | 同上，查看 `owner` 字段 |
| `__down` / `down` / `down_timeout` | semaphore | 没有 owner 记录，查代码中谁负责 `up()` |
| `wait_for_completion` | completion | 查代码中谁调用 `complete()`：通常是中断处理函数、DMA 回调或另一个线程 |
| `__flush_work` / `flush_work` / `cancel_work_sync` / `flush_workqueue` / `drain_workqueue` | 等 work 执行完 | 看该 work 正在做什么：它是否也在 hung task 列表中？是否在等同一把锁？ |
| `synchronize_rcu` / `synchronize_srcu` / `rcu_barrier` | RCU 宽限期 | 查看是否同时有 RCU stall；是否在 RCU 读侧调用了它 |
| `io_schedule` / `folio_wait_bit*` / `wait_on_page_bit` / `blk_mq_get_tag` / `bit_wait_io` | 块设备 IO | 存储控制器（eMMC、NAND、SD、USB 存储）卡死或极慢 |
| `wait_event*` / `prepare_to_wait_event` | 条件等待 | 查代码中谁设置条件并 `wake_up` |
| `device_lock` / `__device_attach` / `device_release_driver_internal` | 设备 mutex | probe 与 remove、解绑与 sysfs 操作互相等待 |
| `kernfs_drain` / `kernfs_remove` / `__kernfs_remove` | sysfs 活跃引用 | 在 sysfs `store()` 中删除自身或父设备 |
| `_request_firmware` / `fw_load_sysfs_fallback` | 等用户态加载固件 | 启用了 `CONFIG_FW_LOADER_USER_HELPER` 回退，用户态无人响应（默认等待 60 秒） |
| `i2c_transfer` → 适配器驱动 → `wait_for_completion*` | I2C 控制器中断 | 总线卡死（SDA 被拉低）、中断没有到来、时钟被关闭 |
| `dpm_*` / `device_suspend` / `device_resume` | 系统休眠中某个设备的回调 | 开启 `CONFIG_DPM_WATCHDOG` 定位卡住的设备 |
| `cpus_read_lock` / `percpu_rwsem_*` | CPU 热插拔锁 | 是否有人持有热插拔锁并在等待别的东西 |
| `console_lock` | 控制台锁 | 控制台驱动卡死（串口硬件或驱动问题） |
| `msleep` | — | msleep 循环会产生上下文切换，**通常不会**触发 hung task；若出现，说明单次睡眠超过超时时间 |

## 4. 分析流程

1. **确定等待对象**（第 3 节）
2. **找到持有者或唤醒者**：
   - 锁：lockdep 列表、crash 中的 owner
   - completion / wait_event：读代码，找 `complete()` / `wake_up()` 的调用点
   - work：找到正在执行该 work 的 kworker 及其栈
3. **查看持有者或唤醒者的状态**：
   - 它也在 hung task 列表中 → **死锁**（画出等待环）
   - 它在 CPU 上运行（soft lockup、RCU stall 中出现）→ **持有者陷入死循环**
   - 它在等硬件（中断、DMA 完成）→ **硬件没有响应，或中断丢失**
   - 根本没有人会唤醒（代码路径缺失）→ **丢失唤醒**
4. **归类**，并对照第 6 节的常见模式

## 5. 获取更多信息

| 方法 | 用途 |
|---|---|
| `echo w > /proc/sysrq-trigger` | 打印所有 D 状态任务的调用栈 |
| `echo t > /proc/sysrq-trigger` | 打印所有任务（输出量很大） |
| `echo d > /proc/sysrq-trigger` | 打印所有持有的锁（需 lockdep） |
| `echo l > /proc/sysrq-trigger` | 打印所有 CPU 当前的调用栈 |
| `cat /proc/<pid>/stack` | 单个任务的内核栈 |
| `ps -eo pid,stat,wchan:32,comm \| awk '$2 ~ /D/'` | 列出所有 D 状态任务及其等待函数 |
| `sysctl kernel.hung_task_all_cpu_backtrace=1` | hung task 时同时打印所有 CPU 的栈 |
| `sysctl kernel.hung_task_timeout_secs=30` | 缩短超时，更快暴露问题 |
| `hung_task_panic=1` + kdump | panic 后用 crash 查看锁的持有者等完整现场 |
| `CONFIG_DETECT_HUNG_TASK_BLOCKER`（较新内核，约 6.14 起） | 直接打印阻塞该任务的锁持有者 |
| ftrace：`sched_switch`、`sched_wakeup`、`irq_handler_entry` | 观察唤醒是否发生、中断是否到来 |

## 6. 常见模式

### H1：completion 永远等不到

- **特征**：`wait_for_completion` 无超时，业务函数在等硬件完成
- **根因**：中断没有使能或没有触发（DTS 中断号、触发类型配置错误）；错误路径（超时、NACK、FIFO 溢出）中没有调用 `complete()`；`reinit_completion` 与 `complete` 之间存在竞态（在启动硬件之后才 reinit，导致前一次的 complete 被清掉）
- **验证**：`cat /proc/interrupts` 看中断计数是否增长；在中断处理函数和 `complete()` 处加 trace
- **修复**：改用 `wait_for_completion_timeout` 并处理超时（**返回 0 表示超时**）；在启动硬件**之前** `reinit_completion`；所有错误路径都要 complete 或设置错误标志

### H2：持锁 flush/cancel 自己需要的 work

- **特征**：A 任务在 `cancel_work_sync`/`flush_work` 中等待，kworker 在 `mutex_lock` 中等待，且持有者是 A
- **根因**：A 持有锁后等待 work，work 又需要这把锁
- **修复**：在锁外 cancel/flush；或者在 work 开头检查"正在停止"标志并直接返回

### H3：在 work 自身中 flush 自己

- **特征**：kworker 在 `__flush_work` 中等待，被等的就是它自己正在执行的 work，或者同一个单线程 workqueue 上排在它后面的 work
- **修复**：不要在 work 中同步等待同一个 workqueue 上的 work

### H4：ABBA 死锁（两个 mutex）

- **特征**：两个任务都在 `__mutex_lock` 中，lockdep 列表显示各自持有对方需要的锁
- **处理**：参考 lockdep.md 第 7 节

### H5：probe / remove / sysfs 与 device_lock 互锁

- **特征**：栈中出现 `device_release_driver_internal`、`__device_attach`、`kernfs_drain`
- **根因**：在 sysfs `store()` 中触发设备解绑或删除自身属性；在 probe 中同步等待另一个设备的 probe
- **修复**：把解绑操作放到 work 中异步执行；使用 `device_remove_file_self()`；不要在 probe 中同步等待其他设备，改为 `-EPROBE_DEFER` 或 device link

### H6：I2C/SPI 总线卡死

- **特征**：`i2c_transfer` 或 `spi_sync` 下方是适配器驱动的等待
- **根因**：从设备在传输中被复位导致 SDA 被拉低；控制器时钟被关闭；控制器出错后没有通知完成
- **修复**：适配器驱动使用超时并实现总线恢复（`i2c_bus_recovery_info`，通过 9 个时钟脉冲释放 SDA）；从设备驱动处理传输错误

### H7：存储 IO 卡死

- **特征**：大量任务卡在 `io_schedule`、`folio_wait_bit`，包括 `jbd2`、`kworker/u*:*+flush-*`
- **根因**：eMMC/SD/NAND 控制器卡死、命令超时没有处理、卡掉电；也可能只是存储极慢（廉价 SD 卡在大量写入时）
- **验证**：查看 mmc/块设备驱动是否有超时打印；`cat /sys/block/mmcblk0/stat` 看 in_flight 是否长期不变
- **修复**：属于存储驱动或硬件问题；如果只是慢，减少写入量或改用更好的存储，不要简单增大超时

### H8：等待固件加载

- **特征**：栈中有 `_request_firmware`、`fw_load_sysfs_fallback`
- **修复**：确认固件文件路径和名称；不需要用户态回退时关闭 `CONFIG_FW_LOADER_USER_HELPER`；在 probe 中使用 `request_firmware_nowait` 或 `firmware_request_nowarn`

### H9：休眠/唤醒流程中卡住

- **特征**：栈中有 `dpm_suspend`、`dpm_resume`、`device_suspend`
- **根因**：某个设备的 suspend/resume 回调在等已经休眠的父设备或总线；resume 中等待一个不会到来的中断
- **修复**：检查 suspend/resume 顺序和依赖（device link、`suspend_late`/`resume_early`/`noirq` 阶段）

## 7. workqueue lockup

### 7.1 报告示例

```
BUG: workqueue lockup - pool cpus=1 node=0 flags=0x0 nice=0 stuck for 35s!   ◀ ① 哪个 CPU 的 worker 池卡住
Showing busy workqueues and worker pools:
workqueue events: flags=0x0
  pwq 2: cpus=1 node=0 flags=0x0 nice=0 active=3/256 refcnt=4
    in-flight: 87:foo_poll_work [foo_sensor]                                 ◀ ② 正在执行的 work（嫌疑最大）
    pending: vmstat_shepherd, bar_work_fn                                    ◀ ③ 排队等待的 work
workqueue mm_percpu_wq: flags=0x8
  pwq 2: cpus=1 node=0 flags=0x0 nice=0 active=1/256 refcnt=2
    pending: vmstat_update
pool 2: cpus=1 node=0 flags=0x0 nice=0 hung=35s workers=3 idle: 23 156
```

### 7.2 解读

- workqueue lockup 表示**某个 per-CPU worker 池长时间没有进展**：正在执行的 work 不让出 CPU，后面的 work 都排不上
- `in-flight` 中的 work（PID:函数）**嫌疑最大**；用 `cat /proc/87/stack` 或 sysrq-l 查看它在做什么
- 常见原因：
  - work 中忙等硬件状态（`while (!(readl(...) & READY));` 没有超时、没有睡眠）
  - work 中长时间循环处理数据，没有 `cond_resched()`
  - 某个 CPU 上中断风暴，worker 一直得不到运行
  - 持有自旋锁时间过长
- 阈值：启动参数 `workqueue.watchdog_thresh=30`（秒）
- 6.5+ 可能看到 `workqueue: foo_poll_work hogged CPU for >10000us N times, consider switching to WQ_UNBOUND`，说明该 work 占用 CPU 过久

### 7.3 修复

- 轮询硬件使用 `readl_poll_timeout()`（可睡眠）或带超时的循环
- 长循环中加 `cond_resched()`
- CPU 密集型任务使用 `WQ_UNBOUND` 或 `WQ_CPU_INTENSIVE` 的 workqueue，或改用独立的内核线程
- 轮询改为中断驱动

## 8. 禁止事项

- 不要通过增大 `hung_task_timeout_secs` 或设为 0 来"解决"问题
- 不要把 `wait_for_completion` 简单改为 `_timeout` 却不处理超时（超时后继续使用未完成的数据）
- 不要把 `TASK_UNINTERRUPTIBLE` 改成 `TASK_INTERRUPTIBLE` 来掩盖卡住的事实；只有在等待确实应该可被信号打断时才使用 `_interruptible`/`_killable`，并处理返回值
