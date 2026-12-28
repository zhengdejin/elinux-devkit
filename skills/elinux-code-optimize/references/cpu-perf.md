# CPU 性能与吞吐优化

## 1. 方法论：先分类，再找热点

| 瓶颈类型 | 特征 | 确认手段 |
|---|---|---|
| CPU 计算受限 | 用户态/内核态占用高，热点集中 | `perf top` / `perf record` |
| 锁竞争 | CPU 不高但吞吐上不去；自旋/mutex 热点 | `perf lock`、`perf record -e sched:sched_switch`、lockstat |
| I/O 等待 | iowait 高、任务 D 状态 | `iostat -x 1`、`pidstat -d 1`（转 io-throughput.md） |
| 频率受限 | 占用高但频率低 | `cpufreq` sysfs、`turbostat`（x86）/ 平台频率计数器 |
| 调度/迁移 | 上下文切换/迁移频繁 | `perf stat -e context-switches,cpu-migrations`、`pidstat -w` |
| 内存带宽/cache | IPC 低、cache miss 高 | `perf stat -e cache-misses,cache-references`、`perf c2c` |

**不要跳过分类直接看热点函数**：锁竞争型瓶颈的"热点"在 spin 函数上，改算法无效。

## 2. 测量

```bash
# 系统级计数器（先跑这个，确定 IPC 与 miss 量级）
perf stat -a -e cycles,instructions,cache-misses,cache-references,context-switches,cpu-migrations -- sleep 10

# 热点采样（-g 带调用链；频率 99 避免与周期负载共振）
perf record -a -g -F 99 -- sleep 10
perf report --stdio --no-children > perf.report
python3 scripts/perf_report_parse.py perf.report --top 20

# 火焰图
perf script | stackcollapse-perf.pl | flamegraph.pl > flame.svg

# 锁竞争
perf lock record -- sleep 10 && perf lock report

# 函数耗时（怀疑某路径时）
trace-cmd record -p function_graph -g <function> -- sleep 5
```

回传：perf.report（或 perf.data）、perf stat 输出、负载描述。符号化需要 vmlinux/未 strip 二进制与 kallsyms。

## 3. 热点分类与对策

| 热点位置 | 典型原因 | 对策 | 级别 |
|---|---|---|---|
| 驱动数据路径的 memcpy | 多次拷贝 | 零拷贝（dma-buf/mmap/MSG_ZEROCOPY）；见 dma-and-memory.md | 架构级 |
| 每包/每帧 kmalloc | 分配器开销 | 预分配缓冲池、page_pool、kmem_cache | 代码级 |
| spinlock/mutex 自身 | 锁竞争 | 缩小临界区、per-instance/per-cpu 数据、无锁结构（谨慎，见 concurrency-pitfalls.md） | 代码/架构级 |
| 中断处理函数 | 硬中断重活 | 线程化/NAPI/批处理（irq-latency.md 第 5 节） | 架构级 |
| 校验/解析循环 | 算法复杂度 | 查表、SIMD（NEON）、减少重复解析 | 代码级 |
| printk/dev_dbg | 高频日志 | 降级/关闭/ratelimited；dyndbg 按需开 | 配置级 |
| 系统调用频繁 | 用户态↔内核态往返 | 批处理 ioctl、io_uring、mmap 共享环 | 架构级 |
| ksoftirqd | 软中断集中单核 | RPS/RFS、中断亲和性分散、 threaded NAPI | 配置级 |

## 4. 频率与调度（配置级手段）

| 手段 | 命令/配置 | 代价 |
|---|---|---|
| governor 固定 performance | `echo performance > /sys/devices/system/cpu/cpufreq/policy0/scaling_governor` | 功耗上升（power.md 权衡） |
| 中断亲和性 | `echo <mask> > /proc/irq/<n>/smp_affinity` | 不当设置造成单核过载 |
| 任务绑核 | `taskset`/`sched_setaffinity`；cgroup cpuset | 降低调度灵活性 |
| 隔离核 | `isolcpus=<list> nohz_full=<list> rcu_nocbs=<list>` | 隔离核不参与负载均衡，需手动绑任务 |
| RT 优先级 | `chrt -f 80 <cmd>` | 饿死普通任务；需配套 RT throttling 评估 |
| nohz | `nohz_full` 减少隔离核 tick 干扰 | 与隔离核配套 |

**配置级手段先测基线对比**：governor/亲和性改动收益经常是双刃剑，必须同负载实测。

## 5. cache 与数据布局

| 问题 | 确认 | 对策 |
|---|---|---|
| 伪共享 | `perf c2c` 显示 HITM 集中在同一 cacheline | 热字段 `____cacheline_aligned`；per-cpu 化 |
| 结构体过大 | pahole 看布局；冷字段挤占热 cacheline | 热/冷字段分离 |
| 访问模式跳跃 | cache-misses 高 + 遍历链表/大数组 | 数组化、预取、顺序访问 |
| DMA 缓冲不一致 | ARM 上 cache 维护开销大 | 一致性属性选择见 dma-and-memory.md |

## 6. 常见误区

| 误区 | 事实 |
|---|---|
| 热点函数 = 根因 | 锁竞争时热点在锁函数；先分类 |
| 采样一次下结论 | 多轮、多负载阶段采样 |
| 无符号 perf 报告硬猜 | 先解决符号化（vmlinux、kallsyms、未 strip） |
| 优化后只测吞吐 | 延迟/功耗/CPU 占用可能劣化；全指标对比 |
| 无锁化随手改 | 无锁结构正确性门槛高；必须 review + 压力测试 |

## 7. 检查清单

- [ ] 瓶颈类型已分类（计算/锁/IO/频率/调度/cache）
- [ ] perf 数据符号化完整
- [ ] 热点有调用链证据，区分 children/self
- [ ] 配置级改动有同负载基线对比
- [ ] 架构级改动过 G2；无锁/并发改动交 review
- [ ] 验证含吞吐、延迟、CPU 占用、功耗多指标