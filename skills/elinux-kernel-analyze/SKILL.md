---
name: elinux-kernel-analyze
description: 以最省 token 的方式分析 Linux 内核源码，结果以分页 HTML 报告交付。有 codegraph 索引时优先符号级查询（建索引前先询问用户），无索引时回退到关键词驱动的三阶段发现流程，只读需要的文件、绝不整树通读。当用户说"分析内核源码"、"X 怎么实现"、"追调用链"、"这个函数在哪"、"分析 tcp_v4_connect"、"省 token 分析内核"时使用。
version: "1.3"
---

<SUBAGENT-STOP>
If you were dispatched as a subagent to execute a specific task, do not invoke this skill.
</SUBAGENT-STOP>

<EXTREMELY-IMPORTANT>
This skill has ONE goal: analyze kernel code while spending as few tokens as possible. Run Phase 0 first: if the source tree has a codegraph index, use symbol-level codegraph queries — they return only the relevant symbols, never whole files. If there is no index, ASK the user whether to run codegraph init; only when they decline (or init fails) fall back to the three-phase workflow (Discover → Read → Analyze), and follow it strictly. Deliver analysis results as a paginated, self-contained HTML report by default, keeping the in-chat answer to a concise summary. Do NOT skip discovery and start reading files arbitrarily, and do NOT re-Read files whose source a codegraph call already returned.
</EXTREMELY-IMPORTANT>

## Overview

Linux kernel 源码库极其庞大（~30M+ 行）。直接读取全部文件会消耗巨额 token，既不经济也不现实。

**本 skill 唯一的目标：在节省 token 的前提下完成内核代码分析，并以分页 HTML 报告交付结果。** 以下所有规则——工具选择、发现流程、缓存机制、报告格式——全部服务于这个目标。

本 skill 有两条执行路径，由 Phase 0（工具链检测）决定走哪条；两条路径最终都汇入 Phase 3 分析与分页 HTML 报告输出。用户跳过建索引时走 **三阶段递进式分析** 流程：

```
用户输入关键词
     │
     ▼
┌──────────────────────┐
│ Phase 0: DETECT      │  ← 目标源码树有 codegraph 索引？
│ 工具链检测            │     有 → 走 CODEGRAPH 路径（见 Phase 0 节）
└──────────┬───────────┘     无 → 询问用户是否 codegraph init
           │ 用户拒绝              同意 → init 后走 CODEGRAPH 路径
           ▼                      拒绝/失败 → 走下方三阶段流程
┌──────────────────────┐
│ Phase 1: DISCOVER    │  ← 只产生文件路径，不读内容
│ 关键词 → 文件路径列表 │
│ 按优先级排序          │
└──────────┬───────────┘
           │
           ▼
┌──────────────────────┐
│ Phase 2: READ        │  ← 按优先级递减读，够用就停
│ 选择性读取文件        │
│ Session 缓存检查      │
│ 大文件警告            │
└──────────┬───────────┘
           │
           ▼
┌──────────────────────┐
│ Phase 3: ANALYZE     │  ← 引用实际代码，不凭记忆答
│ 结构化分析 + 回答     │
│ 跨文件上下文          │
│ 条件编译感知          │
│ 分页 HTML 报告输出    │
└──────────┬───────────┘
           │
           ▼
┌──────────────────────┐
│ 输出: 分页 HTML 报告   │  ← 自包含单文件，双击可开
└──────────────────────┘
```

**核心原则：**
- **codegraph 优先** — 有索引先用符号级查询，只返回相关符号，比读整个文件更省 token
- **按需读取** — 只读最相关的文件，能回答就停
- **基于证据** — 所有回答必须引用文件名、行号、函数名
- **缓存优先** — 同会话中已读文件不重复读；codegraph 返回的源码视同已读
- **报告交付** — 分析结果默认整理为分页 HTML 报告（自包含单文件），会话中只留精简结论
- **诚实声明** — 信息不足时明确告知，不猜测

## Usage Examples

### Example 0: 有 codegraph 索引时 — CODEGRAPH 路径（优先）

```
User: /kernel-analyze 分析 tcp_v4_connect 的实现

AI (Phase 0 - Detect):
→ 目标源码树存在 .codegraph/ → 走 CODEGRAPH 路径，跳过三阶段

AI (一次 codegraph_explore，查询词 "tcp_v4_connect"):
→ 返回 tcp_v4_connect() 源码 + 与 ip_route_connect()/tcp_connect() 的调用路径
→ 该源码视同已读，不再 Read 任何文件

AI (Phase 3 - Analyze):
→ tcp_v4_connect() 定义在 net/ipv4/tcp_ipv4.c:XXXX（来自 codegraph 结果）
→ 流程: 路由查找 → 绑定源地址 → 发送 SYN
→ 调用链: ip_route_connect() ← tcp_v4_connect() → tcp_connect()

→ 报告输出: kernel-analysis-tcp-v4-connect.html（概览/函数分析/调用链/配置依赖，分页）
   会话内: 一句话结论 + 报告路径
```

### Example 1: 函数级查询（无索引时走三阶段流程）

```
User: /kernel-analyze 分析 tcp_v4_connect 的实现

AI (Phase 0 - Detect):
→ 无 .codegraph/ → 询问用户是否运行 codegraph init
→ 用户选择"暂不建立" → 走三阶段流程（本会话不再重复询问）

AI (Phase 1 - Discover):
→ 关键词类型: 内核函数名 (HIGH confidence)
→ 候选文件 (优先级排序):
  1. net/ipv4/tcp_ipv4.c [HIGH] — tcp_v4_connect 定义于此
  2. include/net/tcp.h [MEDIUM] — tcp 协议相关结构体
  3. net/ipv4/tcp_output.c [LOW] — 可能调用的输出函数

AI (Phase 2 - Read):
→ 读取 net/ipv4/tcp_ipv4.c (已缓存？否 → 读取)
→ 已足够回答问题 ✓

AI (Phase 3 - Analyze):
→ tcp_v4_connect() 定义在 net/ipv4/tcp_ipv4.c:XXXX
→ 流程: 路由查找 → 绑定源地址 → 发送 SYN
→ 关键调用: ip_route_connect(), tcp_connect()
→ 条件编译: CONFIG_TCP_MD5SIG 守卫了 MD5 认证部分

→ 报告输出: kernel-analysis-tcp-v4-connect.html（分页）
   会话内: 一句话结论 + 报告路径
```

### Example 2: 子系统级查询

```
User: /kernel-analyze CFS scheduler vruntime 计算

AI (Phase 1 - Discover):
→ 关键词类型: 内核子系统 + 概念 (HIGH confidence: CFS, MEDIUM: vruntime)
→ 候选文件:
  1. kernel/sched/fair.c [HIGH] — CFS 主实现
  2. kernel/sched/sched.h [HIGH] — 调度器内部结构体
  3. include/linux/sched.h [HIGH] — task_struct 定义
  4. kernel/sched/core.c [MEDIUM] — 调度核心

AI (Phase 2 - Read):
→ 读取 fair.c... 足够回答 vruntime 计算 ✓
→ 跳过 sched.h 和 sched.h（未读，但不需要）

AI (Phase 3 - Analyze):
→ update_curr() 在 fair.c:XXXX 计算 vruntime
→ vruntime += delta_exec * (NICE_0_LOAD / weight)
→ 关键字段: struct sched_entity.vruntime (sched.h:XXXX)
```

### Example 3: 多轮对话

```
User: /kernel-analyze ext4 的 journal 机制

AI: [读取 fs/ext4/ext4_jbd2.c, fs/ext4/super.c, fs/jbd2/transaction.c]

User: 那 journal 的 checkpoint 是怎么做的？

AI: [检查缓存 → fs/jbd2/transaction.c 已读，直接使用]
    [新增读取 fs/jbd2/checkpoint.c]
    checkpoint 过程在 fs/jbd2/checkpoint.c:XXXX...
    [报告: 追加 checkpoint 分页到 kernel-analysis-ext4-journal.html]
```

### Example 4: 信息不足时

```
User: /kernel-analyze memory reclaim 的 throttling

AI: 关键词 "memory reclaim" → mm/vmscan.c, mm/page_alloc.c
    关键词 "throttling" → 不够具体，无法确定精确文件路径

    根据读到的 mm/vmscan.c，我找到了 reclaim 的入口函数，
    但 "throttling" 部分可能涉及:
    - mm/vmscan.c 中的 wait_iff_congested()
    - mm/page_alloc.c 中的 drain_all_pages()
    - include/linux/mmzone.h 中的 pgdat 相关字段

    建议补充关键词: "kswapd", "direct reclaim", "throttle" 来精确定位

User: 加关键词 "throttle"

AI: [用新关键词再发现 → 精确命中 mm/vmscan.c:wait_iff_congested]
```

---

## Kernel Knowledge Base（按需加载）

关键词 → 文件路径的映射表（目录结构、常见符号所在文件、子系统文件模式）已移到 `references/kernel-file-map.md`，**仅在走三阶段回退路径（Phase 1 DISCOVER）时读取**。
- 有 codegraph 索引 → 不需要读：`codegraph_search` / `codegraph_explore` 直接给出符号位置
- 无索引且用户拒绝建索引 → 进入 Phase 1 时读 `references/kernel-file-map.md`

---

## Phase 0: DETECT — 工具链检测（会话内首次分析时执行一次）

开始任何分析前，先回答一个问题：**目标内核源码项目有没有可用的 codegraph？**

codegraph 是基于 AST 解析的代码知识图谱（符号、调用边、文件的索引）。同一个问题，它一次调用即可返回精确符号的源码和符号间的调用路径；而三阶段流程需要"映射表推测 → 读取整个文件 → 人工追调用链"。**CODEGRAPH 路径的 token 消耗通常比读文件再低一个量级**，所以有索引时它优先——这正是本 skill 的目标。

### 检测方法（按顺序尝试，任一命中即视为可用）

1. 检查目标内核源码根目录下是否存在 `.codegraph/` 目录
2. 或直接调用任意 codegraph 工具（如 `codegraph_explore`，`projectPath` 指向内核源码根目录）：
   - 返回正常结果 → 可用
   - 返回 "not initialized" / 工具不存在 / 报错 → 不可用

每个会话对每个源码树检测一次即可。用户中途自行运行了 `codegraph init`，后续查询可切换到 CODEGRAPH 路径；用户拒绝建索引的决定同样按会话记忆，不再重复询问。

### 检测结果分流

| 检测结果 | 执行路径 |
|---------|---------|
| codegraph 可用 | **CODEGRAPH 路径**（见下表）；查询不足时回退三阶段 |
| codegraph 不可用 | **先向用户确认是否执行 `codegraph init`**（见下节）：同意 → 建索引后走 CODEGRAPH 路径；拒绝或 init 失败 → 三阶段流程（Phase 1 → 2 → 3），即本 skill 的兜底路径 |

### CODEGRAPH 路径：用符号级查询替代三阶段

三阶段的每一步都有更省 token 的 codegraph 等价物：

| 三阶段步骤 | codegraph 工具 | 为什么更省 token |
|-----------|---------------|----------------|
| Phase 1: 查映射表猜文件 | `codegraph_search` | 真实 AST 索引替代启发式映射表，直接给出符号位置，不会猜错文件 |
| Phase 2: 读取整个文件 | `codegraph_explore` | 只返回相关符号的源码片段，而不是整个文件 |
| Phase 3.3: 人工追调用链 | `codegraph_callers` / `codegraph_callees` / `codegraph_trace` | 一次调用返回完整调用路径，无需多文件通读 |
| 评估改动影响范围 | `codegraph_impact` | 直接给出波及面，无需人工推断 |

**CODEGRAPH 路径规则：**

1. 通常一次 `codegraph_explore`（查询词 = 用户关键词，支持自然语言）就同时完成了发现 + 读取，随后直接进入 Phase 3 分析与 HTML 报告输出（3.5）
2. **codegraph 返回的源码视同已读** —— 不要再 Read 那些文件，这是该路径 token 节省的主要来源
3. 若返回结果带"⚠️ 文件已编辑、待重新索引"横幅，仅被列出的文件需用 Read 校准；未列出的文件仍以 codegraph 为准
4. **回退条件**：查询无命中 / 索引未覆盖该符号 / 答案仍不完整 → 无缝切回三阶段流程；codegraph 已命中的结果作为初始线索（相当于一次免费的 Phase 1）
5. 通用原则在此路径下同样适用：session 缓存（Phase 2.2）、基于证据的回答（Phase 3.1）、不确定声明（Phase 3.2）、条件编译感知（Phase 2.4 / 3.4）

### 无索引时：向用户确认是否建立索引

检测不到索引时，**暂停分析，先向用户确认**（Claude Code 中用 AskUserQuestion，其他环境直接提问）。把两条路的代价讲清楚，让用户快速决策：

> 当前源码目录没有 codegraph 索引，是否现在运行 `codegraph init` 建立？
> 1. **建立** — 索引完成后走 CODEGRAPH 路径，本次及后续分析的 token 消耗显著更低；代价是首次索引需要等待（内核全量树约数分钟）
> 2. **跳过** — 直接走三阶段流程，本次分析照常进行
>
> 判断参考：一次性快查 → 跳过更划算；之后还要多次分析该源码树 → 建立更划算

- **用户同意** → 在源码树根目录运行 `codegraph init`，索引完成后走 CODEGRAPH 路径
- **init 失败**（命令不存在 / 超时 / 报错）→ 告知用户，直接走三阶段流程
- **用户拒绝** → 立即走三阶段流程；同一会话对同一源码树**记住该决定，后续不再重复询问**
- 等待答复期间不要预先选定路径；用户答复即最终决定，不要反复推销索引

---

## Phase 1: DISCOVER — 关键词到文件路径的发现

**开始本阶段前读 `references/kernel-file-map.md`**（目录结构 / 常见符号→文件 / 子系统文件模式；仅本回退路径需要加载，codegraph 路径不读）。

### 1.1 关键词分类

当用户输入查询时，首先判断关键词属于以下哪种类型（或组合）：

| 类型 | 识别特征 | 发现策略 |
|------|---------|---------|
| **函数名** | `snake_case` + 括号或已知内核函数 | 查映射表 → 找到定义所在文件 |
| **数据结构** | 以 `struct`/`union` 开头或已知类型 | 查映射表 → 找到定义所在 .h 文件 |
| **子系统名** | ext4, CFS, TCP, netfilter, RCU 等 | 目录模式表 → 子系统目录下所有关键文件 |
| **Kconfig 符号** | CONFIG_ 前缀 | 查映射表 → 受该配置影响的文件 |
| **错误/panic 消息** | 引号内字符串或已知内核消息 | 用关键词在已知文件中 grep 定位 |
| **文件路径** | 包含 `/` 或 `.c`/`.h` 后缀 | 直接使用，无需推测 |
| **技术概念** | RCU 同步, 内存回收, 拥塞控制 | 用概念关联的子系统 → 再映射到文件 |

### 1.2 文件优先级评分

对候选文件按以下规则评分（分数越高越优先）：

| 条件 | 加分 |
|------|------|
| 映射表中直接命中函数符号 | +100 |
| 映射表中命中数据结构 | +90 |
| 文件属于关键词提到的子系统目录 | +50 |
| 文件与已知内核概念强关联（如 "OOM" → oom_kill.c） | +40 |
| 文件名包含关键词子串 | +30 |
| 文件是 .h 头文件（被 .c 文件引用） | +20 |
| 同一目录下其他文件 | +10 |
| 仅通过文件命名惯例推测 | +5 |

**排序输出格式：**
```
1. mm/vmscan.c [HIGH] — 核心回收逻辑 (score: 100)
2. mm/page_alloc.c [HIGH] — 页分配器，调用了回收路径 (score: 80)
3. mm/oom_kill.c [MEDIUM] — OOM killer，与回收相关 (score: 50)
4. include/linux/mmzone.h [MEDIUM] — 内存 zone 结构体 (score: 40)
```

### 1.3 多关键词交叉验证

当用户提供多个关键词时：

1. 每个关键词分别生成候选文件列表
2. 取所有列表的 **交集** 作为最高优先级文件
3. 取 **并集中出现在多个列表里的文件** 作为次优先级
4. 其他文件作为最低优先级

**示例：**
```
关键词 "ext4" + "journal"
  ext4 列表: [ext4/super.c, ext4/inode.c, ext4/file.c, ext4/ext4_jbd2.c, ...]
  journal 列表: [ext4/ext4_jbd2.c, jbd2/transaction.c, jbd2/commit.c, ...]
  交集: [ext4/ext4_jbd2.c] ← 最高优先级
  次优先级: [ext4/super.c, jbd2/transaction.c, ...]
```

### 1.4 置信度标签

对每个候选文件标注置信度：

| 标签 | 含义 | 适用场景 |
|------|------|---------|
| **HIGH** | 99%+ 确定文件正确 | 映射表直接命中；用户明确提供了文件路径 |
| **MEDIUM** | 合理推测，有不确定性 | 根据子系统目录推测；文件名匹配但不确定具体函数 |
| **LOW** | 只是可能，需要验证 | 仅通过命名惯例推测；跨多个架构/驱动存在同名函数 |
| **UNKNOWN** | 无法确定路径 | 关键词太模糊，在内核中包含多种含义 |

### 1.5 追问机制

当以下情况时，主动向用户提问：

- **所有候选文件置信度 ≤ LOW**：告知用户无法确定，请提供更多上下文
- **多个互不相关的子系统候选**：列出可能性，请用户选择
- **关键词在内核中含义模糊**（如 "lock" 可以是锁机制、文件锁、自旋锁）：请用户澄清具体兴趣点

**追问模板：**
```
关键词 "XXX" 可能有多种含义：
1. [含义 A] → 相关文件: [文件列表]
2. [含义 B] → 相关文件: [文件列表]

请问您关心的是哪个方向？
```

---

## Phase 2: READ — 选择性读取文件

### 2.1 优先级驱动的递减读取

1. 按 Phase 1 生成的优先级顺序处理文件
2. 每次读取一个文件
3. 读取后判断：当前已读内容是否足够回答用户问题？
4. **足够 → 停止**；不足 → 读下一个文件
5. 如果所有候选文件都已读完仍不足，告知用户并建议补充关键词

**读取判断逻辑：**
```
for file in prioritized_file_list:
    if file in session_cache:
        continue  # 已读，跳过
    read(file)
    if can_answer_question():
        return answer()
    # 继续下一个文件

# 所有文件读完仍不足
suggest_additional_keywords()
```

### 2.2 Session 缓存检查

在读取任何文件前，先检查会话缓存：

- 如果文件已在本次会话中读取过 → **跳过不读**，直接使用已有上下文
- 如果文件已部分读取（如只读了特定区域）→ 判断是否需要补充读取
- codegraph 返回过的符号源码同样计入缓存（清单中标注来源 codegraph）→ 后续追问优先复用已有上下文或再查 codegraph，而不是 Read 整个文件
- 缓存作用域：整个 Claude Code 对话生命周期

**缓存格式（在对话中维护的隐式清单）：**
```
已读文件:
  - net/ipv4/tcp_ipv4.c (~2K tokens)
  - include/net/sock.h (~3K tokens)
  - net/ipv4/tcp_input.c (~5K tokens)
```

### 2.3 大文件警告

读取前估计文件 token 消耗：

- **< 3K tokens**: 直接读取，无需通知
- **3K - 10K tokens**: 快速告知用户文件大小，询问是否继续
- **> 10K tokens**: 暂停并征求用户同意，提供替代方案（如仅读取特定函数/结构体）

**替代方案示例：**
```
文件 include/linux/skbuff.h 约 15K tokens，较大。
建议方案:
1. 全部读取（需要确认）
2. 仅读取 struct sk_buff 定义和相关函数声明
3. 跳过此文件，只读关联的 .c 文件
```

### 2.4 条件编译识别

读取文件时，特别关注：

- `#ifdef CONFIG_XXX` / `#ifndef CONFIG_XXX` 块
- `#if IS_ENABLED(CONFIG_XXX)` / `#if IS_BUILTIN(CONFIG_XXX)` / `#if IS_MODULE(CONFIG_XXX)`
- `#ifdef __ARM__` / `#ifdef __x86_64__` 等架构守卫
- `__read_mostly`, `__ro_after_init` 等内核属性标记

**标注方式：**
```
函数 XXX 在 CONFIG_NUMA_BALANCING=y 时启用 NUMA 感知路径
        在 !CONFIG_NUMA_BALANCING 时走简化路径
```

### 2.5 符号定位

读取文件时提取以下信息：

- **函数签名**: 返回类型、函数名、参数列表
- **数据结构**: 结构体/联合体定义、关键字段
- **EXPORT_SYMBOL / EXPORT_SYMBOL_GPL**: 导出的符号
- **MODULE_ 宏**: MODULE_LICENSE, MODULE_AUTHOR, MODULE_DESCRIPTION
- **init/exit 函数**: module_init(), module_exit()
- **关键常量**: 宏定义、枚举值
- **static / non-static**: 函数的可见性

---

## Phase 3: ANALYZE — 代码分析与回答

### 3.1 基于证据的回答

**所有回答必须引用具体代码作为证据。** 格式：

```
[函数/代码片段] 定义在 [文件名]:[行号]
→ 解释
```

示例：
```
update_curr() 定义在 kernel/sched/fair.c:842
→ 该函数计算当前进程的 vruntime 增加值:
  vruntime += delta_exec * (NICE_0_LOAD / weight)
  其中 delta_exec 是实际运行时间，weight 是进程权重
```

**无依据时：**
不要无中生有。如果无法回答，使用 Phase 3 的[不确定声明]。

### 3.2 不确定声明

当以下情况时，诚实告知：

- **已读文件不足以回答**: 明确说"根据目前已读的文件，我无法确定"，并推荐补充关键词
- **根据训练知识推测**: 标注"以下内容基于训练知识，建议读文件验证" + 建议的文件路径
- **代码路径依赖配置**: 标注"此代码路径仅在 CONFIG_XXX=y 时生效"

### 3.3 跨文件上下文构建

当分析涉及多个文件时：

1. **追踪符号流向**: 函数 A 在 .c 文件中定义，它调用的辅助函数可能在另一个 .c 文件
2. **连接定义和引用**: 结构体在 .h 文件中定义，在 .c 文件中使用
3. **构建整体视图**: 说明该子系统的数据流和调用链

**示例：**
```
struct sk_buff 定义在 include/linux/skbuff.h:845
数据包接收路径:
  net/ipv4/tcp_ipv4.c:tcp_v4_rcv() → 从网卡接收 TCP 包
  net/ipv4/tcp_input.c:tcp_rcv_established() → TCP 状态机处理
  net/core/sock.c:sock_queue_rcv_skb() → 放入 socket 接收队列
```

### 3.4 条件编译感知

回答时标注代码的配置依赖：

```
__alloc_pages_nodemask() 在 mm/page_alloc.c:XXXX
→ 如果 CONFIG_NUMA=y: 会检查内存节点亲和性
→ 如果 CONFIG_COMPACTION=y: 在慢速路径中尝试内存压缩
→ 如果 CONFIG_CGROUP_MEM_RES_CTLR=y: 检查 cgroup 内存限制
```

### 3.5 分页 HTML 报告输出（默认交付格式，两条路径共用）

Phase 3 分析完成后，**默认**把结果整理为一份分页 HTML 报告——这是本 skill 的标准交付物，也是"便于展示"的载体：完整细节沉淀在报告里，会话中只给精简结论，两边不重复。

**何时生成：**
- 做了分析（读了代码、追了调用链、比较了配置分支）→ 默认生成报告
- 单点快查（如只问"X 定义在哪个文件"，一句话能答完）→ 直接回答即可，不必生成
- 用户明确说"不用报告 / 直接说结论" → 跳过，仅口头回答

**生成规则：**
- **用脚本生成，不要手写整份 HTML**：先把分析内容按报告结构写成 Markdown（`# 标题` + 每个 `##` 一页），再运行 `node $KIT_ROOT/shared/scripts/md2deck.mjs <report.md> <out.html>`。脚本内嵌样式与翻页/风格/全屏脚本（复用 archify 的 `deckCss`/`shell`），无需查阅规范文件；退出码 1 = 页面溢出，按 stderr 提示精简该页或拆成两个 `##` 后重跑（最多 2 轮）。无 Chrome/Edge 时自动跳过溢出检测。
- 脚本说明见 `$KIT_ROOT/shared/scripts.md`；单文件自包含、离线可开、顶栏目录 / ‹ › / 键盘 / `#pN` hash / 全屏 / 四套风格下拉均由脚本提供
- **命名与位置**：`kernel-analysis-<主题>.html`（主题取自关键词，如 `kernel-analysis-tcp-v4-connect.html`），统一保存在项目根 `eldk-output/reports/kernel-analyze/`（同名 `.md` 源稿同目录；见 `shared/output-layout.md`）；用户明确指定位置时除外。首次写入前创建目录
- **多轮追问**：同主题追问 → 更新同一份报告（追加/修改分页）；主题切换 → 新建报告
- **token 纪律**：报告是对已完成分析的整理，**不触发新的文件读取**；代码只摘关键片段并带 `文件:行号`，不要把整个文件搬进报告

**分页结构（每页一个主题）：**

| 页 | 内容 |
|----|------|
| 1. 概览 | 查询关键词、结论 TL;DR、涉及文件/符号清单、报告目录 |
| 2..N. 分析页 | 每页一个主题：函数分析（源码片段 + 解释）、调用链、数据流向、结构体关键字段 |
| 配置依赖 | 条件编译影响：CONFIG_XXX 各取值下的行为差异（没有则省略此页） |
| 附录 | 已读文件清单（标注 codegraph 来源）、不确定声明、建议补充的关键词 |

**导航实现（由 md2deck.mjs 内嵌提供）：**
- 固定顶栏目录（点击页名跳转）+ 上一页/下一页按钮 + 键盘 ←/→ + `#pN` hash
- JS 只做 display 切换 + 舞台缩放，不引入任何外部库

**质量要求：**
- 所有代码引用保留 `文件:行号`（3.1 基于证据原则不变）
- 代码块等宽字体、浅底色，关键行高亮
- 语言跟随用户（默认中文）

**完成后在会话中输出：** 一句话结论 + 2-3 条关键证据（`文件:行号`）+ 报告文件路径。

---

## Session Cache & State Management

### 4.1 已读文件清单维护

在对话中持续维护一个隐式清单：

```
### 当前会话已读文件
| 文件 | 估计 Token | 已读时间 |
|------|-----------|---------|
| net/ipv4/tcp_ipv4.c | ~2K | 当前查询 |
| include/net/sock.h | ~3K | 当前查询 |
| kernel/sched/fair.c | ~5K | 上一轮查询 |
```

每次新文件读取后更新此清单。

### 4.2 主题漂移检测

在新查询到来时，比较新旧查询的关键词重叠度：

```
旧关键词集: {tcp, connect, socket}
新关键词集: {ext4, journal, filesystem}
重叠度: 0/6 = 0%  ← 完全不同的主题
→ 丢弃旧缓存，重新发现
```

**阈值规则：**
- **重叠度 ≥ 40%**: 延续话题，保留缓存，仅补充新文件
- **重叠度 < 40%**: 话题转移，丢弃缓存，全新发现
- **中间状态**: 保留缓存但优先级降低，同时进行新发现

### 4.3 会话总结输出

当用户问"我们看了什么"或"总结当前会话"时：

```
### 当前会话分析总结

**已读文件:**
1. net/ipv4/tcp_ipv4.c — tcp_v4_connect, tcp_v4_rcv
2. net/ipv4/tcp_input.c — tcp_rcv_established, tcp_ack
3. net/ipv4/tcp_output.c — tcp_connect, tcp_write_xmit
4. include/net/sock.h — struct sock

**覆盖主题:**
- TCP 连接建立流程
- TCP 接收路径
- 拥塞控制基础

**Token 估算: 已读 ~12K tokens**
```

### 4.4 Token 预算管理

- 当单次查询累计读取超过 ~30K tokens 时，建议用户：是否需要继续或换一个方向
- 当上下文接近 Claude Code 上下文限制时，主动提示用户开始新对话
- 建议用户：如果持续分析同一子系统，可以保持当前会话；如果切换话题，建议新开对话

---

## 总结

本 skill 的核心价值——**在节省 token 的前提下完成代码分析，并以分页 HTML 报告交付**，两条路径殊途同归：

```
传统方式:         用户问 "TCP 如何工作" → 读整个 net/ 目录 → 数万 token
本 skill 无索引:  用户问 "TCP 如何工作" → 三阶段发现 → 只读 3-5 个核心文件 → 数千 token
本 skill 有索引:  用户问 "TCP 如何工作" → codegraph 符号级查询 → 只取相关符号源码 → 数百 token
```

**节省比例**: 三阶段流程通常节省 80-95%；CODEGRAPH 路径在此之上通常再低一个量级。

**交付格式**: 默认输出分页 HTML 报告（自包含单文件，双击可开、便于展示与分享）。

**最佳实践:**
- 长期分析某个源码树，先建 codegraph 索引（`codegraph init`），token 收益最大
- 从具体函数名或子系统名开始，效果最好
- 概念较模糊时，AI 会引导你补充关键词
- 同子系统的追问会利用缓存，越来越高效
- 跨子系统的大跨度问题，建议新开对话

---

## 套件衔接（elinux-devkit）

- 本技能是 elinux-devkit 的源码分析入口，由 el-router 在"源码分析"意图时调度；W1 故障闭环第 5 步（代码定位）也可调用本技能。
- 源码经 Samba 挂载在 Windows 工作机时，codegraph 查询与 grep 读取在**本地执行**即可（只读分析，不涉及编译，不走 build_host 远程执行）；`codegraph init` 亦在本地源码树运行。
- 分析结论（函数位置、调用链、配置依赖）可供 elinux-bug-analysis 第 5 步代码定位、elinux-driver-dev 参考驱动检索复用。
- 导航纪律（其他技能引用本技能时遵循）：**有 codegraph 索引时优先符号级查询；codegraph 返回的源码视同已读，不再 Read 那些文件；按需读取、够用就停；所有结论引用 文件:行号**。

## 共享资源位置

套件根目录（KIT_ROOT）按以下顺序确定：

1. 环境变量 `EL_KIT_ROOT`
2. `.embedded-kit.yaml` 中的 `kit_root`
3. 本文件所在目录的上两级目录

HTML 报告用 `KIT_ROOT/shared/scripts/md2deck.mjs` 从 Markdown 生成（用法见 `KIT_ROOT/shared/scripts.md`）。
