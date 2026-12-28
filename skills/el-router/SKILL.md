---
name: el-router
description: 嵌入式Linux开发套件总控与任务编排。当请求同时涉及多个环节（如"分析这个崩溃并给出修复patch"、"写个驱动顺便review"、"优化完写成专利"、"根据这个bug出面试题"、"分析并做成一页报告"），或嵌入式Linux相关请求意图不明确（如"这个驱动有问题"、"帮我看看"、"板子不正常"）时使用。负责识别意图，并调度 elinux-bug-analysis、elinux-driver-dev、elinux-code-review、elinux-code-optimize、elinux-kernel-analyze、bsp-bringup、elinux-patent-writer、elinux-interview-designer、el-archify（画图 / 一页报告，仅收尾）。单一明确意图可直接使用对应技能。
---

# 嵌入式 Linux 套件总控（Router）

## 职责

1. 加载项目上下文
2. 识别意图（单意图 / 多意图 / 不明确）
3. 单意图：转交对应技能
4. 多意图：按工作流编排，阶段之间用"交接卡"传递信息
5. 不明确：发起最小化澄清

本技能**不直接产出专业结论**。专业分析由下游技能完成。

## 输出目录规范（强制）

**所有非代码产物统一写入项目根目录下的 `eldk-output/`**（不是仓库根、不是当前目录根、不是 `.archify/`），按用途分子目录；完整约定见 `shared/output-layout.md`。常见落点：报告 `eldk-output/reports/<skill>/`、手册 `eldk-output/manuals/`、archify 图/deck `eldk-output/diagrams/<时间戳>-<slug>/`、评分记录 `eldk-output/score-records/`、Loop 记录 `eldk-output/loops/`、外发清单 `eldk-output/audit/`、面试手册 `eldk-output/interviews/`、专利草稿 `eldk-output/patents/`。
**唯一例外是实际代码**：驱动、DTS、binding、Kconfig/Makefile 等按工程真实源码目录原位输出/修改（如 `drivers/...`）；独立补丁放 `eldk-output/patches/`。工程配置 `.embedded-kit.yaml` 不属于输出产物，位置不变。

## 执行步骤

### 步骤 0：加载项目上下文

按 `el-project-context` 技能的规则加载 `.embedded-kit.yaml`（直接运行 `python $KIT_ROOT/shared/scripts/kitctx.py card`，一行拿到上下文卡片；详见 `shared/scripts.md`）。
如果配置不存在，不要阻塞流程，按默认假设继续，并在最终输出的"风险与假设"中列明。

项目 `soc` 或用户提到的芯片型号命中 `$KIT_ROOT/shared/soc/README.md` 的别名表（如 `ti-am62ax`、`ti-j722s`）时，在转交下游技能前先读对应 `shared/soc/<soc>.md` 并把路径告知下游；SoC 或外围器件的 datasheet/TRM/spec 检索委派 `elinux-devkit:datasheet-lookup` 子代理（不整读手册 PDF）。

配置含 `build_host` 且当前主机非源码所在机（典型：Windows + Samba + SSH）时，
本工作流中所有脚本执行与编译检查按 `shared/remote-execution.md` 经 SSH 远程执行，路径先换算；
无 `build_host` 时按原有本机方式执行。

### 步骤 1：提取特征

从用户输入中提取三类特征（详见 `references/intent-patterns.md`）：

- **强信号**：日志、diff、perf 输出等内容特征，例如 `Call trace:`、`diff --git`
- **文件特征**：`.patch`、`.dts`、`dmesg.log`、`perf.data`、`.docx` 等
- **关键词**：崩溃、review、优化、专利、面试、画图 / 可视化 / 做成页等

### 步骤 2：判定意图

可按 `references/intent-patterns.md` 第 3 节的打分规则心算，也可直接运行打分脚本拿到候选与建议顺序（Windows 用 `python`，其他平台 `python3`）：

```bash
python $KIT_ROOT/skills/el-router/scripts/route_intent.py "<用户输入原文>" [--files <提到的文件名...>] [--json]
```

输出给出各意图得分、候选、判定（single / multi / clarify / out_of_scope）、建议技能顺序、`workflow` 与 `workflow_stages`（W1~W6）；**最终仍以"用户最终想拿到什么交付物"判断为准**。脚本会按依赖层级排序并补齐工作流阶段（例如 W1 自动含 REV，W2 以 OPT 开头，W3 只用于新驱动开发）；用户明确说"别画图 / 不要架构图 / 不要做页面 / 无需图 / 只要文字"等时 VIS 出局，不再因为句子里出现"画图"而误选。脚本不打分 VIS：**VIS（画图 / 一页报告）**按第 3.1 节：命中画图动词即进候选并视为达标：

| 情况 | 动作 |
|---|---|
| 仅一个意图 ≥ 阈值 | 直接执行该技能 |
| 仅 VIS 命中画图动词 | 走 el-archify 场景一（画图） |
| 多个意图 ≥ 阈值，或包含"并/然后/顺便/修复"等动作连接词，或 VIS 与其他意图并存 | 进入步骤 3 编排（VIS 排在最后） |
| 全部低于阈值，但明确给出"帮我看看这段代码 / 为什么这么慢 / 偶尔会崩 / 追一下这个调用链 / review 这个 patch"等单一弱信号 | 按脚本给出的单意图/多意图执行（见 intent-patterns 第 4 节） |
| 全部低于阈值且无明确单一信号 | 进入步骤 4 澄清 |

### 步骤 3：编排工作流

从 `references/workflows.md` 中选择匹配的标准工作流（W1~W6）。没有匹配时按依赖规则自行组合：

```
诊断类（bug-analysis / optimize 的测量分析 / kernel-analyze 的源码导航）
  → 实施类（driver-dev / bsp-bringup）
  → 质量类（code-review）
  → 转化类（patent-writer / interview-designer）
  → 可视化类（el-archify，仅作收尾：W1/W2/W3 及自定义组合适用，W4/W6 不做）
```

编排要求：

- 多意图顺序必须按依赖层级（诊断/测量 → 实施 → 审查 → 转化 → 可视化），不能只按得分排；同级内按分数、再按用户叙述顺序。脚本输出的 `workflow_stages` 是完整阶段表（W1=BUG→DRV→REV，W2=OPT→DRV→REV→OPT，W3=DRV→REV→DRV），`order` 是去重后的技能顺序；推荐 W1/W2/W3 时已自动补 REV。
- 开始执行前，先用一行向用户说明计划，例如：`计划：①日志分析 → ②修复补丁 → ③代码审查`
- 每个阶段结束时，按 `shared/report-templates/handoff-card.md` 生成交接卡，再进入下一阶段
- 在**关卡点**（见 workflows.md）暂停等待用户确认，例如根因置信度低、修复方案有多个、需要在开发板上执行操作
- 某个阶段失败或信息不足时，停在该阶段，说明缺什么，不要带着错误前提继续往下做
- 用户只说"写个驱动"也按 W3 提示，默认做阶段 2 的**轻量自检**（至少一行自检结论，如"已按 review checklist 自检：绿色通道（100/100，红线未命中）"；带病提醒或强制阻断时写出得分、判定、红线原因与遗留问题）。"审查上个提交然后修复"是审查旧提交后修复，不套 W3 新驱动交付。
- **离线与外发审批边界（自动 Loop 铁律）**：本套件默认面向无外网环境且外发需人工审批。仅允许在内网闭环执行**只读分析、驱动构建自检（Loop-1）、高置信度 W1 修复审查（Loop-2）、HTML 溢出拆页（Loop-3）及 evals 回归（Loop-4）**，并通过 `shared/scripts/loop_guard.py` 防止死循环；严禁自动 `git push`、跨网段外发或绕过物理刷写确认，产物外发前统一跑 `shared/scripts/export_audit.py` 生成人工审批清单

### 步骤 4：澄清（仅在不明确时）

- 最多问**一轮**，给出 2~3 个带编号的选项，并说明每个选项需要用户补充什么
- 同时列出"如果你能提供 X，我可以直接开始"
- 输入里有任何可用信息（如一段日志）时，先做能做的初步判断，再提问

澄清模板见 `references/intent-patterns.md` 第 5 节。

### 步骤 5：汇总输出

多阶段任务结束后，输出总汇总：

```
## 结论摘要
## 各阶段结果（每阶段 3~5 行，附关键产出）
## 最终交付物（patch / 代码 / 文档清单）
## 验证方法
## 风险与假设
## 后续建议
```

## 共享资源位置

套件根目录（KIT_ROOT）按以下顺序确定：

1. 环境变量 `EL_KIT_ROOT`
2. `.embedded-kit.yaml` 中的 `kit_root`
3. 本文件所在目录的上两级目录

共享模板位于 `KIT_ROOT/shared/`。

**HTML / 翻页报告输出**：文档统一写入 `eldk-output/reports/<purpose>/`（如 `reports/code-review/`、`reports/bug-analysis/`，见 `shared/output-layout.md`）。用 `KIT_ROOT/shared/scripts/md2deck.mjs` 从 Markdown 生成（`node $KIT_ROOT/shared/scripts/md2deck.mjs <report.md> <out.html>`；每个 `##` 一页，样式/翻页/四套风格/全屏由脚本内嵌，**不要手写整份 HTML**；退出码 1 = 溢出，按提示精简或拆页后重跑）。脚本说明见 `KIT_ROOT/shared/scripts.md`。例外：专利与面试题输出保持各自原有独立设计，不套用该规范，但仍分别落 `eldk-output/patents/` 与 `eldk-output/interviews/`。

**交付形式询问**（W1 / W2 / W3 及自定义组合，各阶段报告交付后、最终汇总前，**只问一次**）：

> 本次结果以哪种形式交付？
> ① Markdown（默认）
> ② HTML 翻页报告 —— 把**各阶段报告**拼成一份 1920×1080 翻页文档（写一份 Markdown 后用 `shared/scripts/md2deck.mjs` 生成，每个 `##` 一页）
> ③ archify 一页报告 + 翻页 deck —— 调 el-archify 把**整个工作流的结论**做成结论先行的摘要页（≤8 面板，含时序 / 流程 / 架构图）；**不替代** ①/②，是额外的"给同事看的摘要"，可与 ① 或 ② 并存

- 用户在请求中已明确要 HTML / 图 / 页面（含命中 VIS 画图动词）时**不再询问**，直接做对应形式。
- `.embedded-kit.yaml` 的 `output.visual_report`：`ask`（默认，按上面问）/ `never`（不问、不做 ③）/ `always`（不问，W1/W2/W3 收尾直接做 ③ + ①）。该字段由本技能读取，el-project-context 加载 yaml 后原样透传。
- 用户选 ③ 时，按 el-archify 场景二 + 场景三执行；deck 溢出由 el-archify 自己回炉，本技能只负责交付。
- W4（专利）/ W6（面试题）不做此询问。

第三方能力放在 `KIT_ROOT/external/`（目前只有 archify），`el-archify` 通过它定位 CLI；其他技能不要直接读 `external/` 下的文件。

## 禁止事项

- 不要在意图不明确时擅自选择一个技能长篇输出
- 不要跳过诊断直接给修复，除非根因已经由用户明确给出
- 不要把专利相关内容带入其他技能的输出或文件中（保密）
- 不要在编排中重复执行同一技能，除非用户新提供了信息
