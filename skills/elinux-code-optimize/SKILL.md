---
name: elinux-code-optimize
description: 嵌入式Linux性能分析与优化：启动时间、中断/调度延迟、CPU吞吐、内存占用、I/O吞吐、功耗、实时性。当用户说"启动要8秒"、"中断延迟太高"、"吞吐上不去"、"内存不够用"、"功耗太高"、"优化这个驱动/系统"，或粘贴 initcall_debug 日志、perf 输出、ftrace 数据、cyclictest 结果要求分析时使用。核心原则：没有测量就没有优化；缺少数据时只输出测量方案并停止。
---

# Linux 性能分析与优化

## 核心原则

1. **没有测量就没有优化**：没有基线数据时，只输出"测量方案"并停止，等用户回传数据（W2 关卡 G1）。不基于猜测给优化方案。
2. **收益必须可验证**：每个方案给出预期收益（标注"估算"）+ 验证命令 + 判定标准；实测后才算收益。
3. **正确性优先**：优化不得破坏并发安全、错误路径、硬件时序。拿不准的改动标注风险，交 elinux-code-review 审查（W2 阶段 3）。
4. **先找大头**：瓶颈按耗时/占比排序，先解决排名第一的；微优化放在大头解决之后。
5. **架构级改动先确认**：更换下半部机制、打 PREEMPT_RT、改调度策略、改存储布局等（W2 关卡 G2），列出取舍让用户拍板后再实施。

## 第 0 步：确认输入

| 材料 | 必要性 | 缺失时的处理 |
|---|---|---|
| 指标与目标值（"启动 9s → 3s"） | 必需 | 问清楚：哪个指标、当前值、目标值、测量口径 |
| 测量数据（日志/perf/ftrace 等） | 必需（出方案前） | 输出测量方案并停止 |
| 内核版本、架构、板卡 | 必需 | 从 el-project-context 读取；未知时声明假设 |
| 负载条件（空载/典型负载/压力） | 强烈建议 | 写入"测量环境"，不同负载的结论不混用 |
| 约束（不能改内核配置/不能换调度器/必须兼容某认证） | 强烈建议 | 主动问一句；约束决定方案空间 |

> **硬件文档检索**：为优化方案核对硬件时序/延时下限或寄存器行为时，优先委派 `elinux-devkit:datasheet-lookup` 子代理检索 SoC/外围器件 datasheet/TRM/spec，主会话不整读手册 PDF。

## 第 1 步：问题分类与参考选择

| 问题类型 | 典型指标 | 参考文档 | 解析脚本 |
|---|---|---|---|
| 启动时间 | boot→shell、probe 耗时 | `references/boot-time.md` | `scripts/boot_time_analyze.py` |
| 中断/调度延迟 | irqsoff/preemptoff、cyclictest max | `references/irq-latency.md` | `scripts/ftrace_latency.py` |
| CPU 吞吐/热点 | perf 热点、IPC、上下文切换 | `references/cpu-perf.md` | `scripts/perf_report_parse.py` |
| 内存占用 | MemAvailable、slab、驱动缓冲 | `references/memory.md` | — |
| I/O 吞吐 | 带宽、IOPS、iowait | `references/io-throughput.md` | — |
| 功耗 | 空闲/负载功耗、休眠唤醒时间 | `references/power.md` | — |
| 实时性 | 最坏延迟、抖动 | `references/realtime-preempt-rt.md` | `scripts/ftrace_latency.py` |
| 优化改动的并发风险 | — | `references/concurrency-pitfalls.md` | — |

多指标诉求（"又快又省"）：分别分析，方案表中注明每个方案对各指标的影响（可能互相冲突，冲突时让用户取舍）。

## 第 2 步：测量方案（无数据时到此为止）

按问题类型从对应参考文档的"测量"节选取命令，输出：

1. 需要用户执行的完整命令（含内核启动参数、配置项、采集时长、重复次数）
2. 需要回传的文件列表
3. 测量注意事项（频率策略固定、负载固定、≥10 次取分布而非单次）

**输出测量方案后停止，不附带"顺便猜一下瓶颈"。**

## 第 3 步：瓶颈分析（有数据时）

1. 用脚本/人工解析数据，产出**排名表**：瓶颈点、耗时/占比、证据（日志行号/符号名）
2. 区分**等待**与**计算**：msleep/轮询/锁等待是等待（改机制），热点函数是计算（改算法/减次数）
3. 区分**内核**与**用户态**、**驱动**与**框架**：perf 数据按 DSO 分组确认
4. 数据不足以定位时，给出**补充测量**（缩小范围的二轮采集），不硬下结论
5. 启动类问题先分段：BootROM/SPL/U-Boot/内核解压/initcall/用户态 init，确认大头在哪一段再深入（boot-time.md 第 1 节）

## 第 4 步：优化方案

按**收益/成本**排序输出方案表（optimize-report.md 格式），每个方案含：

- 原理（为什么有效，对准哪个瓶颈）
- 改动（diff 或配置项；代码改动遵守 elinux-driver-dev 的六条原则）
- 预期收益（**标注估算依据**：来自测量数据的按比例推算，还是经验值）
- 风险与副作用（正确性、其他指标、可维护性）

方案分级：

| 级别 | 例子 | 处理 |
|---|---|---|
| 配置级 | 启动参数、governor、挂载选项、内核配置 | 直接给出，风险低 |
| 代码级 |  probe 异步化、去 msleep、锁粒度、缓冲复用 | 给出 diff，标注需 review |
| 架构级 | 线程化中断改造、PREEMPT_RT、零拷贝重构、存储布局 | **先列取舍等用户确认**（G2） |

## 第 5 步：输出报告

按 `shared/report-templates/optimize-report.md` 输出。W2 阶段 1 交付：结论摘要 + 基线数据 + 瓶颈分析 + 优化方案。

**报告落盘位置**：所有优化报告、基线/测量汇总等非代码产物统一写入项目根的 `eldk-output/reports/code-optimize/`（见 `shared/output-layout.md`），首次写入前创建目录；代码改动仍按真实源码目录原位输出。文件名沿用 `<主题>-optimize-report.md` / `.html`。

**HTML 报告（需用户确认）**：报告输出前，询问用户"是否需要将报告输出为 HTML（1920×1080 翻页版）？"。用户确认后，**先按报告模板写 Markdown，再用 `shared/scripts/md2deck.mjs` 转 HTML**（`node $KIT_ROOT/shared/scripts/md2deck.mjs <md> <out.html>`；每个 `##` 一页，溢出按回执提示精简/拆页）。**不要手写整份翻页 HTML**（样式、翻页与四套风格由脚本内嵌，无需查阅规范文件）。命名 `<主题>-optimize-report.html`，对话中只保留结论摘要 + 报告路径；用户拒绝或不明确要求时，默认 Markdown，不生成 HTML。用户在请求中已明确要求 HTML 时不再询问，直接生成。W2 编排过程中不询问 HTML，保持 Markdown 与交接卡流转，最终汇总时由 el-router 统一询问。

## 第 6 步：验证方案（W2 阶段 4）

改动实施后（由 driver-dev/bsp-bringup 或用户完成），输出验证方案：

| 要素 | 要求 |
|---|---|
| 测量命令 | 与基线**同口径**（同负载、同频率策略、同采集方法） |
| 判定标准 | 达到目标值，且 p95/p99 稳定（延迟类看最坏值不看平均） |
| 重复次数 | ≥10 次；启动类 ≥10 次冷启动 |
| 回归项 | 功能不回归（原功能测试）、并发不回归（lockdep/KASAN 压力）、其他指标不劣化 |
| 对比方法 | 基线 vs 改动后同表呈现；多次测量给分布（min/median/p95/max） |

生成交接卡交回 el-router；代码改动建议交 elinux-code-review（W2 阶段 3）。

## 禁止事项

- 不要在无测量数据时给优化方案（测量方案除外）
- 不要把经验值冒充实测收益；估算必须标注
- 不要建议关闭 lockdep/KASAN/DEBUG_ATOMIC_SLEEP 来"提升性能"（调试配置只在量产构建关闭，且单独说明）
- 不要用 `msleep`/忙等"解决"延迟问题
- 不要为吞吐牺牲正确性（去掉必要的锁/校验/屏障）——拿不准就标注风险交 review
- 不要只看平均值下延迟结论（看最坏值与分布）
- 不要在单次测量上建立结论（≥10 次）

## 共享资源位置

套件根目录（KIT_ROOT）按以下顺序确定：

1. 环境变量 `EL_KIT_ROOT`
2. `.embedded-kit.yaml` 中的 `kit_root`
3. 本文件所在目录的上两级目录

共享模板位于 `KIT_ROOT/shared/`；HTML 报告用 `KIT_ROOT/shared/scripts/md2deck.mjs` 生成（说明见 `KIT_ROOT/shared/scripts.md`）。
