# 题库：内存（memory）

## ME1 GFP 标志（L1~L2，初级入口）

**题面**：probe 里分配缓冲用 GFP_KERNEL，中断处理里也用 GFP_KERNEL，行不行？各应该用什么？

| 级 | 追问 | 期望方向 |
|---|---|---|
| L1 | GFP_KERNEL 可能做什么？ | 直接回收、睡眠等待 |
| L2 | 中断里为什么不行？替代？ | 原子上下文不可睡眠；GFP_ATOMIC 或预分配 |
| L3 | GFP_ATOMIC 大量使用有什么问题？ | 消耗紧急预留、失败率高；设计上应预分配/池化 |

**答案要点**：上下文决定标志；GFP_ATOMIC 是应急不是设计；池化/预分配是正解。
**评分**：1=知道两个标志；2=上下文匹配；3=指出 ATOMIC 滥用问题；4=给出池化设计与失败处理策略。
**危险信号**："分配失败重试几次就好"。

## ME2 DMA 与 cache 一致性（L2，中级必考）

**题面**：ARM 板上，驱动把 kmalloc 缓冲的物理地址直接写给设备做 DMA 发送，设备发出去的数据偶尔是旧数据。原因？正确做法？

| 级 | 追问 | 期望方向 |
|---|---|---|
| L1 | CPU 和设备看内存的视角差异？ | CPU 经 cache，设备直读 RAM |
| L2 | 怎么修？ | DMA API：dma_map_single（streaming）或 dma_alloc_coherent；方向与同步点 |
| L3 | coherent vs streaming 怎么选？ | 长期共享用 coherent；一次性传输用 streaming+sync；手动 flush 易错且不可移植 |

**答案要点**：cache 未写回→设备读旧数据；dma_map_single(DMA_TO_DEVICE) 含 cache 维护；unmap/sync 时机；不能拿 virt_to_phys 直接给设备绕过 DMA API。
**评分**：1=知道 cache 问题；2=DMA API 正确；3=两种模式选型；4=讨论对齐、bounce buffer（SWIOTLB）、dma-buf 共享。
**危险信号**："手动 flush_cache_all 最保险"。

## ME3 内存压力判断（L2，中级）

**题面**：设备 MemFree 只剩 5MB，客户说内存泄漏要退货。你怎么判断是不是真有问题？

| 级 | 追问 | 期望方向 |
|---|---|---|
| L1 | MemFree 低等于内存不够吗？ | page cache 可回收；看 MemAvailable |
| L2 | 看哪些指标确认压力？ | MemAvailable、pswpin/out、direct reclaim、OOM 日志 |
| L3 | 怀疑内核泄漏怎么定位？ | slabinfo 趋势、kmemleak、page_owner；区分泄漏与正常增长 |

**答案要点**：先口径后结论；趋势数据；泄漏是 bug 走修复流程不是"优化"。
**评分**：1=知道 cache 可回收；2=压力指标齐全；3=泄漏定位方法；4=讨论 SUnreclaim 增长模式与 error-path 漏释放关联。
**危险信号**："MemFree 低就是泄漏"。

## ME4 缓冲生命周期与 OOM（L3，高级）

**题面**：视频驱动用 dma-buf 把采集缓冲共享给用户态显示。用户态进程被 OOM kill 后，采集侧偶尔崩溃。分析可能的根因链。

| 级 | 追问 | 期望方向 |
|---|---|---|
| L1 | dma-buf 的引用模型？ | fd 持有引用；进程退出 close fd 放引用 |
| L2 | 采集侧崩溃的可能机制？ | 驱动假设缓冲永远有效；释放时序竞态 |
| L3 | 怎么验证与修复？ | 引用计数审查；KASAN 复现；attach/detach 生命周期 |

**答案要点**：dma-buf 释放由最后引用决定；驱动不能假设用户态存活；崩溃日志定位 UAF 点。
**评分**：1=知道 dma-buf 共享；2=给出合理假设；3=验证手段（KASAN/复现步骤）；4=完整生命周期设计（fence、detach 回调、多设备 attach）。
**危险信号**："用户态死了内核缓冲自动安全"。