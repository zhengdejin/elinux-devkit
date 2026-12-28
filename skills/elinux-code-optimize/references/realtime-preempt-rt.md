# 实时性与 PREEMPT_RT

## 1. 先确认：是否真的需要 RT

| 需求 | 方案 |
|---|---|
| 平均延迟低、偶发尖峰可接受 | 普通内核 + irq-latency.md 手段即可 |
| **最坏延迟有硬上限**（电机控制、运动控制、硬实时采样） | PREEMPT_RT + 系统级配套 |
| 微秒级确定性 | RT 也不够 → 协处理器/FPGA/裸机核（异构方案，架构级） |

**RT 不是"更快的内核"**：吞吐通常略降，解决的是抢占性与最坏延迟。这是架构级决策（W2 G2），先列取舍让用户确认。

## 2. PREEMPT_RT 现状与获取

| 内核 | 状态 |
|---|---|
| ≥ 6.12 | RT 已合入主线（`CONFIG_PREEMPT_RT`，架构需 `ARCH_SUPPORTS_RT`：首批 x86/arm64/riscv，32 位 arm 在后续版本合入） |
| 5.x ~ 6.11 | 主线无完整 RT；用对应版本的 patch-<ver>-rt<N>（kernel.org/pub/linux/kernel/projects/rt/） |
| 原厂 BSP | 多数无 RT；评估移植成本或换内核基线（重大决策） |

配置要点：`CONFIG_PREEMPT_RT=y`；配套 `CONFIG_HIGH_RES_TIMERS=y`、`CONFIG_NO_HZ_FULL=y`（隔离核）。

## 3. RT 下的语义变化（驱动适配重点）

| 项 | 普通内核 | RT 内核 | 适配 |
|---|---|---|---|
| `spinlock_t` | 真自旋、关抢占 | **可睡眠锁**（rt_mutex） | 临界区内可睡眠，但**不能**用于真正原子上下文（硬中断入口、raw 段） |
| 硬中断处理 | 全部硬中断上下文 | 默认线程化（除少数标记 IRQF_NO_THREAD 的） | 硬中断里不能依赖"关中断即互斥"；用 raw_spinlock 保护 truly atomic 数据 |
| `local_irq_save` | 关硬中断 | 仅关抢占语义变化，不保护 against 线程化中断 | 与线程化中断共享的数据改用锁 |
| softirq | 中断上下文 | 线程化（ksoftirqd/专用线程） | 长软中断路径不再关抢占那么久，但优先级需管理 |
| `preempt_disable` | 关抢占 | 同 | 仍是延迟来源，审查长 preempt-off 段 |
| timer | 软中断定时 | hrtimer 线程化；低精度 timer wheel 仍在 softirq | 回调上下文变化，精度提升 |

**驱动审查要点**（交 elinux-code-review 时注明 RT 目标）：
- truly atomic 数据（NMI、早期启动、调度器内部）用 `raw_spinlock_t`
- 普通驱动数据用 `spinlock_t`/mutex 即可，RT 自动适配
- 不要在 RT 上依赖 `in_interrupt()` 判断上下文（coding-style 已禁止）

## 4. 系统级配套（缺一不可）

| 手段 | 配置/命令 | 作用 |
|---|---|---|
| 隔离核 | `isolcpus=<list> nohz_full=<list> rcu_nocbs=<list>` | RT 任务独占核，免 tick/RCU/负载均衡干扰 |
| 中断亲和 | 非关键 IRQ 全部绑到非隔离核 | 隔离核只收本任务需要的中断 |
| RT 优先级 | `chrt -f <prio>`；驱动线程 `sched_setscheduler` | 优先级链设计：IRQ 线程 > 关键任务 > 其他 |
| 锁内存 | `mlockall(MCL_CURRENT|MCL_FUTURE)` | 免缺页延迟 |
| RT throttling | `/proc/sys/kernel/sched_rt_runtime_us` | 默认 95% 防饿死；硬实时场景评估调整（风险：饿死系统任务） |
| 频率固定 | 隔离核 performance governor | 免调频延迟 |
| 禁深度 idle（隔离核） | cpuidle 限制 | 免退出延迟 |
| 应用预热 | 启动时跑一遍关键路径 | 免首次 cache/TLB/缺页尖峰 |

## 5. 验收方法

```bash
# 压力负载下长时间测（小时级）
stress-ng --cpu 4 --io 2 --vm 2 --timeout 3600 &
cyclictest -m -p 90 -i 1000 -a <隔离核> -t -l 3600000 -q > rt_cyclic.txt
# 硬件/固件延迟排查
hwlatdetect --duration=60 --threshold=10
```

| 验收项 | 标准 |
|---|---|
| cyclictest max | ≤ 目标上限（与用户确认，如 ≤50us）；**压力负载下、小时级** |
| hwlatdetect | 无超阈值峰值（有 → 固件问题，OS 层无解） |
| 功能回归 | 全功能测试；RT 语义变化可能暴露既有竞态（lockdep/KASAN 压力） |
| 吞吐代价 | 记录吞吐下降幅度，用户接受 |

## 6. 决策清单（G2 确认材料）

- [ ] 最坏延迟目标与验收口径已确认
- [ ] 内核基线支持 RT（≥6.12 或有可用 rt patch / 原厂支持）
- [ ] 驱动适配工作量评估（raw_spinlock 审查、中断模型）
- [ ] 隔离核/亲和性/优先级链设计
- [ ] 吞吐代价与功耗代价可接受
- [ ] 固件延迟（SMI/TF-A）已排查或可接受