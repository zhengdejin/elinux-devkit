# 意图识别特征库

## 1. 意图列表

| ID | 技能 | 一句话定义 |
|---|---|---|
| BUG | elinux-bug-analysis | 已发生的故障：根据日志或现象找根因 |
| DRV | elinux-driver-dev | 新写、修改、移植驱动或设备树节点 |
| OPT | elinux-code-optimize | 功能正常但不够快、不够省、不够稳（性能 / 延迟 / 内存 / 功耗 / 启动） |
| REV | elinux-code-review | 审查已有代码或补丁的质量与正确性（含 git 提交审查 commit 模式） |
| KAN | elinux-kernel-analyze | 内核源码分析：某函数/子系统怎么实现、调用链、配置依赖（省 token + HTML 报告） |
| BSP | bsp-bringup | 板级启动：U-Boot、板级 DTS、构建系统、新板适配 |
| PAT | elinux-patent-writer | 专利：创新点、交底书、权利要求 |
| INT | elinux-interview-designer | 招聘：面试题、笔试题、评分标准 |
| VIS | el-archify | 把系统、流程、时序或结论画成图 / 一页报告（1920×1080 翻页 deck）；只做收尾，不产出专业结论 |

## 2. 特征表

### 2.1 强信号（每命中一项 +5 分）

| 意图 | 正则 / 内容特征 |
|---|---|
| BUG | `Unable to handle kernel (NULL pointer dereference\|paging request)` |
| BUG | `Internal error: Oops`、`Kernel panic - not syncing` |
| BUG | `Call trace:` 或 `Call Trace:`（且附近有 `BUG:`/`WARNING:`/`Oops`） |
| BUG | `BUG: (KASAN\|KFENCE\|scheduling while atomic\|sleeping function called\|spinlock\|soft lockup)` |
| BUG | `WARNING: possible (circular\|recursive) locking dependency` |
| BUG | `INFO: task .* blocked for more than \d+ seconds` |
| BUG | `rcu: INFO: rcu_(sched\|preempt) detected stalls` |
| BUG | `Out of memory: Killed process`、`invoked oom-killer` |
| BUG | `watchdog: (BUG: soft lockup\|Watchdog detected hard LOCKUP)` |
| BUG | `Synchronous External Abort`、`SError Interrupt`、`Unhandled fault` |
| REV | `^diff --git a/`、`^--- a/.*\n\+\+\+ b/`、`^@@ -\d+,\d+ \+\d+,\d+ @@` |
| REV | `Signed-off-by:`、`^Subject: \[PATCH` |
| OPT | `# Samples:` / `# Overhead` （perf report）、`# tracer:` （ftrace） |
| OPT | `initcall .* returned .* after \d+ usecs`（initcall_debug） |
| OPT | `cyclictest` 输出（`T: 0 ( ...) P:.* Max:`）、`/proc/meminfo`、`slabinfo` |
| DRV | `module_(platform\|i2c\|spi)_driver\(`、`struct (platform\|i2c\|spi)_driver`、`of_device_id` |
| DRV | 芯片手册片段：寄存器表（`Offset`/`Bit`/`Reset value`） |
| BSP | `U-Boot \d{4}\.\d{2}`、`DDR .* MHz`、`Starting kernel ...` 后无输出 |
| BSP | `BR2_`（Buildroot 配置）、`bitbake`、`MACHINE =` |

### 2.2 文件特征（+3 分）

| 意图 | 文件 |
|---|---|
| BUG | `dmesg*.log`、`console-ramoops*`、`vmcore`、`*.crash`、`last_kmsg` |
| REV | `*.patch`、`*.diff` |
| OPT | `perf.data`、`trace.dat`、`*.svg`（火焰图）、`bootchart*` |
| DRV | `*.c` + `Kconfig`/`Makefile`、`*.yaml`（dt-binding） |
| BSP | `*.dts`/`*.dtsi`（板级）、`*_defconfig`、`local.conf`、`u-boot*.bin` |
| PAT | `*交底书*.docx`、`*专利*` |
| INT | `JD*.md`、`*岗位*`、`*面试*` |

### 2.3 关键词（+2 分，同一意图关键词最多计 2 次）

| 意图 | 中文 | 英文 |
|---|---|---|
| BUG | 崩溃、崩、死机、重启、卡死、挂了、报错、异常、panic、复现、偶现、根因、死锁、bug | crash, hang, reboot, oops, root cause, deadlock |
| DRV | 写驱动、移植、适配、probe、设备树节点、注册、字符设备、sysfs、ioctl、修复、修一下、修改、改一下、开发驱动、编写驱动、新增驱动、新驱动 | driver, port, probe, bring up a device |
| OPT | 慢、太慢、性能、优化、延迟、卡顿、吞吐、启动时间、内存占用、功耗、实时性、耗时 | optimize, latency, throughput, boot time, performance |
| REV | review、审查、检视、评审、看看代码有没有问题、帮我检查、帮我看看、看看、看一下、看下、帮我看下、检查、有没有问题、审查上个提交、上个提交、review HEAD、审查这个 commit、commit、diff、patch、补丁 | review, audit, check my patch, review HEAD, review this commit |
| BSP | 点亮、bring up、新板、uboot、启动不了、上电没输出、Buildroot、Yocto、根文件系统 | u-boot, rootfs, board bring-up |
| PAT | 专利、交底书、权利要求、发明点、创新点、知识产权 | patent, claims, invention disclosure |
| INT | 面试、出题、笔试、考察、招聘、候选人、评分、简历、网络安全面试、固件安全面试 | interview, hiring, quiz, resume-based interview |
| KAN | 分析源码、怎么实现、调用链、函数在哪、源码分析、实现机制、追一下、追踪、追溯、追查 | how does X work, call chain, source analysis |
| VIS | 可视化、做一页报告、一页纸、用页面讲（画图动词见第 3 节显式触发，不靠打分） | visualize, one-pager, explain with a page |

### 2.4 动作连接词（触发多意图检查）

`并`、`然后`、`再`、`顺便`、`同时`、`之后`、`帮我修复`、`给出补丁`、`写成专利`、`出成题`、`修一下`、`改一下`、`帮我改`、`修改`

> 单字"并/再"排除否定搭配（并不、不再），"合并""一并"中的"并"不算动作连接词。

### 2.5 负向信号（-3 分）

| 情况 | 扣分意图 |
|---|---|
| 用户明确说"不用改代码，只要分析" | DRV |
| 用户明确说"只看规范" | BUG、OPT |
| 用户明确说"只要文字 / 只给我文字 / 不用做页面 / 不要做页面 / 不用图 / 不用画 / 别画图 / 不要架构图 / 不要时序图 / 无需图 / 不做可视化" | VIS（直接出局，收尾也不问；画图动词不再触发） |
| 用户空间应用开发上下文（Qt、Web 前端/后端、Python 业务逻辑、手机 App 等），**且全文没有任何嵌入式/内核信号**（内核、kernel、驱动、设备树、dts、BSP、SoC、U-Boot、板子/板端、开发板、单片机、固件、dmesg、串口、rootfs、Buildroot、Yocto 等） | 全部（交还通用能力处理） |

> Web/Qt 只是用户空间应用标识，不能只凭子串判 out_of_scope：如"板子上跑 Web 服务时 panic"有板级上下文，仍按 BUG 处理。纯用户空间应用崩溃/卡顿且无内核/BSP 证据才 out_of_scope；强日志证据（Oops/panic 栈等）优先于上下文判断。

## 3. 打分规则

```
score(intent) = Σ 强信号×5 + Σ 文件×3 + min(关键词数,2)×2 + 负向信号
阈值 THRESHOLD = 4

候选 = { intent | score ≥ THRESHOLD }
弱信号 = { intent | 0 < score < THRESHOLD }

if |候选| == 0 且只有一个弱信号且属于 BUG/OPT/KAN/REV → 该意图单意图
if |候选| == 0 且存在动作连接词 + 弱信号           → 按弱信号多意图编排
if 存在动作连接词 + 弱信号                         → 把弱信号纳入多意图
elif |候选| == 1                                   → 单意图
elif 有强制多意图规则（连接词 / VIS 并存 / W1~W6 / 代码故障 / 修复诉求 / W6 关联）
                                                   → 多意图编排
elif 最高分 ≥ 次高分 × 2                           → 单意图（取最高分）
else:                                              → 多意图编排（按依赖排序）

多意图排序（不是纯分数）：
  诊断/测量（BUG / OPT / KAN）
    → 实施（DRV / BSP）
    → 审查（REV）
    → 转化（PAT / INT）
    → 可视化（VIS，永远最后）
  同一层级内先按得分降序，再按关键词首次出现位置（用户叙述顺序）。

工作流阶段一致性：
  recommend_workflow 由意图与动作产生；W1/W2/W3/W6 输出前补齐阶段表必需意图，
  W1/W2/W3 自动含 REV（W2 第一/测量阶段为 OPT；W3 仅新驱动开发，不含"审查旧提交后修复"）。
  JSON 同时输出 workflow 与 workflow_stages（W1=BUG→DRV→REV，W2=OPT→DRV→REV→OPT，
  W3=DRV→REV→DRV，W6=BUG→INT）；order 为去重后的技能顺序。
  用户只说"写个驱动"也推荐 W3，并提示默认做轻量自检（至少一行结论）。
```

**说明：**打分是思考框架，不需要向用户展示分数。判断时以"用户最终想拿到什么交付物"为准。

### 3.1 VIS 判定（独立于分数）

VIS 不走打分——"画一下 probe 时序"里 DRV 因 `probe` +2、VIS 因"画一下" +2，两者都到不了阈值 4，会误走澄清。所以：

```
命中画图动词 → VIS 直接进候选并视为达标：
  中文：画、画一下、画个、画张、架构图、时序图、状态图、状态机、流程图、调用链图、ER 图、数据流图、时间线、瀑布图、可视化、做成一页、用页面讲、做一页报告、一页纸
  英文：draw, diagram, visualize, one-pager, explain with a page, architecture chart
VIS 与其他达标意图并存时：VIS 永远排在最后执行（收尾）。
负向（任一命中即出局）：用户明确"只要文字 / 只给我文字 / 不用做页面 / 不要做页面 /
  不用图 / 不用画 / 别画图 / 不要架构图 / 不要时序图 / 无需图 / 不做可视化" → VIS 出局，
  即使文本里出现"画一下/架构图/流程图"等动词也不再选 VIS。
```

- 只有 VIS 一个候选 → 单意图，走 el-archify 场景一（画图）。
- VIS + 其他（如 BUG + "做成一页报告"）→ 先执行专业技能，收尾时走 el-archify 场景二 + 场景三；此时**不再问**可视化询问，用户已经要求了。
- VIS 与正向专业弱意图并存时保留这些意图（如"画一下这个调用链" → KAN→VIS，"分析这个崩溃，做成架构图" → BUG→VIS，逗号不需要动作连接词）；仅因 `probe`/`驱动` 等技术名词偶然命中的 DRV/BSP 不因此被提升（"画一下 I2C probe 的调用时序" 仍只选 VIS）。
- "Call trace:" 只有在匹配位置**之外**的上下文里出现 `BUG:`/`WARNING:`/`Oops` 时才算 BUG 强信号，不能自满足。

## 4. 易混淆场景判定

| 用户输入 | 判定 | 理由 |
|---|---|---|
| "帮我看看这段代码"（无其他信息） | REV | "看看代码"默认是审查 |
| "帮我看看这段代码为什么这么慢" | OPT | 有性能诉求 |
| "这段代码偶尔会崩"（只有代码，没有日志） | BUG → REV | 先从代码推断可能的故障点，再做针对性审查 |
| "这个驱动有问题" | 澄清 | 不知道是故障、性能还是规范问题 |
| 粘贴 Oops 日志，没有其他文字 | BUG | 强信号 |
| 粘贴 Oops + "修一下" | BUG → DRV → REV | W1 |
| 粘贴 diff + "这个改动能解决上次的死锁吗" | REV（重点：并发） + BUG 知识 | 以 Review 为主，引用 lockdep 分析方法 |
| "启动时卡在 Starting kernel" | BSP | 早期启动问题属于板级；若有 earlycon 日志并出现 panic，则转 BUG |
| "启动要 9 秒，太慢" | OPT（启动时间） | 系统能起来，只是慢 |
| "把 4.19 的驱动移植到 6.1" | DRV | 移植 |
| "移植完编译报错" | DRV | 编译错误属于开发过程，不是运行时故障 |
| "这个设备树节点怎么写" | DRV（外设节点）/ BSP（板级、内存、启动参数） | 按节点类型区分 |
| "我们做了 xx 优化，能申请专利吗" | PAT | 先评估可专利性 |
| "根据这次死锁问题出几道面试题" | BUG（提炼案例）→ INT | W6 |
| "根据这个bug出几道面试题" | BUG → INT | W6；"bug" 也算 BUG 关键词，"根据"关联案例转题 |
| "审查一下上个提交" / "review HEAD" / 给出 commit-id | REV（commit 模式） | git 提交审查，走 scripts/commit 脚本管线 |
| "审查上一个提交" / "帮我看看这段代码，有没有什么问题" | REV | "上一个提交/有没有问题"是明确的审查信号 |
| "合并前帮我 review 这个 patch" | REV | "合并前"中的"并"不是动作连接词 |
| "tcp_v4_connect 怎么实现的" / "追一下这个调用链"（无日志无 diff） | KAN | 源码理解诉求，非故障非审查 |
| "帮我看下这段代码的性能" | OPT | 性能诉求优先于泛化"看看"审查词 |
| "画一下 I2C probe 的调用时序"（无其他诉求） | VIS | 画图动词命中；DRV 的 `probe` 不触发开发流程 |
| "画一下这个调用链" | KAN → VIS | 先分析出链路，再把结果画出来；VIS 收尾 |
| "分析这个崩溃并做成一页报告" | BUG → VIS | W1 + 可视化收尾，用户已要求页面，不再询问 |
| "分析这个崩溃，做成架构图" | BUG → VIS | 逗号不是连接词；与 VIS 共存的 BUG 正向弱信号保留 |
| "启动时卡在 Starting kernel，画个流程图帮我看看" | BSP → VIS | 先诊断，再画流程图 |
| "别画图，帮我分析这个崩溃并修复" | BUG → DRV → REV（W1） | VIS 否定出局；故障修复闭环 |
| "别画图，直接分析这个崩溃" | BUG | VIS 出局，且仍有 BUG 意图，不能只剩 VIS/澄清 |
| "写个驱动" | DRV → REV（W3） | 新驱动交付默认轻量自检；W3 阶段为 DRV→REV→DRV |
| "写个驱动 review 一下" | DRV → REV（W3） | 新驱动 + 审查 |
| "审查上个提交然后修复" | REV → DRV（自定义组合） | 修已有提交，不推荐 W3 新驱动交付 |
| "分析这个崩溃并修复" / "请审查这个驱动，并修复崩溃" | BUG → DRV → REV（W1） | 按依赖排序；W1 自动补齐 REV，不能先改驱动再诊断 |
| "性能问题并修复驱动" / "驱动性能太差，帮我改一下" | OPT → DRV → REV（W2） | "性能/太差"是 OPT 信号；W2 以 OPT 测量开头 |
| "把 A 驱动移植到 6.1 并优化启动时间" | OPT → DRV → REV（W2） | 先测量/分析再实施；W2 自动含 REV |
| "Call trace: foo" / "Call trace: 是什么意思"（附近无 BUG/WARNING/Oops） | 澄清 | Call trace 不能自己满足 near 条件 |
| "板子上跑 Web 服务时 panic" | BUG（不 out_of_scope） | 有板级上下文，不能因 Web 子串误杀 |
| "用 Qt 写了个界面，程序崩溃了" | out_of_scope | 纯用户空间应用、无内核/BSP 证据 |

## 5. 澄清话术模板

```
我需要确认一下你的目标，选一个即可：

1. **定位故障**：板子出现崩溃、卡死或异常。→ 请提供 dmesg 或串口日志
2. **性能/资源问题**：功能正常但慢、占内存或耗电。→ 请说明指标和当前数值
3. **代码质量审查**：检查写法、并发和资源释放问题。→ 请提供代码或 patch

如果方便，同时告诉我内核版本和 SoC，我可以直接开始。
```

**原则：**
- 选项不超过 3 个，按可能性从高到低排列
- 每个选项都写清楚"需要你提供什么"
- 输入里已经有可分析的内容时，先给出初步观察，再提问
