# 中断与调度延迟优化

## 1. 指标与口径

| 指标 | 含义 | 测量工具 |
|---|---|---|
| irqsoff | 关硬中断的最长连续时间 | ftrace `irqsoff` tracer |
| preemptoff | 关抢占的最长连续时间 | ftrace `preemptoff` tracer |
| irqs+preemptoff | 两者合计 | ftrace `preemptirqsoff` tracer |
| wakeup | 唤醒事件 → 目标任务实际运行的延迟 | ftrace `wakeup` tracer |
| wakeup_rt | 最高优先级 RT 任务的唤醒延迟 | ftrace `wakeup_rt` tracer |
| 周期性最坏延迟 | 定时唤醒的抖动上限 | `cyclictest`（看 **max**，不看 avg） |
| 硬件/固件引起的延迟 | SMI、TrustZone 调用等 | `hwlatdetect` |

**延迟类结论一律看最坏值与分布（p99/max），平均值没有意义。** 目标口径与用户确认：是"中断响应"还是"任务唤醒"还是"周期抖动"。

## 2. 测量

### 2.1 ftrace latency tracer

```bash
cd /sys/kernel/tracing          # 旧内核 /sys/kernel/debug/tracing
echo 0 > tracing_on
echo irqsoff > current_tracer   # 或 preemptoff / wakeup / wakeup_rt
echo 1 > tracing_on
# ... 运行目标负载 ...
echo 0 > tracing_on
cat trace > irqsoff.trace       # 含 "# latency: N us" 与临界区栈
# 复位峰值重新测
echo 0 > tracing_max_latency
```

或用 trace-cmd：

```bash
trace-cmd record -p irqsoff -l '*' -- sleep 10   # 按需调整
trace-cmd report > irqsoff.report
```

解析：`python3 scripts/ftrace_latency.py irqsoff.trace --top 10`（提取各峰值与临界区入口栈）。

### 2.2 cyclictest

```bash
cyclictest -m -p 90 -i 1000 -d 0 -l 100000 -q > cyclic.txt
# -m 锁内存  -p90 RT优先级  -i1ms 周期  绑核用 -a <cpu> -t
```

回传 cyclic.txt（含每线程 Min/Avg/Max）。**负载条件必须记录**：空载与压力负载（`stress-ng`、网络/存储满载）分别测。

### 2.3 需要的内核配置

`CONFIG_FTRACE`、`CONFIG_IRQSOFF_TRACER`、`CONFIG_PREEMPT_TRACER`、`CONFIG_SCHED_TRACER`、`CONFIG_HWLAT_TRACER`（hwlatdetect）。

## 3. 延迟来源分类与对策

| 来源 | 证据特征 | 对策 | 级别 |
|---|---|---|---|
| 长关中断临界区 | irqsoff 栈指向 `spin_lock_irqsave` 后的函数（串口 printk、cache flush、大段寄存器操作） | 缩小临界区；printk 移出锁外/用 deferrable 打印；分块处理 | 代码级 |
| 硬中断处理过重 | irqsoff/wakeup 栈在中断处理函数 | 线程化中断（`devm_request_threaded_irq` + IRQF_ONESHOT）；硬中断只确认+唤醒 | 架构级（G2） |
| 软中断风暴 | wakeup 延迟伴随 ksoftirqd 高占用 | 中断合并（coalescing）、NAPI 预算调整、RPS/RFS 分散 | 配置/代码级 |
| 内核不可抢占 | preemptoff 大段在内核路径；CONFIG_PREEMPT_NONE | CONFIG_PREEMPT（桌面/嵌入式通用）；极端实时 → PREEMPT_RT（见 realtime-preempt-rt.md） | 架构级（G2） |
| 串口 console 同步打印 | 栈含 uart/console 写；波特率低 | 量产 quiet；开发期 printk 缓冲化；避免关中断区内打印 | 配置级 |
| CPU 频率切换 | 延迟与负载突变相关；governor 采样窗口 | 延迟敏感核固定频率（performance）或加快采样；评估功耗代价 | 配置级 |
| CPU  idle 退出 | 空闲后首包延迟大 | 限制深度 idle（cpuidle  governor/`intel_idle.max_cstate` 类平台参数）；评估功耗 | 配置级 |
| 定时器粒度 | 周期性任务抖动 ≈ 1/HZ | HZ 调整（1000）；hrtimer；nohz_full 隔离核 | 配置级 |
| 固件/SMI | hwlatdetect 有峰值；OS 层无对应栈 | 与固件团队确认；BIOS/TF-A 设置；OS 无法消除 | 外部依赖 |
| 内存压力/回收 | 延迟伴随 kswapd/direct reclaim | 见 memory.md；mlock 关键任务 | 跨主题 |

## 4. 分析流程

1. 取 max latency 条目，读其**临界区入口栈**（trace 中 `# latency: N us` 后的栈）
2. 定位持锁/关中断路径的函数 → 对照源码确认区间内做了什么
3. 分类（第 3 节）→ 选对策；区分"偶发一次"与"周期性出现"（看 trace 中多次峰值的栈是否相同）
4. 代码级改动给出 diff；架构级改动列取舍等确认（G2）
5. 验证：同负载同方法重测，max/p99 对比，≥10 轮或 cyclictest ≥10 万周期

## 5. 线程化中断改造要点（架构级示例）

```c
ret = devm_request_threaded_irq(dev, irq,
				foo_irq_hard,	/* 快速确认+清中断源，返回 IRQ_WAKE_THREAD */
				foo_irq_thread,	/* 重活：I2C 读取、数据处理 */
				IRQF_ONESHOT, dev_name(dev), priv);
```

- 硬中断部分只做：读状态、清中断源、返回 `IRQ_WAKE_THREAD`；不做 I2C/SPI/内存分配
- `IRQF_ONESHOT` 保持中断屏蔽到线程处理完（电平中断必需）
- 线程优先级可调（`sched_setscheduler` RT），但需评估对其他 RT 任务的影响
- 共享中断时硬中断必须正确判断是否本设备（IRQ_NONE）
- 正确性审查交 elinux-code-review（并发模式库）

## 6. 常见误区

| 误区 | 事实 |
|---|---|
| cyclictest avg 达标即实时达标 | 看 max；一次超标即不达标 |
| 空载测延迟 | 必须带真实负载与压力场景 |
| 关中断区加 printk 调试 | printk 本身增加延迟，测量时移除 |
| PREEMPT_RT 万能 | 先消除长临界区与固件延迟；RT 解决的是抢占性，不是所有延迟 |
| 单次 trace 峰值下结论 | 多轮采集确认栈可复现 |

## 7. 检查清单

- [ ] 口径确认（irqsoff / wakeup / 周期抖动）
- [ ] 负载条件与内核配置记录在案
- [ ] max/p99 分布数据，≥10 轮
- [ ] 每个瓶颈有 trace 栈证据
- [ ] 架构级改动已过 G2 确认
- [ ] 验证方案同口径，含回归项