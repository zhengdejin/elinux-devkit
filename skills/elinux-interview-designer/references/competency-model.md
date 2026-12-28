# 能力模型与级别定义

## 1. 级别定义（可观察行为）

| 级别 | 定义 | 典型行为 | 追问应到达 |
|---|---|---|---|
| 初级（0~2 年） | 在指导下完成模块级任务 | 能照模板写驱动、读简单日志；知道概念但说不清边界 | L1 稳定，L2 部分 |
| 中级（2~5 年） | 独立完成驱动/功能并处理常见异常 | 独立 probe/remove 全流程、错误路径完整；能用 ftrace/perf 定位常见问题 | L2 稳定，L3 部分 |
| 高级（5 年+） | 设计方案并预判风险 | 子系统选型有理由；并发/生命周期设计成表；优化有测量方法论 | L3 稳定 |
| 专家 | 跨子系统权衡与疑难定位 | 内核机制级推理（RCU/内存序/调度）；跨版本移植策略；疑难故障根因链 | L3 + 开放权衡 |

**定级依据是回答行为，不是年限**：年限只做初筛，追问表现定最终级别。

## 2. 领域 × 级别能力矩阵

> 题库文件对应：kernel-basics / driver / interrupt / concurrency / memory / debug / bsp / coding。
> 单元格 = 该级别在该领域的必考能力项（出题时对照）。

### 内核基础（kernel-basics）

| 初级 | 中级 | 高级 | 专家 |
|---|---|---|---|
| 内核态/用户态区别；系统调用路径 | 进程/线程/中断上下文区别；抢占与调度时机 | 内存布局（vmalloc/kmalloc/固定映射）；模块加载机制 | 内存序模型；RCU 原理与适用；调度类交互 |

### 驱动开发（driver）

| 初级 | 中级 | 高级 | 专家 |
|---|---|---|---|
| platform/i2c 驱动骨架；probe 做什么 | 设备树匹配；devm 释放顺序；错误路径回滚；子系统选型（IIO/hwmon/input） | 生命周期设计（fd vs unbind）；runtime PM 集成；多实例与 deferred probe | 跨版本 API 策略；binding ABI 演进；MFD/auxiliary 拆分 |

### 中断（interrupt）

| 初级 | 中级 | 高级 | 专家 |
|---|---|---|---|
| 硬中断/软中断/tasklet/workqueue 名称与区别 | 线程化中断；IRQF_ONESHOT；电平/边沿处理；中断里不能做什么 | 中断延迟测量与优化；亲和性与多队列；下半部选型权衡 | PREEMPT_RT 中断模型；中断风暴根因；NAPI 机制 |

### 并发（concurrency）

| 初级 | 中级 | 高级 | 专家 |
|---|---|---|---|
| spinlock/mutex 区别 | 上下文选锁；irqsave 场景；原子上下文睡眠后果 | 锁序设计；无锁发布（RCU/屏障）；竞态复现手段 | 内存序与屏障配对；ABA 与回收时机；lockdep 报告解读 |

### 内存（memory）

| 初级 | 中级 | 高级 | 专家 |
|---|---|---|---|
| kmalloc/vmalloc 区别；GFP 标志 | DMA 一致性；cache 维护；slab 与缓冲池 | 内存占用分析方法；CMA/碎片；OOM 机制 | 页回收与 compaction；dma-buf 生命周期；内存泄漏定位（kmemleak/page_owner） |

### 调试（debug）

| 初级 | 中级 | 高级 | 专家 |
|---|---|---|---|
| dmesg/printk 级别；动态调试 | Oops 日志阅读（PC/LR/调用栈）；addr2line 符号化 | ftrace/perf/kprobe 方法；KASAN/lockdep 报告解读；故障假设-验证循环 | 无日志死机定位（JTAG/pstore/ramoops）；复杂根因链推理 |

### BSP（bsp）

| 初级 | 中级 | 高级 | 专家 |
|---|---|---|---|
| 启动链路各级名称；串口 console | U-Boot 环境变量；DTS 板级适配；Buildroot/Yocto 基本构建 | DDR 初始化要素；启动时间分段优化；电源树设计 | 新 SoC 移植策略；安全启动链；异构启动（AMP） |

### 编码（coding）

| 初级 | 中级 | 高级 | 专家 |
|---|---|---|---|
| C 基础（指针/位操作/const） | 内核编码规范；错误路径代码阅读找 bug | 并发安全代码审查；API 误用识别 | 无锁结构正确性论证；性能与正确性权衡 |

## 3. 岗位 × 领域权重（选题蓝图用）

| 岗位 | 核心领域（50%） | 场景/故障（30%） | 编码（20%） |
|---|---|---|---|
| 驱动工程师 | driver + interrupt + concurrency | debug 案例 | coding 找 bug |
| BSP 工程师 | bsp + driver + kernel-basics | debug 启动案例 | coding/DTS 阅读 |
| 性能/稳定性工程师 | debug + concurrency + memory | 真实故障案例 | coding 竞态审查 |
| 通用嵌入式 Linux | kernel-basics + driver + debug | debug 案例 | coding |

权重可按用户要求调整；调整后在交付说明中注明。

## 4. 难度定级规则（案例转题用）

| 特征 | 定级 |
|---|---|
| 单上下文、日志直接指向根因 | 初级~中级 |
| 两上下文交互、需要假设-验证 | 中级 |
| 生命周期/并发设计缺陷、多假设竞争 | 高级 |
| 跨子系统、内存序/机制级、无直接日志 | 专家 |