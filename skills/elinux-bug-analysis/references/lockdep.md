# 锁与原子上下文问题解读（lockdep / sleeping in atomic / spinlock debug）

## 1. 相关配置

| 配置 | 作用 |
|---|---|
| `CONFIG_PROVE_LOCKING` | lockdep 核心：死锁、锁顺序、中断安全性验证（会自动选中 `DEBUG_LOCK_ALLOC` 等） |
| `CONFIG_DEBUG_ATOMIC_SLEEP` | 检测在原子上下文中调用可能睡眠的函数（`might_sleep()` 生效） |
| `CONFIG_DEBUG_SPINLOCK` | 检测未初始化、重复释放、递归获取的自旋锁 |
| `CONFIG_DEBUG_MUTEXES` | mutex 语义检查 |
| `CONFIG_PROVE_RCU` | 检测 RCU 使用错误（`suspicious RCU usage`） |
| `CONFIG_PROVE_RAW_LOCK_NESTING` | 检测 raw_spinlock 中嵌套 spinlock_t（为 PREEMPT_RT 做准备） |
| `CONFIG_LOCK_STAT` | 锁竞争统计（`/proc/lock_stat`） |

**lockdep 每次启动只报告一次**：第一次报告后会打印 `turning off the locking correctness validator` 并关闭自己。之后的锁问题不会再报告，所以必须先修复第一个。

**lockdep 报告的是"潜在"死锁**：即使测试中从未真正卡死，它报告的锁顺序问题也是真实存在的，需要修复。

## 2. 循环依赖（ABBA）

### 2.1 报告示例

```
======================================================
WARNING: possible circular locking dependency detected
6.1.75 #1 Tainted: G           O
------------------------------------------------------
foo_app/412 is trying to acquire lock:                                     ◀ ① 正在获取的锁（新锁）
ffff000102c450a8 (&priv->hw_lock){+.+.}-{3:3}, at: foo_ioctl+0x5c/0x2a0 [foo_sensor]

but task is already holding lock:                                          ◀ ② 已经持有的锁
ffff000102c45120 (&priv->buf_lock){+.+.}-{3:3}, at: foo_ioctl+0x40/0x2a0 [foo_sensor]

which lock already depends on the new lock.


the existing dependency chain (in reverse order) is:                       ◀ ③ 已记录的依赖链

-> #1 (&priv->buf_lock){+.+.}-{3:3}:                                      ◀    持有 hw_lock 时获取 buf_lock 的位置
       __mutex_lock+0xa0/0x840
       mutex_lock_nested+0x2c/0x40
       foo_work_fn+0x64/0x1a0 [foo_sensor]
       process_one_work+0x2a8/0x6c0
       worker_thread+0x80/0x500
       kthread+0x10c/0x110
       ret_from_fork+0x10/0x20

-> #0 (&priv->hw_lock){+.+.}-{3:3}:                                       ◀    本次获取（持有 buf_lock 时获取 hw_lock）
       __lock_acquire+0x1410/0x2190
       lock_acquire+0x1e4/0x2f0
       __mutex_lock+0xa0/0x840
       mutex_lock_nested+0x2c/0x40
       foo_ioctl+0x5c/0x2a0 [foo_sensor]
       __arm64_sys_ioctl+0xb0/0x100
       invoke_syscall+0x50/0x120
       ...

other info that might help us debug this:

 Possible unsafe locking scenario:                                         ◀ ④ 死锁场景图

       CPU0                    CPU1
       ----                    ----
  lock(&priv->buf_lock);
                               lock(&priv->hw_lock);
                               lock(&priv->buf_lock);
  lock(&priv->hw_lock);

 *** DEADLOCK ***

1 lock held by foo_app/412:                                                ◀ ⑤ 当前持有的锁
 #0: ffff000102c45120 (&priv->buf_lock){+.+.}-{3:3}, at: foo_ioctl+0x40/0x2a0 [foo_sensor]

stack backtrace:
...
```

### 2.2 阅读依赖链

- 依赖链按**逆序**打印。`-> #N` 条目的调用栈表示：**在持有 #(N−1) 那把锁时，获取了 #N 这把锁**的位置（第一次记录这条依赖时的现场）
- `#0` 是本次获取新锁的现场，当时持有的是"already holding"那把锁
- 链条较长时（#2、#3…），中间的锁也是环的一部分，每个条目都要看

示例中两条路径：
- ioctl：`buf_lock → hw_lock`
- work：`hw_lock → buf_lock`

两条路径并发执行就会死锁。

### 2.3 锁名称中的特殊形式

| 锁名 | 含义 | 常见问题 |
|---|---|---|
| `(work_completion)(&priv->work)` | work 的伪锁 | 持有某锁时 `flush_work`/`cancel_work_sync`，而 work 本身也需要该锁 |
| `(wq_completion)events` | workqueue 的伪锁 | 持有某锁时 `flush_workqueue`/`destroy_workqueue` |
| `&dev->mutex` | `device_lock` | probe/remove 中操作其他设备的绑定，或在 sysfs 回调中触发解绑 |
| `kn->active#N` | sysfs/kernfs 文件活跃引用 | 在 `store()` 中删除自身属性文件 |
| `cpu_hotplug_lock` | CPU 热插拔锁 | 持有驱动锁时注册 cpuhp 回调 |
| `console_owner` / `(console_sem)` | 控制台 | 在控制台驱动的锁内 printk |
| `&(&priv->lock)->rlock` | spinlock_t 内部的 raw 锁 | 就是 `priv->lock` |
| `rcu_read_lock` | RCU 读侧临界区 | 在 RCU 读侧睡眠 |

### 2.4 状态字符 `{+.+.}` 与 `-{3:3}`

大括号内 4 个字符依次对应：**硬中断（写）、硬中断（读）、软中断（写）、软中断（读）**。每个字符的含义：

| 字符 | 含义 |
|---|---|
| `.` | 在关中断状态下获取，且不在中断上下文中 |
| `-` | 在中断上下文中获取 |
| `+` | 在开中断状态下获取 |
| `?` | 在中断上下文中、且开中断状态下获取 |

示例 `{+.+.}`：在硬中断和软中断都开启时以写方式获取，是普通 mutex 的典型状态。

`-{X:Y}` 是等待类型（inner:outer），数值越大表示越允许睡眠：raw_spinlock < spinlock_t < mutex。具体数值随 `PROVE_RAW_LOCK_NESTING` 等配置变化，只需比较大小。

## 3. 中断安全性不一致

### 3.1 报告示例

```
================================
WARNING: inconsistent lock state
6.1.75 #1 Tainted: G           O
--------------------------------
inconsistent {HARDIRQ-ON-W} -> {IN-HARDIRQ-W} usage.                       ◀ ① 先在开中断时用过，现在又在硬中断中用
swapper/0/0 [HC1[1]:SC0[0]:HE0:SE1] takes:                                 ◀ ② HC1：硬中断上下文
ffff000102c45140 (&priv->stat_lock){?.+.}-{2:2}, at: foo_irq_handler+0x30/0x120 [foo_sensor]
{HARDIRQ-ON-W} state was registered at:                                    ◀ ③ 之前在开中断状态下获取的位置
  lock_acquire+0x1e4/0x2f0
  _raw_spin_lock+0x54/0x70
  foo_read_stats+0x28/0x90 [foo_sensor]                                    ◀    进程上下文中用了 spin_lock
  ...
irq event stamp: 123456
...
other info that might help us debug this:
 Possible unsafe locking scenario:

       CPU0
       ----
  lock(&priv->stat_lock);
  <Interrupt>
    lock(&priv->stat_lock);

 *** DEADLOCK ***
```

`[HC1[1]:SC0[0]:HE0:SE1]`：HC = 硬中断嵌套层数，SC = 软中断嵌套层数，HE = 硬中断是否开启，SE = 软中断是否开启。

### 3.2 常见变体与修复

| 报告 | 含义 | 修复 |
|---|---|---|
| `{HARDIRQ-ON-W} -> {IN-HARDIRQ-W}` | 进程上下文用 `spin_lock`，硬中断中也用这把锁 | 进程上下文改为 `spin_lock_irqsave`（或 `spin_lock_irq`） |
| `{IN-HARDIRQ-W} -> {HARDIRQ-ON-W}` | 同上，检测顺序相反 | 同上 |
| `{SOFTIRQ-ON-W} -> {IN-SOFTIRQ-W}` | 进程上下文用 `spin_lock`，软中断（tasklet、timer、网络收包）中也用 | 进程上下文改为 `spin_lock_bh` |
| `HARDIRQ-safe -> HARDIRQ-unsafe lock order detected` | 中断安全的锁 A 内部获取了中断不安全的锁 B | 让 B 也在关中断下获取，或调整嵌套 |
| `possible irq lock inversion dependency detected` | 中断上下文与进程上下文间的锁顺序反转 | 统一锁顺序与中断屏蔽方式 |

### 3.3 锁选择对照

| 共享数据的双方 | 进程上下文中使用 | 另一方中使用 |
|---|---|---|
| 进程 ↔ 进程（可睡眠） | `mutex` | `mutex` |
| 进程 ↔ 进程（不可睡眠，临界区极短） | `spin_lock` | `spin_lock` |
| 进程 ↔ 软中断 / tasklet / timer_list | `spin_lock_bh` | `spin_lock` |
| 进程 ↔ 硬中断 | `spin_lock_irqsave` | `spin_lock`（硬中断处理函数中） |
| 进程 ↔ 线程化中断 | `mutex` 可用 | `mutex` |
| 不确定调用者上下文 | `spin_lock_irqsave` | `spin_lock_irqsave` |

## 4. 递归获取

```
WARNING: possible recursive locking detected
foo_app/412 is trying to acquire lock:
ffff000102c46200 (&ch->lock){+.+.}-{3:3}, at: foo_link_channels+0x50/0x110
but task is already holding lock:
ffff000102c46100 (&ch->lock){+.+.}-{3:3}, at: foo_link_channels+0x38/0x110
```

**先看两个地址是否相同**：

| 情况 | 结论 | 处理 |
|---|---|---|
| 地址相同 | 真正的自死锁 | 修复调用路径，不要重复获取 |
| 地址不同，同一个锁类（例如同一个结构体的两个实例） | lockdep 无法区分实例，可能是误报 | 确认存在固定的获取顺序（如按地址或 ID 排序），然后用 `mutex_lock_nested(&b->lock, SINGLE_DEPTH_NESTING)` / `spin_lock_nested` 标注 |
| 不同用途的锁共用一个 key（在公共初始化函数中初始化） | 锁类被错误合并 | 用 `lockdep_set_class()` 区分，或动态分配 key（`lockdep_register_key`） |

> **只有在确认获取顺序确实安全后才能加 `_nested` 标注**。加标注只是让 lockdep 闭嘴，不会修复真正的问题。

## 5. 原子上下文中睡眠

### 5.1 sleeping function called from invalid context

```
BUG: sleeping function called from invalid context at kernel/locking/mutex.c:580   ◀ ① 触发检查的位置（might_sleep 所在函数）
in_atomic(): 1, irqs_disabled(): 0, non_block: 0, pid: 412, name: foo_app         ◀ ② 原子状态
preempt_count: 1, expected: 0                                                       ◀ ③ 抢占计数
RCU nest depth: 0, expected: 0
1 lock held by foo_app/412:
 #0: ffff000102c45140 (&priv->stat_lock){+.+.}-{2:2}, at: foo_update+0x24/0xc0     ◀ ④ 持有的自旋锁
Preemption disabled at:                                                             ◀ ⑤ 禁止抢占的位置
[<ffff80000123abcd>] foo_update+0x24/0xc0 [foo_sensor]
CPU: 1 PID: 412 Comm: foo_app Tainted: G           O       6.1.75 #1
Call trace:
 ...
 __might_resched+0x150/0x1a0
 __might_sleep+0x50/0x90
 __mutex_lock+0x5c/0x840
 mutex_lock_nested+0x2c/0x40
 regmap_lock_mutex+0x18/0x24                                                        ◀ regmap（I2C 总线）内部用 mutex
 regmap_write+0x40/0x80
 foo_update+0x5c/0xc0 [foo_sensor]                                                  ◀ ⑥ 在自旋锁内调用了 regmap_write
 ...
```

**解读 `in_atomic` 与 `irqs_disabled` 的组合：**

| in_atomic | irqs_disabled | 最可能的状态 |
|---|---|---|
| 1 | 0 | 持有 `spin_lock`（或 `spin_lock_bh`、`preempt_disable`） |
| 1 | 1 | 硬中断处理函数中，或持有 `spin_lock_irqsave` |
| 0 | 1 | `local_irq_disable()` 后调用 |
| 0 | 0，但 RCU nest depth > 0 | 在 `rcu_read_lock()` 中睡眠 |

`Preemption disabled at` 直接指出进入原子状态的位置（通常是获取自旋锁的那一行），**这是修复的关键线索**。

### 5.2 preempt_count 解码

`preempt_count` 和 `scheduling while atomic` 中的十六进制值按位解读：

| 位段 | 掩码 | 含义 |
|---|---|---|
| bit 0~7 | `0x000000ff` | 抢占禁止深度（每层自旋锁 +1） |
| bit 8~15 | `0x0000ff00` | 软中断：`0x100` = 正在处理软中断；`0x200` = `local_bh_disable` 一次 |
| bit 16~19 | `0x000f0000` | 硬中断嵌套深度 |
| bit 20~23 | `0x00f00000` | NMI |

例：`0x00010001` = 硬中断中并持有一把自旋锁；`0x00000201` = `spin_lock_bh` 后又持有一把自旋锁。

### 5.3 scheduling while atomic

```
BUG: scheduling while atomic: kworker/1:2/89/0x00000002
```

最后的十六进制值就是 preempt_count。与 5.1 节的区别：5.1 是"可能睡眠"的检查（`might_sleep`），这里是**真的发生了调度**，后果更严重（可能紧接着死锁或崩溃）。调用栈中 `schedule` 下面的函数就是在原子上下文中睡眠的调用者。

### 5.4 可能睡眠的函数（不能在原子上下文中调用）

| 类别 | 函数 |
|---|---|
| 锁 | `mutex_lock*`、`down*`、`down_read/write`、`rt_mutex_lock` |
| 延时 | `msleep`、`usleep_range`、`ssleep`、`schedule_timeout`（原子上下文只能用 `udelay`/`ndelay`/`mdelay`） |
| 内存 | `kmalloc(GFP_KERNEL)`、`vmalloc`、`kvmalloc`、`dma_alloc_coherent(GFP_KERNEL)`、`devm_kzalloc(GFP_KERNEL)` |
| 用户空间 | `copy_from_user`、`copy_to_user`、`get_user`、`put_user`（可能缺页） |
| 慢速总线 | `i2c_transfer`、`spi_sync`、I2C/SPI 后端的 `regmap_*`、`usb_control_msg`、SDIO 访问 |
| 等待 | `wait_event*`、`wait_for_completion*`、`flush_work`、`cancel_work_sync`、`del_timer_sync`（在定时器自身回调中不能调用）、`synchronize_rcu`、`synchronize_irq`、`free_irq`、`disable_irq`（会等待处理函数完成） |
| 时钟电源 | `clk_prepare`、`clk_prepare_enable`、`clk_set_rate`、`regulator_*`、`pm_runtime_get_sync`（未设置 irq_safe 时） |
| GPIO | `gpiod_*_cansleep`；I2C GPIO 扩展芯片上的 `gpiod_set_value` 也会报警告 |
| 其他 | `request_firmware`、`device_create`、`sysfs_create_*`、`kthread_stop` |

### 5.5 原子上下文清单

- 持有 spinlock / rwlock（非 PREEMPT_RT）
- 硬中断处理函数（`request_irq` 注册的上半部）
- 软中断、tasklet、`timer_list` 回调
- `hrtimer` 回调（除非使用 `HRTIMER_MODE_SOFT`，否则在硬中断上下文）
- `rcu_read_lock()` 读侧（非可抢占 RCU 时）
- `preempt_disable()`、`local_irq_disable()`、`local_bh_disable()`、`get_cpu()` 之后
- `kmap_atomic()` 之后

### 5.6 修复方向

| 问题 | 正确修复 |
|---|---|
| 硬中断中访问 I2C/SPI 设备 | 改用 `request_threaded_irq`（`IRQF_ONESHOT`），在线程函数中访问 |
| 自旋锁内调用 regmap（I2C 后端） | 把总线访问移到锁外；或者整体改用 mutex（如果没有中断上下文使用这把锁） |
| 自旋锁内 `kmalloc(GFP_KERNEL)` | 在加锁前分配；确实无法提前时用 `GFP_ATOMIC` 并处理失败 |
| 定时器回调中需要睡眠 | 改为在回调中 `schedule_work()`，或使用 `delayed_work` |
| 原子上下文中延时 | 短延时用 `udelay`；长延时说明设计有问题，应移到可睡眠上下文 |
| 中断中 `pm_runtime_get_sync` | `pm_runtime_irq_safe()`（会让父设备保持上电，需谨慎），或移到线程化中断 |

**错误修复**：把 `mutex` 简单替换成 `spinlock` 而保留锁内的睡眠调用；把 `GFP_KERNEL` 统一改为 `GFP_ATOMIC` 却不处理分配失败；用 `in_atomic()` 判断后走不同分支（`in_atomic()` 在非抢占内核中无法检测自旋锁）。

## 6. 自旋锁调试报告

| 日志 | 含义 | 常见原因 |
|---|---|---|
| `INFO: trying to register non-static key.` | lockdep 发现锁未初始化 | 动态分配的结构体中**忘记 `spin_lock_init`/`mutex_init`**；或在初始化之前就使用（例如中断先于初始化触发） |
| `BUG: spinlock bad magic on CPU#0` | 锁结构的魔数不对 | 未初始化，或锁所在内存被覆盖、已释放 |
| `BUG: spinlock recursion on CPU#0` | 同一 CPU 重复获取 | 持锁时调用的函数再次获取同一把锁；或中断中获取了进程上下文持有的锁（缺少 irqsave） |
| `BUG: spinlock already unlocked` | 重复释放 | 错误路径重复 unlock |
| `BUG: spinlock wrong owner` / `wrong CPU` | 由非持有者释放 | 在不同的上下文中加锁和解锁 |
| `BUG: spinlock lockup suspected`（旧内核） | 长时间获取不到 | 持有者死锁、持有者被抢占（不应发生）、锁内存被破坏；参考 watchdog.md 的 soft lockup |
| `BUG: Invalid wait context` | 在低等待类型的锁内获取了高等待类型的锁 | raw_spinlock 内获取 spinlock_t（PREEMPT_RT 下会出错），或自旋锁内获取 mutex |
| `WARNING: suspicious RCU usage` | RCU 指针访问没有在正确的保护下 | 缺少 `rcu_read_lock`，或 `rcu_dereference_protected` 条件不对 |
| `WARNING: bad unlock balance detected!` | 释放了没有持有的锁 | 错误路径 unlock 次数不对 |
| `WARNING: held lock freed!` | 释放了一块包含被持有锁的内存 | 持锁时 kfree 了锁所在对象 |
| `WARNING: lock held when returning to user space!` | 系统调用返回时仍持有锁 | ioctl 某条分支忘记解锁 |

## 7. ABBA 死锁的修复策略

按优先级：

1. **规定并记录全局锁顺序**：在结构体定义处注释"先 hw_lock，后 buf_lock"，所有路径遵守
2. **缩小临界区，避免嵌套**：先在一把锁下拷贝所需数据，释放后再获取另一把锁
3. **不要持锁调用外部子系统或回调**：持有驱动自己的锁调用 regmap、i2c、clk、回调函数、通知链，最容易引入跨子系统的锁顺序问题
4. **不要持锁 flush/cancel 需要同一把锁的 work**：先释放锁，或在 work 中用标志位提前退出
5. **合并锁**：两把锁总是一起使用时，合并为一把
6. **trylock + 回退**：只在确实无法确定顺序时使用，并保证不会活锁

## 8. 辅助手段

```c
lockdep_assert_held(&priv->lock);         /* 在要求调用者持锁的函数开头声明 */
lockdep_assert_irqs_disabled();
might_sleep();                            /* 在可能睡眠的函数开头声明，让错误尽早暴露 */
```

```bash
cat /proc/lockdep_stats                   # lockdep 状态，包括是否已关闭
cat /proc/lockdep                         # 所有锁类
cat /proc/lock_stat                       # 竞争统计（CONFIG_LOCK_STAT）
echo d > /proc/sysrq-trigger              # 打印所有持有的锁（需 lockdep）
```

## 9. 禁止事项

- 不要用 `lockdep_off()`、`__acquire`/`__release` 注解或 `_nested` 标注来"消除"真实的锁顺序问题
- 不要因为"测试中从未死锁"就忽略 lockdep 报告
- 不要用 `mdelay` 或重试循环来"绕开"死锁
