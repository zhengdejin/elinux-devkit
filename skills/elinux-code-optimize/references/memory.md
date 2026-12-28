# 内存占用优化

## 1. 指标与口径

| 指标 | 含义 | 注意 |
|---|---|---|
| MemAvailable | 可分配给新负载的估算量 | **看这个，不是 MemFree**（page cache 可回收） |
| Slab / SReclaimable / SUnreclaim | 内核对象缓存 | SUnreclaim 持续增长 → 泄漏嫌疑 |
| VmallocUsed | vmalloc 区 | 大缓冲、模块、ioremapping |
| CmaFree / CmaTotal | 连续内存区 | DMA 大块分配失败看这里 |
| 进程 RSS/PSS | 用户态占用 | PSS 分摊共享页，多进程场景更准（smem） |
| 内核镜像 + 保留内存 | 启动即固定 | reserved-memory、initramfs、CONFIG 决定 |

口径与用户确认：是"总占用降 X MB"还是"某驱动缓冲降 X"还是"解决 OOM/分配失败"。

## 2. 测量

```bash
cat /proc/meminfo > meminfo.txt
cat /proc/slabinfo > slabinfo.txt        # 或 slabtop -o --once
cat /proc/vmallocinfo > vmallocinfo.txt  # 需 root
smem -tk > smem.txt                      # 用户态 PSS（如可用）
# 泄漏定位（调试内核）
echo scan > /sys/kernel/debug/kmemleak && cat /sys/kernel/debug/kmemleak
# 页级归属（CONFIG_PAGE_OWNER=y，启动参数 page_owner=on）
cat /sys/kernel/debug/page_owner > page_owner.txt
# 结构体布局
pahole -C <struct> vmlinux
```

**趋势采集**：间隔采集 meminfo/slabinfo（如每 10s × 30 次），区分"稳定占用"与"持续增长"。

## 3. 占用分类与对策

| 占用源 | 确认证据 | 对策 | 级别 |
|---|---|---|---|
| 驱动大缓冲 | vmallocinfo/slab 中驱动符号；DMA 缓冲 | 缓冲池复用、按需分配、减小环大小（评估吞吐代价）、dma-buf 共享避免双份 | 代码级 |
| slab 对象多 | slabinfo 某 cache 数量大 | 查创建路径是否可合并/复用；kmem_cache 合并参数 | 代码级 |
| 用户态进程 | smem PSS 排名 | 应用侧优化（本技能给方向，应用代码不在内核范围） | 外部 |
| page cache 高 | meminfo Cached 大 | **通常不是问题**（可回收）；确需限制用 cgroup memory.high | 配置级 |
| initramfs 大 | 启动日志 Unpacking 大小 | 裁剪内容（boot-time.md 第 3 节） | 配置级 |
| 内核配置冗余 | 镜像大小、SLAB 合并情况 | 裁剪 CONFIG（关不用的子系统/调试项——量产构建） | 配置级 |
| CMA 不足/浪费 | CmaFree 与分配失败日志 | 调整 `cma=` 大小； movable 页迁移失败分析 | 配置级 |
| 内存泄漏 | SUnreclaim/slab 持续增长；kmemleak 报告 | 定位漏释放路径（error-path-patterns.md）；这是 bug，转 bug-analysis/driver-dev | 修复 |
| 碎片化 | 高阶分配失败但总量充足 | `/proc/buddyinfo` 确认；compaction；预留池；避免频繁高阶分配 | 代码/配置级 |

## 4. 压缩与交换（按需）

| 手段 | 适用 | 代价 |
|---|---|---|
| zram | 无磁盘/flash 寿命敏感设备，内存紧张 | CPU 压缩开销；写放大转移到 CPU |
| zswap | 有 swap 后端，压缩缓存 | 同上，多一层 |
| 直接 swap 到 flash | 不推荐 | 寿命与延迟 |

启用前必须实测：压缩收益 vs CPU/延迟代价（cpu-perf.md 方法）。

## 5. OOM 与分配失败

- OOM 日志分析属 elinux-bug-analysis（`oom.md`）；本技能只做"降低占用避免 OOM"
- 分配失败先看**阶数与上下文**：GFP_ATOMIC 高阶失败常见于中断路径 → 预分配/缓冲池
- 不要建议调 `vm.overcommit_memory`/`min_free_kbytes` 来"解决"泄漏

## 6. 常见误区

| 误区 | 事实 |
|---|---|
| MemFree 低 = 内存不够 | 看 MemAvailable 与回收压力（pswpin/out、direct reclaim 计数） |
| 一次性快照定泄漏 | 要趋势数据 + kmemleak |
| 关调试配置省内存混进性能结论 | 量产裁剪单独列，注明失去的调试能力 |
| 减小缓冲不看吞吐 | 缓冲与吞吐/延迟权衡，改后全指标验证 |

## 7. 检查清单

- [ ] 口径确认（总量/单项/分配失败）
- [ ] meminfo + slabinfo 趋势数据（≥30 个采样点或明确稳态）
- [ ] 占用分类到具体来源（符号/进程/cache 名）
- [ ] 泄漏嫌疑走 kmemleak + 修复流程，不混入优化方案
- [ ] 缓冲类改动有吞吐/延迟回归验证
- [ ] 验证含 MemAvailable、目标项占用、分配失败率