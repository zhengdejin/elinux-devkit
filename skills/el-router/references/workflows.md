# 标准工作流

每个工作流定义：触发条件、阶段、阶段输入/输出、关卡点（需要用户确认的位置）。
阶段之间用 `shared/report-templates/handoff-card.md` 中的交接卡传递信息。

**代码质量门禁（适用 W1~W3）**：采用 `shared/quality-gate.md` 的 fail-closed 规则。正式判定必须先有本轮 `check-result.json`，再运行 `quality_gate.py --check-report <check-result.json>`；没有证据、证据不完整、必需检查未运行或退出码非 0、新增编译/静态 Error 或 Warning 非 0、`Critical`/`Major` 非 0，均**强制阻断**。自动门禁不支持 Major 自签豁免。检查计数只来自 check-result；人工定级只计 `--critical/--major/--minor/--suggestion`。证据完整且红线未命中时：**≥85 绿色通道，70–84 带病提醒，<70 强制阻断**。报告与交接卡必须写明证据摘要、红线状态、扣分算式、得分与三档判定，禁止在未运行检查时预填 100/100 或绿色。

---

## W1 故障闭环（日志 → 修复 → 审查）

**触发**：故障日志或故障现象，加上修复诉求（"修一下"、"给出补丁"）

> 多意图并存时必须先诊断再实施：`order` 以 BUG 开头，W1 的阶段固定为 BUG → DRV → REV（router 自动补齐 REV，不能只做 BUG+DRV 或先 DRV）。

| 阶段 | 技能 | 输入 | 输出 |
|---|---|---|---|
| 1 | elinux-bug-analysis | 日志、vmlinux/.ko（可选）、相关源码 | 根因假设（含置信度）、关键证据、定位到的代码位置 |
| 2 | elinux-driver-dev | 交接卡（根因 + 代码位置）、源码 | 修复 patch（git format-patch 格式） |
| 3 | elinux-code-review | patch | 审查报告（含双轨质量门禁得分/判定）；确认修复是否引入新问题 |
| 汇总 | el-router | — | 根因 + patch + 验证方法 + 回归测试建议 |

> 阶段 1 的代码定位（bug-analysis 第 5 步）可调用 elinux-kernel-analyze 做符号级源码导航（有 codegraph 索引时优先）。

**关卡点：**
- G1（阶段 1 后）：根因置信度为"低/中"，或有 ≥2 个相近假设时，先给出验证步骤，**等待用户反馈验证结果**，再进入修复
- G2（阶段 2 后）：修复方案有多个取舍（如加锁 vs 改初始化顺序）时，让用户选择
- 阶段 3 质量门禁为"强制阻断"（命中红线或得分 <70）时回到阶段 2 修正；"带病提醒"（红线未命中且 70–84 分）可继续汇总但交接卡必须记录清理建议，最多回退 2 次

**可视化收尾**：各阶段报告交付后，按 SKILL.md"交付形式询问"处理；用户同意 → 调 el-archify 场景二 + 场景三，以**整个工作流的结论**为对象做一个 explainer（根因 → 方案 → 验证，≤8 面板），deck 是它的翻页版。这是额外的摘要，不替代各阶段报告。

---

## W2 性能闭环（测量 → 分析 → 实施 → 审查 → 验证）

**触发**：性能、延迟、启动时间、内存、功耗诉求（"性能/太慢/慢/卡顿/延迟/吞吐/启动时间/内存占用/功耗/实时性/优化/耗时"等），并要求给出改动

> 多意图并存时先测量/分析再实施：`order` 以 OPT 开头，W2 的完整阶段为 OPT → DRV/BSP → REV → OPT（router 自动补齐 REV；不能先改驱动再补性能基线）。

| 阶段 | 技能 | 输入 | 输出 |
|---|---|---|---|
| 1 | elinux-code-optimize | 指标、目标值、测量数据（没有则先给测量方案） | 瓶颈定位、优化方案（按收益/成本排序） |
| 2 | elinux-driver-dev / bsp-bringup | 选定方案 | 代码或配置改动 |
| 3 | elinux-code-review | 改动 | 审查报告（重点：优化是否破坏正确性或并发安全；含双轨质量门禁） |
| 4 | elinux-code-optimize | 改动 | 验证方案（测量命令、预期指标、对比方法） |

**关卡点：**
- G1：没有测量数据时，**只输出测量方案并停止**，等用户回传数据。不基于猜测做优化
- G2：方案涉及架构调整（如更换中断下半部机制、打 RT 补丁）时，让用户确认
- G3（阶段 3）：只有质量门禁非强制阻断（红线未命中且得分 ≥70）才进入验证；≥85 为绿色通道，70–84 为带病提醒（交接卡须记录清理建议）；命中红线或得分 <70 则阻断、回退修正或终止

**可视化收尾**：同 W1。explainer 对象是"瓶颈 → 方案 → 预期收益 → 验证数据"，`@waterfall` / `@timeline` 可直接承载测量数据（`evidence: measured`）。

---

## W3 新驱动交付（开发 → 自检审查 → 测试）

**触发**：新驱动开发（"写个驱动 / 写一个 xx 驱动 / 开发/新增/实现……驱动 / 新驱动"）。用户只说"写个驱动"也推荐 W3；不要求显式说 review/测试。**不适用于**"审查上个提交然后修复"这类修已有提交/纯修复请求。

| 阶段 | 技能 | 输出 |
|---|---|---|
| 1 | elinux-driver-dev | 驱动源码、DTS 节点、binding YAML、Kconfig/Makefile |
| 2 | elinux-code-review | 自检报告（问题直接在代码中修正，报告只列修正项；含双轨质量门禁得分/判定） |
| 3 | elinux-driver-dev | 测试方法：加载、功能测试、rmmod/insmod 压力测试、异常路径测试 |

**关卡点：**
- G1（阶段 1 前）：硬件关键信息缺失（总线、地址、中断）时，先列出假设并询问用户，或者用占位符继续并明确标注

> 用户只说"写个驱动"时，默认仍执行阶段 2 的轻量自检；但**不得预填 100/100 或绿色**。必须按质量门禁取得本轮 check-result 后给出真实回执；没有证据、必需检查未运行或检查失败时只能写"未验证（强制阻断）"，并列出待执行的检查。W3 的阶段列表为 DRV → REV → DRV（`order` 去重为 DRV、REV）。

**可视化收尾**：同 W1。explainer 对象是"硬件连接 → 驱动分层 → DTS 节点 → 测试方法"，`@architecture` / `@tree` 适合。

---

## W4 成果转化（技术方案 → 专利）

**触发**：优化方案、驱动设计或故障解决方案，加上"申请专利 / 写交底书"

| 阶段 | 技能 | 输出 |
|---|---|---|
| 1 | 来源技能（optimize / driver-dev 等）或用户提供的材料 | 技术方案摘要（问题 → 方案 → 效果，含数据） |
| 2 | elinux-patent-writer | 创新点评估 → 交底书 → 权利要求草稿 |

**关卡点：**
- G1：创新点评估后，若可专利性弱（属于公知常规手段），如实告知，并给出加强方向，由用户决定是否继续
- **保密**：从这一阶段起，`confidentiality.patent_mode=strict` 时不把内容写入任何文件，除非用户明确要求
- **不做可视化收尾**：专利内容受保密约束，不进 explainer / deck；用户明确要求页面时按 `patent_mode` 处理

---

## W5 新板启动（BSP → 外设驱动 → 故障排查循环）

**触发**：新板 bring-up、板级移植

| 阶段 | 技能 | 输出 |
|---|---|---|
| 1 | bsp-bringup | 启动链路检查清单（BootROM → SPL → U-Boot → Kernel → rootfs）、板级 DTS、defconfig |
| 2 | elinux-driver-dev | 逐个外设的 DTS 节点与驱动适配 |
| 3（按需循环） | elinux-bug-analysis | 启动日志分析 → 回到阶段 1/2 修正 |

**关卡点：** 每一级启动成功后，向用户确认实际现象，再推进下一级。

---

## W6 案例转题（故障/方案 → 面试题）

**触发**："根据这个 bug / 这个方案出面试题"

| 阶段 | 技能 | 输出 |
|---|---|---|
| 1 | elinux-bug-analysis（若还未分析） | 根因与排查路径 |
| 2 | elinux-interview-designer | 场景题：现象描述（隐去答案）、分级追问链、参考答案、评分标准 |

**注意：**出题时去除公司敏感信息（产品代号、客户名、内部路径）。**不做可视化收尾**：面试题有自己的 HTML / XLSX 手册设计，不套 html-style，也不进 explainer。

---

## 自定义组合规则

没有匹配的标准工作流时：

1. 按"诊断 → 实施 → 质量 → 转化"的顺序排列所需技能
2. 同一类别中多个技能并存时，按用户叙述顺序执行
3. 阶段数超过 4 个时，先向用户确认计划再执行
4. 每个阶段都要有明确的交付物，不能只是"分析一下"

---

## 自动 Loop 编排与 HITL 硬关卡（离线内网 + 外发审批约束）

在无外网访问权限且文件外发必须人工审批的环境中，工作流按"内网自动闭环 + 边界人工审批（HITL）"划分：

| Loop 编号 | 适用工作流 / 环节 | 闭环工具与退出码 | 熔断上限（`.embedded-kit.yaml`） |
|---|---|---|---|
| **Loop-1** | 驱动生成 → 构建与静态自检（W3） | `elrun.py` → `check_driver.sh` + `filter_expected.py` + `loop_guard.py` | `driver_build: 3`，同错 `2` 轮熔断 |
| **Loop-2** | 高置信度故障修复 → 代码审查回退（W1） | `parse_kernel_log.py` → `driver-dev` → `run_static_checks.sh` + `loop_guard.py` | `w1_review_rollback: 2`（仅限高置信度） |
| **Loop-3** | 可视化报告 → 1920×1080 溢出拆页（收尾） | `ARCHIFY_UPDATE_CHECK_DISABLED=1` + `md2deck.mjs` / `build_deck.mjs` | `deck_overflow: 2` |
| **Loop-4** | 套件结构回归与脚本单测 | `evals/run_evals.py` + `unittest` + `node --test` | 失败即停并报告 |

**每轮自动记录要求（强制）：**
- 凡进入 Loop-1~4 的操作，**每一轮**都必须通过 `shared/scripts/loop_guard.py record` 自动记录本轮修改内容（`--changes` / `--files`）与验证结果（`--verify-cmd` / `--verify-exit` / `--verify-summary` 或 `--log`）；状态文件与汇总历史统一放 `eldk-output/loops/`（`--state eldk-output/loops/loop.json --history-md eldk-output/loops/loop-history.md`），确保闭环通过或熔断转人工时有完整的轮次审计轨迹。
- **代码评分轮次另须独立留痕**：Loop-1 / Loop-2 及 W1~W3 的每一轮评分都必须先重跑检查取得 `check-result.json`，再运行 `shared/scripts/quality_gate.py --check-report <check-result.json>`（正式轮次禁止 `--no-record`；`--stage` 标明 `driver_build` / `w1_review` / `w2_review` / `w3_self_check`，`--target` 标明被评对象），自动写入 `<项目根>/eldk-output/score-records/<带原文哈希的 stage 目录>/round-NNNN_<UTC时间>_<随机ID>.json`；每轮独占新建、**不得覆盖旧记录**。需要改代码的轮次，每个修改点用 `--change "<修改点>"` + `--reason "<修改原因>"`（成对等量）并用 `--files` 列出修改文件；记录含环境、证据摘要、分数、扣分项明细、红线状态与 `modifications`。`loop-history.md` 只是汇总视图，不可替代独立评分记录。

**HITL 硬关卡（严禁自动 Loop 越过）：**
1. **外发导出**：任何产物导出外部环境前，先运行 `python shared/scripts/export_audit.py <产物路径> --manifest <清单.md>`，由人工提交审批，禁止自动 `git push` 或外传。
2. **物理板卡操作**：`dangerous_ops_need_confirm: true` 下禁止自动刷写与重启（W5 逐级人工确认）。
3. **前置信息门禁**：内核版本未 `version_confirmed: true`、优化无实测基线（W2 G1）、故障置信度中/低（W1 G1）、`patent_mode: strict` 落盘（W4）均强制暂停。
