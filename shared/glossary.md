# 术语表

> 统一套件输出中的中英文术语。首次出现时写"中文（英文）"，之后可只用其中一种。

## 内核基础

| 术语 | 英文 | 说明 |
|---|---|---|
| 进程上下文 | process context | 可睡眠，有 current 进程 |
| 中断上下文 | interrupt context | 包括硬中断和软中断，不可睡眠 |
| 原子上下文 | atomic context | 中断上下文、持有 spinlock、关抢占等不可睡眠的状态 |
| 下半部 | bottom half | softirq、tasklet、workqueue、threaded irq |
| 线程化中断 | threaded IRQ | `request_threaded_irq`，处理函数运行在内核线程中 |
| 抢占 | preemption | PREEMPT_NONE / VOLUNTARY / PREEMPT / PREEMPT_RT |
| 内核污染标志 | taint | Oops 中 `Tainted:` 字段，如 G（全 GPL）、O（外部模块）、W（曾有 WARN） |

## 并发与同步

| 术语 | 英文 | 说明 |
|---|---|---|
| 自旋锁 | spinlock | 忙等，不可睡眠；RT 内核下变为可睡眠锁 |
| 互斥锁 | mutex | 可睡眠，只能在进程上下文使用 |
| 读-拷贝-更新 | RCU | 读侧无锁，写侧延迟释放 |
| 内存屏障 | memory barrier | `smp_mb/smp_rmb/smp_wmb`、`acquire/release` 语义 |
| 锁依赖检测 | lockdep | 运行时检测潜在死锁（CONFIG_PROVE_LOCKING） |
| 竞态 | race condition | 结果依赖执行时序 |

## 内存

| 术语 | 英文 | 说明 |
|---|---|---|
| 释放后使用 | UAF (use-after-free) | 访问已释放的内存 |
| 重复释放 | double free | 同一块内存释放两次 |
| 越界访问 | out-of-bounds (OOB) | 访问超出分配范围 |
| 内核地址消毒器 | KASAN | 检测 UAF/OOB，开销较大 |
| KFENCE | KFENCE | 采样式内存错误检测，开销低，可用于生产 |
| 一致性 DMA | coherent DMA | `dma_alloc_coherent`，CPU 与设备视图一致 |
| 流式 DMA | streaming DMA | `dma_map_single` 等，需要正确的 sync 与方向 |
| CMA | Contiguous Memory Allocator | 大块物理连续内存 |
| 内存溢出杀手 | OOM killer | 内存耗尽时杀进程 |

## 驱动模型

| 术语 | 英文 | 说明 |
|---|---|---|
| 总线 / 设备 / 驱动 | bus / device / driver | 设备模型三要素 |
| 探测 | probe | 设备与驱动匹配后调用 |
| 延迟探测 | deferred probe | 依赖未就绪时返回 `-EPROBE_DEFER` |
| 托管资源 | managed resource (devm) | 随设备解绑自动释放 |
| 设备树 | Device Tree (DT) | `.dts/.dtsi` 源文件，编译为 `.dtb` |
| 绑定文档 | DT binding | 描述节点属性的 YAML schema |
| 寄存器映射 | regmap | 统一的寄存器访问抽象，支持缓存 |
| 引脚控制 | pinctrl | 引脚复用与电气属性配置 |
| 运行时电源管理 | runtime PM | 设备空闲时自动挂起 |

## 调试与分析

| 术语 | 英文 | 说明 |
|---|---|---|
| 内核错误 | Oops | 内核异常，进程被杀，系统可能继续运行 |
| 内核崩溃 | panic | 系统停止运行 |
| 调用栈 | call trace / backtrace | 出错时的函数调用链 |
| 符号化 | symbolization | 把地址转换为函数名和源码行 |
| 异常综合征寄存器 | ESR (Exception Syndrome Register) | ARM64 异常原因 |
| 故障地址寄存器 | FAR (Fault Address Register) | ARM64 出错的虚拟地址 |
| 持久存储 | pstore / ramoops | 重启后保留上次的内核日志 |
| 内核转储 | vmcore / kdump | 崩溃时的内存镜像，用 crash 工具分析 |
| 挂起任务 | hung task | D 状态超时（默认 120s） |
| 软锁死 / 硬锁死 | soft / hard lockup | CPU 长时间不调度 / 不响应中断 |
| RCU 停顿 | RCU stall | 宽限期长时间无法结束 |

## 性能

| 术语 | 英文 | 说明 |
|---|---|---|
| 热点 | hotspot | 占用 CPU 时间最多的代码 |
| 火焰图 | flame graph | 调用栈采样可视化 |
| 中断延迟 | IRQ latency | 中断触发到处理函数执行的时间 |
| 调度延迟 | scheduling latency | 线程被唤醒到真正运行的时间 |
| 尾延迟 | tail latency (p99/p999) | 高百分位延迟 |
| 缓存行伪共享 | false sharing | 不同 CPU 写同一 cache line 的不同数据 |

## BSP / 启动

| 术语 | 英文 | 说明 |
|---|---|---|
| 板级支持包 | BSP | 让系统在特定板子上运行的软件集合 |
| 二级程序加载器 | SPL / TPL | U-Boot 的前级加载器，通常负责 DDR 初始化 |
| 早期控制台 | earlycon | 内核早期串口输出，用于调试启动卡死 |
| 根文件系统 | rootfs | 用户空间文件系统 |
| 初始化调用 | initcall | 内核启动期间的初始化函数 |

## 专利

| 术语 | 英文 | 说明 |
|---|---|---|
| 技术交底书 | invention disclosure | 发明人提供给代理人的技术描述 |
| 权利要求 | claims | 界定保护范围的法律文本 |
| 独立权利要求 | independent claim | 包含全部必要技术特征 |
| 从属权利要求 | dependent claim | 引用并进一步限定其他权利要求 |
| 现有技术 | prior art | 申请日前已公开的技术 |
| 新颖性 / 创造性 / 实用性 | novelty / inventiveness / utility | 授权三要件 |
| 规避设计 | design-around | 绕开他人专利保护范围的设计 |