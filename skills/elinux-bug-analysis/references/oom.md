# OOM 与内存分配失败解读

## 1. 机制概要

| 现象 | 触发条件 | 后果 |
|---|---|---|
| OOM killer（全局） | 可睡眠的分配（含 `__GFP_DIRECT_RECLAIM`）在回收、compaction、重试之后仍然失败 | 按 `oom_score` 选择一个进程杀掉 |
| memcg OOM | cgroup 内存使用达到 `memory.max`（v2）/ `memory.limit_in_bytes`（v1） | 只在该 cgroup 内选进程杀掉，**不代表系统内存不足** |
| page allocation failure | 分配失败且不会触发 OOM：`GFP_ATOMIC`/`GFP_NOWAIT`、带 `__GFP_NORETRY`/`__GFP_NOWARN` 以外的失败、高阶分配（order > `PAGE_ALLOC_COSTLY_ORDER`=3）放弃重试 | 只打印警告，调用者拿到 NULL；调用者处理不当会接着 Oops |
| panic | `vm.panic_on_oom=1`，或没有可杀的进程 | `Kernel panic - not syncing: Out of memory and no killable processes...` / `System is deadlocked on memory` |

**分析 OOM 要回答三个问题：**
1. 谁触发的分配？要多大（order）、什么类型（gfp_mask）？
2. 内存被谁占了？用户进程、内核 slab、页缓存、驱动直接分配、CMA、预留内存？
3. 是突发峰值，还是长期泄漏？

## 2. OOM 报告结构

内核 6.1，arm64，右侧 `◀` 为解读：

```
foo_app invoked oom-killer: gfp_mask=0x140cca(GFP_HIGHUSER_MOVABLE|__GFP_COMP), order=0, oom_score_adj=0   ◀ ① 触发者、分配类型、阶数
CPU: 1 PID: 412 Comm: foo_app Tainted: G           O       6.1.75 #1
Call trace:                                                                 ◀ ② 触发分配的调用栈
 ...
 dump_header+0x4c/0x1f0
 oom_kill_process+0x23c/0x250
 out_of_memory+0x10c/0x3c0
 __alloc_pages_slowpath.constprop.0+0x8a8/0xc10
 __alloc_pages+0x2b4/0x330
 ...
 handle_mm_fault+0x1b8/0x2a0
 do_page_fault+0x1c4/0x4a0                                                  ◀    用户态缺页触发：用户进程在要内存
 ...
Mem-Info:                                                                   ◀ ③ 全局统计（单位：页）
active_anon:8934 inactive_anon:98765 isolated_anon:0
 active_file:212 inactive_file:187 isolated_file:0                          ◀    页缓存几乎被回收光
 unevictable:0 dirty:0 writeback:0
 slab_reclaimable:2034 slab_unreclaimable:61234                             ◀    不可回收 slab 约 240MB：可疑
 mapped:301 shmem:1203 pagetables:812
 sec_pagetables:0 bounce:0
 kernel_misc_reclaimable:0
 free:3012 free_pcp:42 free_cma:2950                                        ◀    剩余的 free 几乎都是 CMA
Node 0 active_anon:35736kB inactive_anon:395060kB ...                       ◀ ④ 同样的数据（单位：kB）
DMA free:12048kB boost:0kB min:5640kB low:7048kB high:8456kB reserved_highatomic:0KB
    active_anon:... present:1048576kB managed:987654kB mlocked:0kB ... free_cma:11800kB
lowmem_reserve[]: 0 0 0 0
DMA: 12*4kB (UMC) 8*8kB (UMC) 3*16kB (C) 2*32kB (C) ... 2*4096kB (C) = 12048kB   ◀ ⑤ buddy 空闲块分布及迁移类型
...
Unreclaimable slab info:                                                    ◀ ⑥ 不可回收 slab 超过用户内存时才打印
Name                      Used          Total
kmalloc-4k            214720KB     214720KB                                 ◀    嫌疑最大的 cache
...
Tasks state (memory values in pages):                                       ◀ ⑦ 进程表（单位：页）
[  pid  ]   uid  tgid total_vm      rss pgtables_bytes swapents oom_score_adj name
[    221]     0   221     3412      402    49152        0         -1000 watchdogd
[    412]     0   412   123456    98765   819200        0             0 foo_app
...
oom-kill:constraint=CONSTRAINT_NONE,nodemask=(null),cpuset=/,mems_allowed=0,global_oom,task_memcg=/,task=foo_app,pid=412,uid=0   ◀ ⑧ 全局 OOM
Out of memory: Killed process 412 (foo_app) total-vm:493824kB, anon-rss:395060kB, file-rss:0kB, shmem-rss:0kB, UID:0 pgtables:800kB oom_score_adj:0   ◀ ⑨ 被杀进程
```

**演示结论**：`foo_app` 是触发者也是被杀者，但它只占约 386MB；同时 `kmalloc-4k` 占了约 210MB 不可回收 slab，且剩余空闲内存几乎都是 CMA（普通分配不能用）。需要分别排查：`foo_app` 的用户态内存是否合理，以及谁在泄漏 4KB 的 kmalloc 对象（kmemleak）。

## 3. 字段解读

### 3.1 gfp_mask 与 order

- **以括号里的名字为准**，GFP 各位的数值在不同版本之间会变化
- 常见组合：

| 名称 | 含义 | 分析意义 |
|---|---|---|
| `GFP_HIGHUSER_MOVABLE` | 用户态缺页 | 用户进程在要内存 |
| `GFP_KERNEL` | 普通内核分配 | 看调用栈中是哪个驱动或子系统 |
| `GFP_KERNEL\|__GFP_COMP` + order ≥ 1 | 内核高阶分配 | 可能是碎片化，见 3.3 |
| `GFP_ATOMIC` / `GFP_NOWAIT` | 原子分配 | 不触发 OOM，只报 allocation failure |
| `GFP_NOFS` / `GFP_NOIO` | 文件系统 / 块层路径 | 回收能力受限，更容易失败 |

- `order=N` 表示申请 2^N 个连续页：order 0 = 4KB，order 4 = 64KB，order 10 = 4MB（4K 页）

### 3.2 zone 水位

`free / min / low / high`：
- `free < min`：真正紧张，普通分配无法进行
- `free` 明显大于 `high` 却仍然 OOM：**可用内存被约束**，例如空闲内存都在 CMA、都在其他 zone，或者是高阶分配找不到连续块

### 3.3 buddy 行

`12*4kB (UMC) 8*8kB (UMC) 3*16kB (C) ...` 表示每种大小的空闲块数量，括号内是迁移类型：

| 字母 | 迁移类型 |
|---|---|
| U | Unmovable |
| M | Movable |
| E | Reclaimable |
| H | HighAtomic |
| C | **CMA**（只能给可移动分配或 `cma_alloc` 使用） |
| I | Isolate |

**判断碎片化**：order ≥ 1 的分配失败，同时 4KB、8KB 块很多，而 ≥ 所需大小的块为 0（或只剩 C 类）→ 碎片化，不是总量不足。

### 3.4 进程表

- `rss` 单位为**页**；把所有进程 rss 相加，与总内存对比
- 用户进程合计远小于总内存 → **内存在内核里**（slab、驱动直接分配、dma-buf、vmalloc）
- `oom_score_adj = -1000` 的进程永远不会被杀

## 4. 定位内存去向

### 4.1 /proc/meminfo 关键项

| 项 | 含义 | 异常时的方向 |
|---|---|---|
| `MemTotal` | 内核可管理的内存（已扣除 DTS `reserved-memory`、no-map 区） | 比物理内存小很多 → 检查预留内存和 CMA 大小 |
| `AnonPages` | 用户进程匿名内存 | 用户态泄漏 |
| `Shmem` | tmpfs、共享内存 | `/tmp`、`/dev/shm`、`/run` 写入过多；部分 GPU 驱动的缓冲区 |
| `SUnreclaim` | 不可回收 slab | **内核/驱动泄漏最常见的体现** |
| `VmallocUsed` | vmalloc 使用量 | 结合 `/proc/vmallocinfo` 查看调用者 |
| `KernelStack` | 内核栈 | 线程数爆炸 |
| `PageTables` | 页表 | 进程数或映射过多 |
| `CmaTotal` / `CmaFree` | CMA | CmaFree 持续下降 → 驱动 `dma_alloc_coherent` / dma-buf 泄漏 |

**未统计内存**：驱动直接调用 `alloc_pages()`/`__get_free_pages()` 的内存不出现在上述任何一项中。用 `MemTotal − MemFree − (Active + Inactive + Unevictable) − Slab − KernelStack − PageTables − VmallocUsed − Percpu` 粗略估算，差值持续增长 → 怀疑驱动页级泄漏（用 page_owner）。

### 4.2 工具

| 工具 | 用法 | 用途 |
|---|---|---|
| slabtop / slabinfo | `slabtop -s c`、`cat /proc/slabinfo` | 找到增长的 cache |
| slub 分配者统计 | `slub_debug=U,kmalloc-4k` 后读 `/sys/kernel/debug/slab/kmalloc-4k/alloc_traces` | **直接按调用点统计分配次数** |
| kmemleak | `CONFIG_DEBUG_KMEMLEAK`；`echo scan > /sys/kernel/debug/kmemleak; cat /sys/kernel/debug/kmemleak` | 找到不再被引用的对象及其分配栈 |
| page_owner | `CONFIG_PAGE_OWNER` + `page_owner=on`；读 `/sys/kernel/debug/page_owner`，用 `tools/mm/page_owner_sort` 汇总 | 页级分配来源 |
| vmallocinfo | `cat /proc/vmallocinfo` | vmalloc/ioremap 调用者 |
| dma-buf | `cat /sys/kernel/debug/dma_buf/bufinfo` | 多媒体、GPU、摄像头缓冲区 |
| CMA | `/sys/kernel/debug/cma/*/`、`/sys/kernel/mm/cma/*/` | CMA 使用与分配失败次数 |
| 用户态 | `/proc/<pid>/smaps_rollup`、`pmap -x`、valgrind/heaptrack | 用户进程泄漏 |
| 趋势 | 定期记录 `/proc/meminfo`、`/proc/slabinfo` | 区分泄漏（单调增长）与峰值 |

## 5. page allocation failure

```
foo_sensor: page allocation failure: order:4, mode:0x40cc0(GFP_KERNEL|__GFP_COMP), nodemask=(null)
CPU: 0 PID: 245 Comm: kworker/0:3 Tainted: G           O       6.1.75 #1
Call trace:
 ...
 warn_alloc+0x104/0x174
 __alloc_pages_slowpath.constprop.0+0xa7c/0xc10
 __alloc_pages+0x2b4/0x330
 __kmalloc_large_node+0x...
 foo_alloc_frame+0x3c/0xa0 [foo_sensor]
 ...
Mem-Info:
...
Normal: 2310*4kB (UME) 845*8kB (UME) 120*16kB (UM) 3*32kB (U) 0*64kB 0*128kB ... = 18432kB
```

解读：申请 64KB 连续内存（order 4），总空闲约 18MB，但没有 ≥64KB 的空闲块 → **碎片化**。

| 情况 | 正确处理 |
|---|---|
| 驱动需要大块内存，但不要求物理连续 | `kvmalloc()`/`vmalloc()` |
| 需要物理连续用于 DMA | probe 时预分配并复用；使用 CMA（`dma_alloc_coherent`/`dma_alloc_pages`）；或支持 scatter-gather |
| 原子上下文中分配失败（网络收包等突发场景） | 处理失败（丢包、重试）；必要时适当调大 `vm.min_free_kbytes`；预分配缓冲池 |
| 失败后驱动接着 Oops | 驱动没有检查返回值，这是第二个 bug |
| 预期可能失败的尝试性分配 | 加 `__GFP_NOWARN` 并提供回退路径 |

## 6. memcg OOM

```
foo_app invoked oom-killer: gfp_mask=0xcc0(GFP_KERNEL), order=0, oom_score_adj=0
...
memory: usage 262144kB, limit 262144kB, failcnt 1234
...
oom-kill:constraint=CONSTRAINT_MEMCG,...,oom_memcg=/system.slice/foo.service,...
Memory cgroup out of memory: Killed process 412 (foo_app) ...
```

- `constraint=CONSTRAINT_MEMCG`、`Memory cgroup out of memory` → 只是该 cgroup 达到上限
- 先确认上限是否合理（systemd 的 `MemoryMax=`、容器配置），再排查该服务是否泄漏
- 系统其他部分内存充足，不需要按全局 OOM 分析

## 7. 嵌入式特有问题

| 问题 | 说明 |
|---|---|
| 没有 swap | 匿名内存无法换出，只能回收页缓存；页缓存被回收光后系统明显卡顿（频繁读回代码页，看起来像死机）后才 OOM。可考虑 zram |
| CMA 过大 | 普通 Unmovable 分配不能使用 CMA，`free` 看起来充足却 OOM；按实际多媒体需求设置 `cma=` / DTS `linux,cma` 大小 |
| 预留内存 | DTS `reserved-memory`（DSP、NPU、OP-TEE、显示缓冲）会减少 `MemTotal`；启动日志 `Memory: xxxK/yyyK available` 可以核对 |
| 关键进程被杀 | 看门狗守护进程、主业务进程被杀会导致复位或功能丢失；为关键进程设置合理的 `oom_score_adj`，但**不能代替排查泄漏** |
| overcommit | 默认 `vm.overcommit_memory=0`，malloc 很少失败，问题在缺页时才暴露为 OOM |
| PSI 与提前处理 | `CONFIG_PSI` + `/proc/pressure/memory`，用户态（如 lmkd、systemd-oomd）可以在 OOM 前主动处理 |
| `panic_on_oom` | 量产设备常设为 1 配合看门狗复位；调试时设为 0 以便观察 |

## 8. 常见模式

| 模式 | 特征 | 方向 |
|---|---|---|
| 驱动 slab 泄漏 | `SUnreclaim` 单调增长，某个 kmalloc cache 增长 | kmemleak、`alloc_traces`；检查错误路径和每次 open/ioctl/中断中的分配是否释放 |
| 驱动页级泄漏 | 未统计内存增长 | page_owner |
| dma-buf / CMA 泄漏 | `CmaFree` 下降，bufinfo 中缓冲区增多 | 检查 dma-buf 引用计数（`dma_buf_put`）、用户态是否关闭 fd |
| 用户进程泄漏 | 某进程 rss 单调增长 | 用户态工具 |
| tmpfs 写满 | `Shmem` 大 | 检查 `/tmp`、`/run`、日志目录 |
| 碎片化 | 高阶分配失败，总空闲不少 | 见第 5 节 |
| 突发峰值 | 无单调增长，特定操作时 OOM | 评估峰值需求，限制并发，或扩容 |
| 引用计数泄漏导致对象无法释放 | 对象数量增长，但 kmemleak 不报告（仍被引用） | 检查 get/put 配对 |

## 9. 禁止事项

- 不要把 `oom_score_adj=-1000` 设给正在泄漏的进程
- 不要用定时 `echo 3 > /proc/sys/vm/drop_caches` 当作修复
- 不要直接关闭 OOM killer 或调大 `min_free_kbytes` 来掩盖泄漏
- 不要在没有确认泄漏来源前就建议"加内存"