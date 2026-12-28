---
name: elinux-code-review
description: 审查嵌入式Linux内核与驱动代码、patch、diff的质量与正确性。当用户粘贴 git diff / patch 要求 review、说"帮我审查这个驱动/补丁"、"看看这段内核代码有没有问题"、"审查上个提交"、"review HEAD"、"审查这个 commit"（git 提交审查 commit 模式），或在 W1 故障闭环中审查修复补丁、W2 性能闭环中审查优化改动、W3 驱动交付中做自检时使用。覆盖正确性、并发与锁、资源与错误路径、安全、性能、可维护性、上游可接受性七个维度，输出分级审查报告与「红线一票否决 + 确定性扣分制」质量门禁（红线状态、得分与三档判定）。
---

# Linux 内核 / 驱动代码审查

## 五条原则

1. **每条问题给证据**：文件:行号 + 触发条件 + 后果。给不出触发路径的"可能有问题"降级为 Suggestion 或放入"风险与假设"，**不编造问题**。
2. **严重级别按后果定，不按修改成本定**：级别定义见 `shared/report-templates/review-report.md`。风格问题永远是 Minor/Suggestion，不许包装成 Critical。
3. **只审看到的代码**：没看到的 remove 路径、调用方、头文件定义，结论标注"基于推断"，写进"风险与假设"。需要时先向用户要材料，而不是假设它正确。
4. **修复类审查对准根因**：W1 中先核对补丁是否消除交接卡中的根因（对照 elinux-bug-analysis `bug-pattern-library.md` 的"正确修复/错误修复"），再看是否引入新问题。症状消失 ≠ 根因消除。
5. **标准分两套**：upstream（主线提交标准）与 vendor（原厂树/内部标准，含 `shared/coding-style.md` 的 `[团队]` 条目）。审查开始时确认用哪套，报告"审查范围"中写明。

**团队约定与预期告警（vendor 标准）**：oem 前缀未注册、`-gpio` 单数 deprecated 等告警属团队约定导致的**预期告警**，不定级为问题，报告中标注"团队约定导致，可忽略"。**W3 自检禁止以重命名 GPIO 属性（oem,* → 标准名）的方式消除告警**——那会违反团队约定并使现有 dts 失效。"新增代码不允许产生新的警告"规则对预期告警豁免。upstream 标准下团队 GPIO 命名不适用（主线豁免，见 elinux-driver-dev SKILL.md），按官方规范审查。

## 第 0 步：确认输入

| 材料 | 必要性 | 缺失时的处理 |
|---|---|---|
| diff / patch / 源文件 | 必需 | 请用户提供；只有描述没有代码时不做审查 |
| 内核版本、审查标准（upstream/vendor） | 必需 | 从 el-project-context 读取；未知时默认 6.1 + vendor 并声明 |
| 补丁的目的（修复什么 / 优化什么 / 新功能） | 强烈建议 | 从 commit message 或用户描述提取；都没有时先问一句 |
| 交接卡（W1）/ 优化方案（W2） | 工作流中必需 | 读取 `shared/report-templates/handoff-card.md` 格式的交接卡 |
| 完整源码树 | 可选 | 没有时只做 diff 内审查 + 推断，风险写入报告 |

**硬件文档检索**：审查项需对照 SoC/外围器件 datasheet/TRM/spec（寄存器偏移与位域、复位值、上下电时序、Pinmux、勘误）核实时，优先委派 `elinux-devkit:datasheet-lookup` 子代理，把待核对项与文档路径交给它，主会话不整读手册 PDF。

## 第 1 步：确定审查模式

| 模式 | 触发 | 重点 |
|---|---|---|
| 完整审查 | 用户直接要求 review 代码/patch | 七维度全覆盖 |
| 修复审查（W1 阶段 3） | 交接卡 + 修复补丁 | 根因是否消除；是否引入新问题；改动是否最小 |
| 优化审查（W2 阶段 3） | 优化改动 | 优化是否破坏正确性、并发安全、错误路径；测量假设是否成立 |
| 自检（W3 阶段 2） | driver-dev 交付前 | 按 `references/checklist.md` 逐项过（含团队约定核对）；**问题直接改代码，报告只列修正项**；仍须按质量门禁统计遗留问题并给出得分/判定、写独立评分记录（含本轮修改点与原因）；预期告警不得通过重命名 GPIO 属性"修复" |
| commit 模式 | git 仓库 + 可选 commit-id（"审查上个提交"、"review HEAD"） | 脚本驱动上下文收集 + 通用审查要点；见下方"commit 模式"节 |

## 第 2 步：静态检查

```bash
# 只有 patch / 源文件时（checkpatch，无需编译）
bash scripts/run_static_checks.sh -p <patch文件> [-k <内核目录>]
bash scripts/run_static_checks.sh -f <源文件>...

# 有内核目录 + 模块目录时（checkpatch 全模块 + sparse/smatch，会触发编译）
bash scripts/run_static_checks.sh -d <模块目录> -k <内核目录> [-s]
```

- `-p / -f / -d` 三选一；`-k` 提供 checkpatch.pl 与编译环境
- 只有 patch 时：checkpatch `--strict` 即可运行（需要内核目录中的 checkpatch.pl，或 PATH 中的 checkpatch.pl）
- 有内核目录 + 模块目录时：追加 sparse（C=2）、smatch；完整 W=1 构建检查用 elinux-driver-dev 的 `check_driver.sh`，不重复执行
- **机器可读证据**：脚本把每个工具的命令、**退出码**、日志、error/warning 计数写成 `OUTDIR/check-result.json`（schema `elinux-devkit/check-result/v1`）；sparse/smatch 的 make 退出码非 0 即失败（即使日志无 warning 文本）；未安装或被 `-s` 跳过的检查记为必需检查未运行（`complete=false`），门禁阻断。第二次运行加 `-B <上一轮>/check-result.json` 比较 baseline，只把 `new` 计入红线/扣分，`existing` 为存量。
- 工具输出**逐条人工确认**后并入问题清单（误报剔除，真问题定级）；脚本已自动扣除团队约定的预期告警（`oem` 前缀未登记、`-gpio` 单数 deprecated）并生成 `OUTDIR/filtered/` 精简日志，**读精简日志即可**，勿把预期告警当问题；未运行的工具在报告"静态检查结果"表中写明原因与人工替代项，但**未运行就是证据缺口 → 不能绿色**。
- 质量门禁计数只从 check-result 的 `new` 读取：W=1 编译 **Error / Warning**、新增非预期静态 **Error / Warning**（预期告警已扣除、存量已由 baseline 排除）。**W=1 编译 Warning 与静态 Warning 都命中红线并 −2/条**。同一工具告警若已定级为人工问题，只在缺陷级别计一次，**不得**再计入静态 Warning（二选一）。
- 本脚本不运行 W=1 编译，check-result 的 `coverage.compile=false`，单独当证据会被 `quality_gate.py` 阻断；完整门禁需同时提供 elinux-driver-dev `check_driver.sh` 生成的覆盖 W=1 的 check-result（`--check-report` 可重复，按问题指纹去重）。
- 无执行能力时：把命令交给用户，人工按 checklist 完成全部维度；**没有 check-report 时结论只能是"未验证（强制阻断）"**，不得写绿色/100 分
- Windows + `build_host` 远程模式时：run_static_checks.sh 三种输入模式均经 `shared/scripts/elrun.py` 在服务器执行（`python $KIT_ROOT/shared/scripts/elrun.py skills/elinux-code-review/scripts/run_static_checks.sh -k <KDIR> -p <PATCH> -o <Samba导出内日志目录>`；路径自动换算），`-o` 指到 Samba 导出内以便本地读日志；无 `build_host` 时按原方式本机执行。把 `OUTDIR/check-result.json` 传回本地作为门禁证据

## 第 3 步：七维度人工审查

补充查看源码时，有 codegraph 索引则优先符号级查询，遵循 elinux-kernel-analyze 的导航纪律（返回源码视同已读、不整读文件）；**commit 模式除外**（信息只来自其脚本输出）。

按 `references/checklist.md` 逐维度过。每个维度的深入模式库：

| 维度 | 深入参考 |
|---|---|
| 正确性（逻辑、API 语义、版本匹配） | checklist 第 1 节 + elinux-driver-dev `kernel-api-compat.md` |
| 并发与锁 | `references/concurrency-pitfalls.md`；锁的选择规则见 elinux-bug-analysis `lockdep.md` 第 3.3 节 |
| 资源与错误路径 | `references/error-path-patterns.md` |
| 安全（用户态拷贝、边界、整数溢出） | `references/security-checks.md` |
| 性能 | checklist 第 5 节（热路径打印、锁粒度、不必要的拷贝/延时） |
| 可维护性 | `shared/coding-style.md` + checklist 第 6 节 |
| 上游可接受性 | `references/upstream-submission.md`（vendor 标准时跳过上游礼节，仍查提交信息质量） |

审查 diff 时的定位规则：

- 问题在**新增/修改行**：正常定级
- 问题在**未修改的既有代码**：与本次改动相关（如改动暴露了既有竞态）→ 正常定级并注明"既有问题，本次改动触发"；无关 → 最多 Suggestion，不阻塞合入结论
- 修复补丁：额外检查"错误修复"清单（bug-pattern-library.md），例如用 `if (!ptr) return` 规避初始化顺序、用 msleep 掩盖竞态、关闭 lockdep 消除告警

## 第 4 步：定级与报告

按 `shared/report-templates/review-report.md` 输出完整报告：

**落盘位置**：完整审查报告 Markdown/HTML 统一写入项目根 `eldk-output/reports/code-review/`（`<主题>-review-report.md` / `.html`；见 `shared/output-layout.md`）。commit 模式的 `@report` 固定为 `eldk-output/reports/code-review/commit/review-<short>.txt`，由 `prepare.py` 创建目录并给出绝对路径；不要写到仓库根。

- 问题按级别排序，同级按文件:行号排序；编号 C1/M1/m1/S1
- 每条问题含：位置、类别、描述（触发条件）、后果、修改建议（diff 形式）
- "检查维度覆盖"表七行必须填全，未覆盖的维度写明原因
- **先取得验证证据，再执行质量门禁：证据驱动 + 红线一票否决 + 确定性扣分制**（完整规则见 `shared/quality-gate.md`）：
  - **验证证据（前提，必须 100% 满足）**：`quality_gate.py --check-report <check-result.json>` 指向本轮检查脚本生成的真实 check-result：`complete=true`、`coverage.compile` 与 `coverage.static` 均为 true、所有必需检查退出码为 0、`new` 中的 error/warning 为 0。缺证据、未运行、未知、失败 → **强制阻断、未验证**；不得用分数抵消，也不得"先合入再修"。
  - **红线一票否决**：① `W=1` 编译 Error=0 且新增 Warning=0，`checkpatch` / `sparse` / `smatch` 等经 `filter_expected.py` 扣除团队预期告警、baseline 排除存量后新增非预期 Error/Warning = 0；② `Critical = 0` 且 `Major = 0`。**自动门禁不支持 Major 豁免**（`--waived-major` / `--waiver-by` 已禁用，Major 永远红线；人工审批走独立流程，不改变本工具判定）。
  - **确定性扣分（100 分制，下限 0）**：Critical −40/条、Major −15/条、Minor −3/条、Suggestion −1/条、新增编译 Warning −2/条、新增静态 Warning −2/条；非预期静态 Error 与 W=1 编译 Error 只触发红线、不另扣分。**静态告警二选一**：若一条工具告警已定级进问题清单，只按该级别计一次，不得再算进新增静态 Warning。
  - **评分区间**：证据完整且红线未命中时 **≥85 分 → 绿色通道（可合入仓库）**；**70–84 分 → 带病提醒（建议清理后再合入，非阻断）**；**<70 分、命中红线或证据不足 → 强制阻断（严禁入库）**。
- 运行 `python $KIT_ROOT/shared/scripts/quality_gate.py --check-report <check-result.json> --critical <n> --major <n> --minor <n> --suggestion <n> --stage <stage> --target <被评对象> --reviewer <评审人>`；检查计数只来自 check-report，**不接受手工 `--static-warnings` / `--compile-errors` 等**。当前检查脚本只产静态证据时，还要追加覆盖 W=1 编译的 `check_driver.sh` check-result（`--check-report` 可重复）。**不要加 `--no-record`**。报告必须写出：证据路径/摘要与缺口、红线是否命中及原因、扣分算式、最终得分、三档判定，并填审核模板的"质量门禁"表
- **每轮评分留痕（强制）**：评分命令自动生成独立记录 `record.path`（默认 `<项目根>/eldk-output/score-records/<stage 目录>/round-NNNN_<UTC时间>_<随机ID>.json`，独占新建，后续轮次绝不覆盖旧记录；stage 目录名含原文哈希，并发/不同 stage 不撞号）。用 `--stage <w1_review / w2_review / w3_self_check / commit_review / ...>`、`--target <源文件/patch/commit>`、`--reviewer <评审人>` 标注本轮；报告"评分记录"栏必须写 `record.path` 与 `第 N 轮`。记录含环境、check-report 证据摘要（路径/sha256/complete/coverage/gaps）、分数、扣分项明细、红线状态及 `modifications`
- **修改留痕（强制）**：凡本轮修改了代码，每个修改点都要给一组 `--change "<修改点>"` + `--reason "<修改原因>"`（成对、数量相等），并用 `--files a.c b.h` 列出本轮修改文件；它们随该轮评分记录写入 `modifications[].{point, reason, files}` 和 `changed_files`。首轮只评审无修改时可为空；禁止用一句笼统的"修复问题"代替修改点与原因
- 总体评价三选一：**绿色通道（可合入仓库） / 带病提醒（建议清理后再合入） / 强制阻断（严禁入库）**；没有 check-result 或证据不完整时写 **"未验证（强制阻断）"** 并列出待执行命令，不得写绿色/100 分，不得省略红线状态与得分
- 有值得肯定的设计时写"亮点"，不要只输出问题

**HTML 报告（需用户确认）**：报告输出前，询问用户"是否需要将报告输出为 HTML（1920×1080 翻页版）？"。用户确认后，**先按报告模板写 Markdown，再用 `shared/scripts/md2deck.mjs` 转 HTML**（`node $KIT_ROOT/shared/scripts/md2deck.mjs <md> <out.html>`；每个 `##` 一页，溢出按回执提示精简/拆页）。**不要手写整份翻页 HTML**（样式、翻页与四套风格由脚本内嵌，无需查阅规范文件）。命名 `<主题>-review-report.html`，对话中只保留合入结论 + Critical/Major 条目摘要 + 报告路径；用户拒绝或不明确要求时，默认 Markdown，不生成 HTML。用户在请求中已明确要求 HTML 时不再询问，直接生成。commit 模式不询问、不生成 HTML。

## 第 5 步：工作流衔接

| 场景 | 动作 |
|---|---|
| W1：强制阻断 | 命中红线、证据不足或得分 <70：结论"强制阻断（严禁入库）"，生成交接卡退回 elinux-driver-dev 修正（编排层最多回退 2 次）。每轮修正后重跑检查并重新评分（`--check-report <新 check-result> --stage w1_review --change ... --reason ... --files ...`，生成新的独立记录）；同时用 `shared/scripts/loop_guard.py record --stage w1_review` 记录本轮修改与验证结果，防连续同错死循环 |
| W1：带病提醒 | 红线未命中且 70–84 分：可继续汇总，但交接卡必须记录"带病提醒 + 得分 + 清理建议"，由负责人决定是否先清理后再合入 |
| W1：绿色通道 | 红线未命中且 ≥85 分：生成交接卡（审查结论 + 红线状态 + 质量门禁得分 + 遗留 Minor/Suggestion 清单），交回 el-router 汇总；需外发时先跑 `shared/scripts/export_audit.py` |
| W2：通过标准 | 红线未命中且得分 ≥70（≥85 绿色通道 / 70–84 带病提醒）；强制阻断则退回修正。交接卡注明红线状态、得分、正确性/并发结论与清理建议，交回 optimize 做验证方案 |
| W3 自检：发现问题 | 直接在代码中修正，报告只列修正项；对最终遗留问题给出证据摘要、红线状态、门禁得分与判定，并附本轮 `record.path`；**无遗留问题也不能预填 100/100**——必须重跑检查、用 `quality_gate.py --check-report` 得到真实回执后才能写"绿色通道（{{score}}/100，红线未命中）"，并附 check-report 路径与评分记录路径；没有证据时写"未验证（强制阻断）" |

## commit 模式（git 提交审查）

输入为 git 仓库 + 可选 commit-id。`$S` = 本技能 `scripts/commit` 目录。适用于代码、Linux 内核、Yocto layer 仓库。

### 硬约束（强制）

1. **不读无关文件。** 信息只来自脚本输出。不用 Read/Grep/Glob 浏览仓库，不整读文件，不读文档和构建产物。关联只扩展一层。
2. **读取关联内容不询问用户。** 唯一需要询问的情况：stage 输出 `WARN: 疑似敏感文件`。
3. **只在本地操作。** 禁止 push、--amend、--no-verify，禁止修改 .gitignore。add/commit 只能通过 auto_commit.sh 执行。指定 commit-id 模式下不执行任何修改仓库的命令。hook 失败则报告原因并停止，不绕过 hook。
4. **节省 token。** 不复述 diff，不输出计划或中间推理，不创建 todo。已获取的内容不重复获取。多个片段合并到一次 show_at 调用中读取。只为判断某个具体疑点补充上下文；没有疑点就不补充。

> 本节与本体其他补上下文方式冲突时，以本节为准（commit 模式信息只来自脚本输出，两套纪律不混用）。审查标准（upstream/vendor）由 prepare.py 的 type 与 el-project-context 的 review.style 推定并在报告写明，不再单独询问。

### 流程

1. 执行 `python $S/prepare.py [commit-id]`（Windows 用 `python`，其他平台 `python3`；下同）。
   - commit-id 取自用户参数/消息；没有则不传。
   - 输出 `ERROR`：转告用户并停止。
   - 输出 `@next auto-commit`：依次执行
     1. `bash $S/auto_commit.sh stage`
     2. 根据输出的 diff 写提交信息：风格参照 @recent（内核 `subsys: xx`，Yocto `recipe: xx`，其他 `type(scope): xx`）；标题 ≤72 字符，空一行后列要点；不编造改动动机
     3. `bash $S/auto_commit.sh commit - <<'EOF' … EOF`。hook 失败报告并停止，不绕过
     4. `python $S/prepare.py --after-commit`（不输出 diff，复用第 1 步的 diff）
2. 解析 pack 输出：`@meta`、`@report`（报告路径）、`@related`、`@checkpatch`、`@checkreport`（prepare.py 生成的 check-result.json 路径，只覆盖 checkpatch）、`@diff`。
   - `@checkreport` 的 `coverage.compile=false`，单独传给 `quality_gate.py --check-report` 会被阻断（缺 W=1 编译证据）。要绿色结论还需用多次 `--check-report` 追加覆盖 W=1 编译/静态检查的 check-result（如对模块运行 `check_driver.sh` 的输出）；没有完整证据时报告只能写"未验证（强制阻断）"。
   - type=kernel：读 `references/commit-review/kernel.md`
   - type=yocto 或 mixed：读 `references/commit-review/yocto.md`
   - type=code：不需额外读取
3. 按需补充上下文（只针对具体疑点）：
   - `refs`：本次删除或改签名的符号在 diff 之外的残留引用（已附该行内容），逐条判断兼容性，一行不够再读片段
   - `dangling`：被删除文件仍被引用，通常是问题
   - `include?` / `pair?`：只在 diff 用到其中定义时查看
   - Yocto 关联文件（require、inherit、base-recipe、bbappend）：不整读，用 `-g` 按 diff 涉及的变量/函数名定位
   - `[truncated]` / `[budget reached]`：只在剩余部分可能有问题时按提示命令获取
   - 读片段：`python $S/show_at.py <commit> a.c:120 b.h:10-40` 或 `python $S/show_at.py <commit> -g 'SRC_URI|DEPENDS' x.bb y.inc`
   - codegraph / kernel-analyze（会话中有时）：只查 refs 和 touched 中的符号，不导出全图；head=no 或 wt=dirty 时结果只用于定位，内容用 show_at 核对
   - 以 `#` 开头的行是未覆盖项，写入报告
4. 审查要点：复用本技能七维度 checklist（逻辑错误、边界/空指针/溢出、资源泄漏与错误路径、并发、接口兼容与调用点同步、安全、调试残留、测试覆盖）；kernel 类型同时适用预期告警规则。
5. 用 Write 写入 `@report`，格式见 `shared/report-templates/commit-review-report.md`；先运行 `python $KIT_ROOT/shared/scripts/quality_gate.py --check-report <@checkreport 路径> [--check-report <覆盖 W=1 的证据>] --critical <n> --major <n> --minor <n> --suggestion <n> --stage commit_review --target <sha> --reviewer <评审人>`，用回执填质量门禁（红线是否命中及原因、证据摘要、扣分算式、得分、三档判定）以及本轮 `record.path` / 轮次。**自动门禁不支持 Major 豁免**（没有 `--waived-major`/`--waiver-by`）；证据不足时写"未验证（强制阻断）"。写完对话最多回 4 行。

### 远程执行说明

commit 模式脚本是 python+git，在仓库所在机**本地执行**（Windows 本地 git 可用，不走 build_host）。**Windows + Samba 场景必须用 `prepare.py --no-checkpatch`**（checkpatch 子进程在 Samba 挂载的内核树上会失败，脚本已加 win32 防护跳过）；此时**不会生成 `@checkreport`**，不能绿色。需要 checkpatch 时按 `shared/remote-execution.md` 经 SSH 在服务器执行，把 checkpatch 输出/退出码交给 `check_result.py build`（或直接对目标模块运行 `check_driver.sh` 生成 check-result.json）后传回本地作为门禁证据；仍无完整证据时报告写"未验证（强制阻断）"，不得写通过。

## 禁止事项

- 不要输出没有触发条件的"疑似问题"凑数
- 不要把风格偏好（命名、空行、注释措辞）定为 Major 以上
- 不要审查没看到的代码并假装看到了（用"风险与假设"）
- 不要在修复审查中要求顺手重构（最小改动原则，重构建议单列为 Suggestion）
- 不要忽略 commit message / Fixes 标签 / binding 缺失（upstream 标准下这些是 Major）
- 不要对同一补丁重复全量审查（回退修正后只审增量，除非改动波及已审结论）
- 不要省略红线状态、质量门禁得分或三档判定；不要用高分抵消红线，也不要为凑分或规避否决而改变问题级别
- 不要跳过评分记录（正式评审禁止 `--no-record`）或覆盖旧记录；修改代码的轮次必须逐项写清修改点与修改原因，不能只写"已修复"
- 不要在没有 check-report（或证据不完整）时写绿色通道、100 分、"已按 checklist 自检通过"；不要手工填写 `--static-warnings` / `--compile-errors` / `--compile-warnings` / `--static-errors`；不要用 `--waived-major` / `--waiver-by` 解除 Major（参数已禁用，Major 永远红线）
- 不要把团队约定导致的预期告警（oem 前缀、-gpio 单数）定为问题，或在 W3 自检中通过重命名 GPIO 属性消除它们

## 共享资源位置

套件根目录（KIT_ROOT）按以下顺序确定：

1. 环境变量 `EL_KIT_ROOT`
2. `.embedded-kit.yaml` 中的 `kit_root`
3. 本文件所在目录的上两级目录

共享模板位于 `KIT_ROOT/shared/`；HTML 报告用 `KIT_ROOT/shared/scripts/md2deck.mjs` 生成（说明见 `KIT_ROOT/shared/scripts.md`）。
