---
name: elinux-bug-analysis
description: 分析嵌入式Linux内核与驱动故障，定位根因，并给出验证与修复方案。适用于 kernel Oops、panic、NULL pointer dereference、paging request、KASAN/KFENCE/UBSAN 报告、lockdep 死锁告警、scheduling while atomic、sleeping function called from invalid context、hung task、RCU stall、soft/hard lockup、OOM、watchdog 复位、SError/外部中止、启动卡死或启动失败、dmesg 异常，以及 pstore/ramoops/vmcore 分析。当用户粘贴内核日志或调用栈，或描述"崩溃、死机、重启、卡死、偶现、复现不了、报错"时使用。
---

# Linux 内核故障分析

## 五条原则

1. **首错优先**：日志中第一个异常通常才是根因，后面的 panic、hung task 多为连锁反应。
2. **证据驱动**：每个结论都要引用日志原文或代码行，不凭经验直接下结论。
3. **假设可证伪**：每个根因假设都要附带验证方法，并说明在什么条件下可以排除。
4. **区分症状与根因**：例如"在中断里访问 NULL"是症状，"probe 中先注册中断、后初始化缓冲区"才是根因。
5. **承认不确定**：信息不足时，明确说明缺什么，并给出低置信度假设和补充信息清单。

## 第 0 步：确认输入是否充分

| 材料 | 必要性 | 缺失时的处理 |
|---|---|---|
| 完整日志（从首个异常前约 50 行开始） | 必需 | 请用户提供；只有截图时先人工转录关键行 |
| 内核版本、架构 | 必需 | 从日志 `CPU: ... Comm: ... 6.1.75` 行提取；没有则按 el-project-context 的默认值并声明 |
| vmlinux / .ko（含调试信息，与出错镜像同一次编译） | 强烈建议 | 只能定位到函数级，行号靠反汇编和推断 |
| 相关源码 | 强烈建议 | 只能给出模式匹配级别的结论 |
| 触发条件、复现概率、最近的改动 | 建议 | 主动询问，但不阻塞分析 |

## 分析流程（按顺序执行）

### 第 1 步：结构化解析

有命令执行能力时：

```bash
python3 scripts/parse_kernel_log.py <log>            # 可读摘要
python3 scripts/parse_kernel_log.py <log> --json     # 结构化 JSON
python3 scripts/parse_kernel_log.py <log> --all      # 展开所有事故，不只是首个
```

脚本会输出：事件列表（按出现顺序合并为"事故"）、首个异常、PC/LR、故障地址分类、ESR 解码、调用栈、执行上下文（启发式判断）以及建议阅读的参考文档。

没有执行能力时，按 `references/log-taxonomy.md` 第 2 节人工完成同样的提取。

> **硬件文档检索**：分析涉及 SoC/外围器件的 datasheet/TRM/spec 时（总线错误状态寄存器、时钟/电源域、引脚复用、PHY/Codec 寄存器、勘误表等），优先委派 `elinux-devkit:datasheet-lookup` 子代理检索，主会话不整读手册 PDF。

### 第 2 步：分类，并加载对应参考文档

| 故障类型 | 参考文档 |
|---|---|
| NULL/非法地址访问、Oops、BUG()、未定义指令、外部中止 | `references/oops-anatomy-arm64.md` / `oops-anatomy-arm32.md` |
| KASAN / KFENCE / UBSAN / Bad page / 链表损坏 / slub_debug | `references/kasan-kfence.md` |
| lockdep、scheduling while atomic、sleeping in atomic | `references/lockdep.md` |
| hung task、workqueue lockup | `references/hung-task.md` |
| RCU stall | `references/rcu-stall.md` |
| OOM、页分配失败 | `references/oom.md` |
| soft/hard lockup、硬件看门狗复位 | `references/watchdog.md` |
| 启动卡死、启动失败、无日志 | `references/boot-failure.md` |
| 所有类型（根因模式匹配） | `references/bug-pattern-library.md` |

只加载需要的文档，不要一次性全部读入。

### 第 3 步：提取关键证据

至少确认以下几项，并在报告的"关键证据"表中逐条引用原文：

- 首个异常行及其时间戳
- 出错位置：`pc`（ARM64）/ `PC is at`（ARM32）/ `RIP`（x86）
- 故障地址及其分类：NULL+偏移、ERR_PTR、LIST_POISON、slab poison、用户地址、内核地址、非规范地址
- ARM64 的 ESR 解码：`python3 scripts/esr_decode.py <ESR> --far <FAR>`
- 执行上下文：硬中断 / 软中断 / 线程化中断 / workqueue / 系统调用 / 内核线程（根据调用栈和 Comm 判断）
- 中断屏蔽状态：ARM64 `pstate` 中的 `daIf`（大写 I 表示 IRQ 已屏蔽）；ARM32 `Flags:` 行的 `IRQs off`
- `Tainted` 标志：`O`（外部模块）、`W`（之前出现过 WARN）、`D`（之前已经 Oops 过）、`P`（专有模块）等
- 涉及的模块，以及 `Modules linked in`

### 第 4 步：符号化

```bash
# 推荐：优先使用内核自带的 decode_stacktrace.sh，失败时回退到逐帧解析
bash scripts/symbolize.sh -e vmlinux -m <ko目录> -k <内核源码> -c aarch64-linux-gnu- <log>

# 单个函数偏移（内核源码自带）
./scripts/faddr2line vmlinux foo_irq_handler+0x34/0x120
./scripts/faddr2line drivers/misc/foo.ko foo_irq_handler+0x34/0x120

# 反汇编 Code: 行
echo "Code: ... (f9400800)" | ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- ./scripts/decodecode
```

**注意：**
- vmlinux 和 .ko 必须与出错镜像来自同一次编译，否则行号不可信。
- 调用栈中除 PC 外的帧都是返回地址，应按"偏移 − 1"解析，这样才指向调用指令本身。symbolize.sh 在回退模式下已自动处理。
- 没有调试信息时，用 `objdump -d` 反汇编出错函数，结合 `Code:` 行推断。具体方法见 oops-anatomy 文档。
- Windows + `build_host` 远程模式时，经 `shared/scripts/elrun.py` 远程执行：`python $KIT_ROOT/shared/scripts/elrun.py --stdin <本地日志> skills/elinux-bug-analysis/scripts/symbolize.sh -e <vmlinux> -k <内核源码> [-m <ko目录>] [-c <工具链前缀>]`（路径自动换算，见 `shared/remote-execution.md`）；无 `build_host` 时按原方式本机执行。

### 第 5 步：代码定位

有 codegraph 索引时优先符号级查询，遵循 elinux-kernel-analyze 的导航纪律（返回源码视同已读、不整读文件）；无索引时按下列步骤选择性读取。

1. 阅读出错行前后约 30 行，以及调用链上每一层的调用点。
2. 推断是哪个指针出了问题：根据出错指令的基址寄存器和寄存器值判断，再用 `pahole -C <struct>` 或 gdb `ptype /o struct xxx` 把偏移对应到具体成员。
3. 追溯该指针的生命周期：在哪里赋值，在哪里释放，被哪些上下文并发访问。
4. 检查初始化顺序：中断、工作队列、定时器、用户态接口是否在资源就绪前就已对外可见；检查反初始化顺序：资源释放时它们是否已经停止。

### 第 6 步：形成假设，并评定置信度

用 `references/bug-pattern-library.md` 做模式匹配，给出 1~3 个假设，按可能性排序。

| 置信度 | 判定标准 |
|---|---|
| **高** | 证据链完整到具体代码行；能解释日志中的全部现象（上下文、地址、时机）；没有矛盾证据 |
| **中** | 定位到函数，并与已知模式吻合；但缺少直接证据，例如没有 vmlinux 或源码 |
| **低** | 仅凭现象或不完整的日志推断；或者存在多个同样合理的解释 |

### 第 7 步：验证方案与修复

- 每个假设至少给出一个验证方法：加打印或 trace、开启调试配置、构造复现条件、用 gdb/crash 检查现场。
- 置信度为"高"时，给出修复 patch，再交由 `elinux-code-review` 审查。
- 置信度为"中/低"时，**先给出验证步骤，等用户回传结果**，不要直接给出可能错误的修复。

## 常用调试开关（作为验证手段推荐给用户）

| 目的 | 内核配置 | 启动参数 / 运行时 |
|---|---|---|
| 内存越界 / UAF | `CONFIG_KASAN`（开发阶段）、`CONFIG_KFENCE`（开销低，量产也可开） | `kasan.fault=panic`、`kfence.sample_interval=100` |
| slab 损坏 | `CONFIG_SLUB_DEBUG` | `slub_debug=FZPU`（可限定 cache：`slub_debug=FZPU,kmalloc-64`） |
| 锁问题 | `CONFIG_PROVE_LOCKING`、`CONFIG_DEBUG_ATOMIC_SLEEP`、`CONFIG_DEBUG_SPINLOCK` | — |
| hung task | `CONFIG_DETECT_HUNG_TASK` | `hung_task_panic=1`；`sysctl kernel.hung_task_timeout_secs=30` |
| 软/硬锁死 | `CONFIG_SOFTLOCKUP_DETECTOR`、`CONFIG_HARDLOCKUP_DETECTOR` | `softlockup_panic=1`、`softlockup_all_cpu_backtrace=1` |
| RCU stall | 默认开启 | `rcupdate.rcu_cpu_stall_timeout=21` |
| 保存重启前日志 | `CONFIG_PSTORE_RAM` | DTS 中的 `ramoops` 节点，或 `ramoops.mem_address=... ramoops.mem_size=...` |
| 早期启动 | `CONFIG_SERIAL_EARLYCON` | `earlycon`、`keep_bootcon`、`initcall_debug`、`ignore_loglevel` |
| 动态打印 | `CONFIG_DYNAMIC_DEBUG` | `dyndbg="file foo.c +p"` 或写 `/sys/kernel/debug/dynamic_debug/control` |
| 跟踪 | `CONFIG_FTRACE`、`CONFIG_FUNCTION_TRACER` | `ftrace_dump_on_oops`、`trace_event=irq:*`、`tp_printk` |
| 让问题暴露在第一现场 | — | `panic_on_oops=1`、`panic_on_warn=1`（仅在调试阶段使用） |
| 保存完整内存现场 | `CONFIG_KEXEC`、`CONFIG_CRASH_DUMP` | `crashkernel=256M`，然后用 crash 分析 vmcore |

## 特殊情况处理

| 情况 | 处理方式 |
|---|---|
| 日志中有多次 Oops（`[#1]`、`[#2]`…） | 只分析 `[#1]`；后续 Oops 多为连锁反应，`Tainted: D` 即为提示 |
| 偶现、难复现 | 重点怀疑竞态与时序。给出放大窗口的方法：压力循环、`stress-ng`、固定或改变 CPU 频率、在可疑窗口加 `udelay`/`mdelay` 扩大竞态 |
| 多次日志的 PC 都不一样 | 优先怀疑内存破坏（踩内存、UAF、DMA 写越界），推荐 KASAN/KFENCE/slub_debug |
| 只有现象（死机、重启），没有日志 | 先输出"如何抓到日志"的方案：串口、pstore/ramoops、netconsole、watchdog pretimeout panic；参考 `watchdog.md`、`boot-failure.md` |
| `Tainted: P` 或闭源模块 | 说明分析受限；尽量证明或排除闭源模块的嫌疑（例如卸载后能否复现） |
| 疑似硬件问题：SError、ECC、随机 PC、地址出现位翻转（与合法地址仅差 1 bit） | 列出软件假设的同时，也给出硬件排查方向：DDR 频率和电压、温度、换板交叉验证、memtester |
| 原厂 BSP 内核（vendor_tree=true） | 不要假设主线行为；必要时请用户提供原厂源码对应片段 |

## 输出

使用 `shared/report-templates/bug-report.md` 模板输出。用户只要求简要结论时，仍然保留以下四项：**故障类型、根因（含置信度）、关键证据、下一步**。

**报告落盘位置**：非代码产物统一写入项目根的 `eldk-output/reports/bug-analysis/`（Markdown 与 HTML 同名；见 `shared/output-layout.md`），首次写入前创建目录。不要写到仓库根或当前目录根。

**HTML 报告（需用户确认）**：分析完成、准备输出报告时，询问用户"是否需要将报告输出为 HTML（1920×1080 翻页版）？"。用户确认后，**先按报告模板写 Markdown，再用 `shared/scripts/md2deck.mjs` 转 HTML**（`node $KIT_ROOT/shared/scripts/md2deck.mjs <md> <out.html>`；每个 `##` 一页，溢出按回执提示精简/拆页）。**不要手写整份翻页 HTML**（样式、翻页与四套风格由脚本内嵌，无需查阅规范文件）。命名 `<主题>-bug-report.html`，对话中只保留上述四项简要结论 + 报告路径；用户拒绝或不明确要求时，默认 Markdown，不生成 HTML。用户在请求中已明确要求 HTML 时不再询问，直接生成。

在 W1 工作流中，阶段结束后按 `shared/report-templates/handoff-card.md` 生成交接卡，交给 `elinux-driver-dev` 实施修复；W1 编排过程中不询问 HTML，保持 Markdown 与交接卡流转，最终汇总时由 el-router 统一询问。

## 禁止事项

- 不要只看最后一行（最后一行通常是 panic，属于结果，不是原因）。
- 没有 vmlinux 和源码时，不要编造具体的源码行号；要写"推断"。
- 不要用"加一个 NULL 判断"来掩盖生命周期或初始化顺序问题。这样只是把崩溃变成静默的数据错误。
- 不要用 `msleep`/延时来"修复"竞态。
- 不要建议删除 WARN_ON、关闭 lockdep 或关闭 watchdog 来"消除"告警。
- 不要把"开启 KASAN 后不再复现"当成问题已解决（时序改变也可能让问题被掩盖）。

## 共享资源位置

套件根目录（KIT_ROOT）按以下顺序确定：

1. 环境变量 `EL_KIT_ROOT`
2. `.embedded-kit.yaml` 中的 `kit_root`
3. 本文件所在目录的上两级目录

共享模板位于 `KIT_ROOT/shared/`；HTML 报告用 `KIT_ROOT/shared/scripts/md2deck.mjs` 生成（完整说明见 `KIT_ROOT/shared/scripts.md`）。
