# 并发问题模式库（审查用）

> 每个模式：触发条件 → 审查时怎么认出来 → 正确写法。锁的**选择**规则见 elinux-bug-analysis `lockdep.md` 第 3.3 节；本文聚焦**用法错误**。
> 审查 diff 时按"快速判定表"（checklist.md 末尾）先扫，命中后到这里确认触发条件是否成立。

## 1. 原子上下文睡眠

**触发**：硬中断/软中断处理函数、spinlock 临界区、preempt_disable 区间内调用可能睡眠的函数。

| 会睡眠的常见函数 | 原子上下文替代 |
|---|---|
| `mutex_lock` | 数据设计改为 spinlock 保护，或把工作移到线程化中断/workqueue |
| `kmalloc(GFP_KERNEL)` | `GFP_ATOMIC`（仅中断/锁内小分配），或预分配 |
| `msleep` / `schedule` | 不允许；重活移到进程上下文 |
| I2C/SPI 传输、regmap（慢总线）、`regulator_enable`、`clk_prepare` | 移到线程化中断或 work |
| `copy_*_user`（可能缺页） | 中断里只置标志，拷贝在 read/进程上下文做 |

**审查识别**：从每个 `spin_lock*` 入口追踪到 unlock，列出区间内全部调用；中断处理函数同样过一遍。注意**间接调用**——helper 函数内部睡眠同样违规。

## 2. 与中断共享数据未关中断

**触发**：进程上下文持 `spin_lock(&lock)` 期间，同一 CPU 的中断触发并尝试获取同一把锁 → 自死锁。

```c
/* 错误：中断处理函数也拿 priv->lock */
spin_lock(&priv->lock);
...
spin_unlock(&priv->lock);

/* 正确：进程侧关本地中断 */
unsigned long flags;
spin_lock_irqsave(&priv->lock, flags);
...
spin_unlock_irqrestore(&priv->lock, flags);
```

**审查识别**：对每把 spinlock 列出全部获取点及其上下文；只要有一个在中断里，进程侧必须 irqsave。线程化中断（可睡眠）与进程共享则用 mutex，不需要 irqsave。

**嵌套陷阱**：`spin_lock_irq` 无条件开中断，嵌套使用时外层状态被破坏——统一用 irqsave/irqrestore。

## 3. ABBA 锁序死锁

**触发**：两条路径以相反顺序获取同两把锁。

```
路径 A（sysfs store）:  mutex_lock(&priv->lock) → mutex_lock(&other->lock)
路径 B（中断线程）:     mutex_lock(&other->lock) → mutex_lock(&priv->lock)
```

**审查识别**：画出补丁涉及的所有锁的获取顺序图（含跨文件调用）；新引入的嵌套获取与既有顺序比对。修复手段：统一全局锁序，或合并锁，或把嵌套改为先释放再获取（注意释放窗口内的状态变化）。

**审查结论要求**：报死锁必须给出两条具体路径（文件:行号），给不出则降级。

## 4. 检查-then-使用竞态（解绑/热插拔 UAF）

**触发**：判断指针/标志后、使用前，另一路径释放了对象。典型：fops 中 `if (!priv) return;` 之后 priv 被 remove 释放。

```c
/* 错误：判断与使用之间无保护 */
if (priv->dead)
	return -ENODEV;
writel(val, priv->base);	/* 此刻可能已解绑 */

/* 正确：同一把锁内判断 + 使用 */
mutex_lock(&priv->lock);
if (priv->dead)
	ret = -ENODEV;
else
	writel(val, priv->base);
mutex_unlock(&priv->lock);
```

**审查识别**：所有 `dead`/`present`/`enabled` 标志的判断点，检查判断与后续硬件/内存访问是否在同一临界区。fops 生命周期完整模式见 elinux-driver-dev `userspace-interfaces.md` 第 3 节。

## 5. 无锁共享标志缺 READ_ONCE/WRITE_ONCE

**触发**：一个上下文写、另一个上下文读的标志变量，编译器可能撕裂/重排/缓存到寄存器（尤其 `while (!flag)` 循环）。

```c
/* 错误 */
while (!priv->done)
	cpu_relax();

/* 正确 */
while (!READ_ONCE(priv->done))
	cpu_relax();
```

**审查识别**：跨上下文（中断↔进程、work↔fops）读写的非原子变量；`volatile` 不是替代品（coding-style 禁止）。需要顺序保证时另加屏障或改用 completion/waitqueue。

## 6. 发布指针缺屏障

**触发**：先写对象内容，再写共享指针让别的上下文可见；无屏障时消费者可能看到指针却看到未初始化的内容（弱序架构 ARM 上真实存在）。

```c
/* 错误 */
priv->cfg = cfg;		/* cfg 内容可能还没对另一个 CPU 可见 */
priv->ready = true;

/* 正确：RCU 发布或显式屏障 */
rcu_assign_pointer(priv->cfg, cfg);
/* 消费侧 rcu_dereference + rcu_read_lock；释放用 kfree_rcu */
```

**审查识别**：跨 CPU 共享的"初始化后发布"指针；消费者是否配对使用 rcu_dereference；释放是否等待 grace period（kfree_rcu/synchronize_rcu），直接 kfree 即 Critical。

## 7. 异步执行体停止不彻底

| 错误 | 触发 | 正确 |
|---|---|---|
| `cancel_work_sync` 后 work 仍能重新排队 | 中断/其他路径在 cancel 之后又 schedule_work | 先切断重排来源（屏蔽中断/置 dead），再 cancel |
| `del_timer_sync` 后定时器被重新武装 | remove 与重启定时器的路径竞态 | `timer_shutdown_sync`（6.2+），或先置 dead 再 del |
| free_irq 之前释放中断要访问的资源 | devm 中断 + remove 手动释放（LIFO 错位） | 手动 free_irq 放 remove 最前，或中断也 devm 且资源获取顺序正确 |
| kthread 用标志退出但不等待 | `kthread_stop` 缺失，线程还在跑就释放其数据 | `kthread_stop()` 同步等待 |
| DMA 未停就释放缓冲 | remove/shutdown 路径 | 先 terminate_all/停硬件，再释放 |

**审查识别**：对每个异步执行体（irq/timer/work/kthread/DMA）问两个问题——①谁可能再次启动它？②停止调用是否在所有启动来源切断之后、资源释放之前？

## 8. RCU 与引用计数误用

| 错误 | 后果 | 正确 |
|---|---|---|
| rcu_dereference 的指针在 rcu_read_lock 外继续用 | grace period 后 UAF | 缩短临界区，或改 kref/get_device 持有 |
| 读侧临界区内睡眠（非 SRCU） | 调度告警/死锁 | 睡眠路径用 mutex 或 SRCU |
| kref_put 的 release 里再访问已释放对象 | UAF | release 只做最终释放 |
| get/put 不配对（错误路径漏 put） | 泄漏或提前释放 | 逐错误路径核对，见 error-path-patterns.md |

## 9. completion 与等待队列

| 错误 | 触发 | 正确 |
|---|---|---|
| `complete()` 先于 `wait_for_completion()` 且未 reinit | 第二次等待永久阻塞（completion 计数已耗尽） | 每次事务前 `reinit_completion()` |
| 中断里 `wake_up` 之前数据未写完 | 消费者读到半截数据 | 先写数据（必要时屏障），后 wake_up |
| `wait_event` 条件不含 dead/错误标志 | 解绑后永久睡眠 | 条件加 `|| priv->dead`，解绑时 wake_up |

## 10. per-CPU 与抢占

| 错误 | 触发 | 正确 |
|---|---|---|
| 可抢占上下文用 `smp_processor_id()` | 迁移后 CPU 号失效 | `get_cpu()`/`put_cpu()` 包住，或 per-cpu 访问自带保护 |
| `this_cpu_*` 用于需要原子性的读改写 | 抢占/中断打断 | `this_cpu_add_return` 等原子变体，或关抢占 |
| per-cpu 指针当普通共享指针发布 | 语义错误 | 明确每 CPU 语义，审查时确认访问模式 |

## 审查输出要求

- 并发类 Critical/Major 必须给出**两条交错路径**或**具体上下文**（哪个中断、哪个 fops、哪个 work），否则降级为 Suggestion 并写明待确认点
- 建议修复时说明锁序/上下文约束，不只贴代码
- 无法静态确认的竞态，给出复现手段：lockdep、KASAN、`DEBUG_ATOMIC_SLEEP`、解绑循环压力（driver-dev SKILL 第 7 步）