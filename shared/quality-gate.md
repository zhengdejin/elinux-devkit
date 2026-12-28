# 质量门禁：先有验证证据，再谈红线与分数（v2）

> 适用范围：`elinux-driver-dev` 交付前自检，`elinux-code-review` 的全部模式（完整 / 修复 / 优化 / 自检 / commit），以及 W1/W2/W3 的审查关卡。
> 计算工具：`shared/scripts/quality_gate.py`；证据工具：`shared/scripts/check_result.py`。
> 输出目录：报告、检查日志、评分记录等非代码产物统一写入项目根 `eldk-output/`（评分记录默认 `eldk-output/score-records/`），完整规范见 `shared/output-layout.md`。

## 0. 先读这一节：没有本轮证据就没有绿色

质量门禁是 **fail-closed** 的：

- `quality_gate.py` 的 CLI **必须**收到 `--check-report <check-result.json>`。这个 JSON 只能由检查脚本
  （`check_driver.sh` / `run_static_checks.sh`）调用 `shared/scripts/check_result.py` 从**真实工具日志与退出码**生成。
  不传 `--check-report`、文件不存在/格式非法、检查没有真正运行、必需检查被跳过、工具退出码非 0、证据自相矛盾 → **退出 2，强制阻断**；
  不会写绿色记录，不会输出"绿色通道"。
- **不再接受模型手工填写检查计数**。`--compile-errors` / `--compile-warnings` / `--static-errors` / `--static-warnings`
  已禁用（传入即参数错误）；`--critical` / `--major` / `--minor` / `--suggestion` 是审查员对**人工审查发现**的定级计数，
  仍然通过 CLI 传入。
- 检查脚本跑不了（没有 bash、没有内核树、没有工具）时：在报告里如实写"未验证/未运行"，
  并给出待执行的命令。**不得给出绿色通道、不得写 100/100、不得声称"已按 checklist 通过"**；
  没有证据时本次门禁结论只能是强制阻断/未验证。
- 纯计算 API `quality_gate.evaluate(...)` 仍保留给单测与算术复算；它默认全 0 的 100 分只是"假设没有问题"的算术结果，
  **不是**检查通过，也不能写进正式报告的结论。

## 1. 验证证据：check-result.json

### 1.1 生成流程

```bash
# 驱动交付 / W=1 编译 + 静态检查（建议第一次先存档基线，修复后把旧结果 -B 传入只看新增）
bash skills/elinux-driver-dev/scripts/check_driver.sh -k <KDIR> -d <MODDIR> -o <OUTDIR>
bash skills/elinux-driver-dev/scripts/check_driver.sh -k <KDIR> -d <MODDIR> -o <OUTDIR2> -B <OUTDIR>/check-result.json

# 代码审查（patch / 文件 / 模块；只跑 checkpatch / sparse / smatch，不跑 W=1 编译）
bash skills/elinux-code-review/scripts/run_static_checks.sh -p <patch> -k <KDIR> -o <OUTDIR>
bash skills/elinux-code-review/scripts/run_static_checks.sh -d <MODDIR> -k <KDIR> -o <OUTDIR>

# commit 模式由 prepare.py 自动输出 @checkreport <path>（只含 checkpatch）
python skills/elinux-code-review/scripts/commit/prepare.py <commit>
```

- 两个检查脚本都会在 `OUTDIR` 写出 `check-result.json`，并把它作为 `quality_gate.py --check-report` 的输入。
- 每个检查项都在清单里显式记录：名称、类别 `compile|static`、**退出码**、日志路径、是否必需、说明、命令。
  退出码非 0 一律判失败，即使日志里没有任何 `warning:` / `error:` 文字（修复了 sparse/smatch/coccicheck make 失败仍 PASS 的问题）。
- `-s` 跳过的检查、未安装的工具、编译失败后跳过的检查，都会记为 `status=skipped` 且 `required=true` → `complete=false` → 门禁阻断。
  只有明确标记 `required=false` 的"当前模式不适用"项（例如 patch 模式下不运行 sparse）才不影响完整性。
- `filter_expected.py` 认定为团队预期的告警（`oem` 前缀未登记、`-gpio` 单数 deprecated）在解析阶段扣除，
  不计入 error/warning，单独记为 `expected_excluded`；这不豁免任何其他告警。

### 1.2 字段与判定口径

`check-result.json`（schema `elinux-devkit/check-result/v1`）关键字段：

| 字段 | 含义 |
|---|---|
| `complete` | 所有 `required=true` 的检查都已运行（不代表通过） |
| `coverage.compile` / `coverage.static` | 是否真正执行了编译类 / 静态检查类证据；两者必须都为 true |
| `counts` | 本次当前问题总数（编译/静态 × error/warning，跨工具按问题指纹去重） |
| `new` / `existing` | 相对 `--baseline` 的新增 / 存量；**未提供 baseline 时全部当前问题计入 new（保守）** |
| `checks[]` | 每项工具的 `command`、`exit_code`、`log` + `log_sha256`、`status`、原始 error/warning 计数、`expected_excluded` |
| `issues[]` / `new_issues[]` / `existing_issues[]` | 带指纹（文件+严重级别+消息，不含行号）的问题明细；行号漂移仍视为同一问题 |
| `ok` / `redline_hit` | 是否可作为绿色门禁证据；`ok = complete && 覆盖 compile+static && 无必需检查失败 && new 全 0` |
| `baseline` | 基线文件路径、sha256、生成时间；基线无效直接报错，不会静默忽略 |

口径：

- **区分四类计数**：`compile.errors`、`compile.warnings`、`static.errors`、`static.warnings`。
  它们都通过 `new` 进入门禁：编译 Error 与静态 Error 只命中红线；**新增 Warning（包括 W=1 编译 Warning）同样命中红线并 −2/条**。
  旧版"W=1 warning 记 FAIL 但门禁只认 Error"的冲突已统一为同一条规则。
- **存量不背锅**：提供 baseline 后，只有 `new` 参与红线与扣分；`existing` 只做展示。基线应与当前版本同源
  （同一模块/同一批检查项）；没有基线时会把存量算成新增，这是有意的保守行为。
- **跨工具去重**：同一问题（文件 + 严重级别 + 消息）在 W=1 编译、sparse、smatch 日志里重复出现，
  只取各日志计数的最大值计一次。审查报告里的人工定级与静态告警也必须二选一，见第 3 节。
- 只有 checkpatch 的 commit 报告 `coverage.compile=false`，单独使用会被阻断；需要把
  `check_driver.sh`（或其它覆盖 W=1 编译的 check-result）与它一起用多次 `--check-report` 传入。
  多份报告按问题指纹取最大计数去重，coverage 取并集，必需检查失败/未运行仍阻断。

## 2. 定级

沿用 `shared/report-templates/review-report.md` 的四级定义：

| 级别 | 含义 |
|---|---|
| 🔴 Critical | 崩溃、内存破坏、安全漏洞、死锁、数据丢失 |
| 🟠 Major | 资源泄漏、潜在并发竞态、错误路径遗漏、功能错误、API 误用 |
| 🟡 Minor | 可读性、魔法数字、冗余逻辑、编码规范、非关键问题 |
| 🔵 Suggestion | 命名优化、结构微调、更优写法 |

级别按**后果**定，不按修改成本定；给不出触发条件的问题不计分，写入"风险与假设"。

## 3. 合入硬门禁：红线一票否决（必须 100% 满足）

以下任一条不满足 → **强制阻断、严禁入库**，与最终得分无关，也不得"先合入再修"。

### 3.1 编译与静态检查

- `W=1` 编译 **Error = 0**，且**新增 Warning = 0**；
- `checkpatch` / `sparse` / `smatch` / `coccicheck` 等：经 `filter_expected.py` 扣除团队预期告警、
  经 baseline 排除存量后，**新增非预期 Error = 0 且新增 Warning = 0**；
- 所有 `required=true` 的检查必须真正运行且退出码为 0；未运行/未知/被跳过 → 阻断。
- 只统计本次新增问题；团队预期告警不计入红线，也不计入扣分；存量问题由 baseline 排除，不按新增扣分。

### 3.2 审查缺陷清零

- `Critical = 0` 且 `Major = 0`；
- **自动门禁不支持 Major 豁免**：`--waived-major` / `--waiver-by` 已被禁用，传入即参数错误；
  Major 永远命中红线，不因任何字符串"签字"解除。
- 如果业务上确实要接受某个 Major，必须走**本工具之外的独立人工审批**（由模块负责人/代码所有者书面批准，
  记录责任人、角色、原因、日期与审批链接）。该审批既不会让 `quality_gate.py` 给出绿色或 0 退出码，
  也不会修改本工具的分数；报告仍须如实写"强制阻断"。不要把模型生成的姓名/字符串当审批。

> 编译/静态检查、人工审查缺陷、验证证据三者必须同时满足；任一 Critical、Major、编译 Error、新增 Warning、
> 证据缺口出现即强制阻断。

## 4. 量化质量评分（100 分制，确定性扣分）

从 **100 分**起，按最终被评版本中**未修复**的问题逐条扣分：

| 扣分项 | 每条扣分 | 说明 |
|---|---:|---|
| 🔴 Critical 级缺陷 | −40/个 | 直接触发红线阻断；单个即扣至 60 分 |
| 🟠 Major 级缺陷 | −15/个 | 永远触发红线；不存在已豁免 Major |
| 🟡 Minor 级缺陷 | −3/个 | 可读性、魔法数字、冗余逻辑等 |
| 🔵 Suggestion 级建议 | −1/个 | 命名优化、结构微调等 |
| W=1 编译新增 Warning | −2/条 | 来自 check-result 的 `new.compile.warnings`；同时命中红线 |
| 新增非预期静态 Warning | −2/条 | 来自 check-result 的 `new.static.warnings`；同时命中红线 |

`最终得分 = max(0, 100 − 40×Critical − 15×Major − 3×Minor − 1×Suggestion − 2×编译新增 Warning − 2×静态新增 Warning)`

- **固定算式**必须带 `max(0, …)`：`max(0, 100 − 40×3 − …) = 0/100`。旧版在封顶时写
  "100 − 40×3 = 0" 的算式不成立，已修正。
- **静态告警与人工缺陷二选一，不重复扣分**：一条 checkpatch/sparse/... 告警只有两种归属——
  1. 确认是真实代码问题时，直接定级进问题清单（如 Minor/Major），只在缺陷级别计一次；
  2. 否则留在"静态检查"桶里，按 `new.static.warnings` 计一次（−2/条、红线）。
  **不得既把它并入 Minor 清单、又把它计为 static warning。** 报告模板已删除"已并入 m1/m2"的写法。
- 同一根因合并为一条，不重复扣分；同一处问题不跨级别重复计入；跨工具重复告警由 check_result 去重。
- 已被本次修改修复的问题不扣分（分数针对**当前被评版本**）；仍遗留的问题必须计入。
- `Major` 计数不包含任何豁免；自动门禁没有"已豁免 Major"这个状态。
- 非预期静态 Error 与 `W=1` 编译 Error 只触发红线，不另设扣分项。
- 不确定的问题不计分，写入"风险与假设"，不得为凑分升级或降级。
- 已修复但缺少验证的问题按"未验证"记录，不虚报为已通过。

## 5. 评分区间与门禁动作

| 评分区间 | 缺陷前提 | 门禁动作与管理意义 |
|---|---|---|
| **≥ 85 分** | 证据完整且红线未命中（Critical=0、Major=0、编译/静态门禁通过） | **绿色通道**：满足合入基本质量线，人工快速复核业务逻辑即可合入 |
| **70–84 分** | 证据完整且红线未命中 | **带病提醒**：虽无致命 Bug，但 Minor/可维护性问题较多，建议清理后再合入（非阻断） |
| **< 70 分或命中红线或证据不足** | 得分低于 70；或存在 Critical / Major / 未通过编译与静态门禁；或 check-report 不完整 | **强制阻断**：严禁入库，必须修改并重新触发审查闭环 |

- 红线优先于分数：**即使得分 ≥85，只要命中红线或证据不足也强制阻断**；<70 分即使未命中红线也强制阻断。
- 带病提醒不是红线阻断：可继续进入合入/后续流程，但报告和交接卡必须保留提醒、得分与清理建议，由负责人决定是否先清理。
- 阈值口径：**85 分及以上**为绿色通道；**70–84 分**为带病提醒；**低于 70 分或命中红线/证据不足**为强制阻断。
- 没有 check-result 或 check-result 不完整时，**没有"带病提醒"可谈**：一律强制阻断/未验证。

## 6. 工具用法与输出

```bash
# 1) 生成证据（检查脚本会打印 check-result.json 路径）
bash skills/elinux-driver-dev/scripts/check_driver.sh -k <KDIR> -d <MODDIR> -o <OUTDIR>
# 2) 正式判定：必须带 --check-report；审查缺陷计数由人工审查给出
python shared/scripts/quality_gate.py --check-report <OUTDIR>/check-result.json \
  --critical 0 --major 0 --minor 2 --suggestion 1 \
  --stage w1_review --target drivers/foo.c \
  --change "修正 clk 错误路径" --reason "旧代码把 ERR_PTR 误判为 NULL，失败路径漏释放时钟" \
  --files drivers/foo.c
# 3) 修复后重跑检查（可把上一轮 check-result 作为 -B baseline），再评分生成新记录
bash skills/elinux-driver-dev/scripts/check_driver.sh -k <KDIR> -d <MODDIR> -o <OUTDIR2> \
  -B <OUTDIR>/check-result.json
python shared/scripts/quality_gate.py --check-report <OUTDIR2>/check-result.json ...
# 4) 多份证据（例如 commit 的 checkpatch + check_driver 的 W=1/静态）
python shared/scripts/quality_gate.py --check-report <commit-check-result.json> \
  --check-report <driver-check-result.json> ...
# 5) 只读查看记录
python shared/scripts/quality_gate.py --list-records --record-dir <dir> [--stage <stage>] [--json]
```

- 扣分输入：`--critical`（−40/个）、`--major`（−15/个且红线）、`--minor`（−3/个）、`--suggestion`（−1/个）。
- 检查输入（编译/静态 Error/Warning）**只能来自 `--check-report`**；`--static-warnings` 等手工参数已被拒绝。
- 豁免：自动门禁不支持。`--waived-major` / `--waiver-by` 传入即参数错误（退出 2）。
- 文本输出：证据摘要（路径、sha256、complete/ok/coverage、缺口）、扣分算式、最终得分、红线原因/未命中、判定。
- `--json` 字段：`counts`、`deductions`、`score`、`redline_hit`、`redline_reasons`、`verdict`、`decision`、`exit_code`、
  `waiver`（恒为 `supported:false`）、`evidence`（reports/gaps/aggregated_new/coverage），写入记录后的
  `record.path` / `record.round` / `record.stage`。
- 每轮记录：默认写入 `<项目根>/eldk-output/score-records/<stage 目录>`；`--no-record` 仅用于临时复算，正式评审/自检禁止。
- 文件写入边界：`quality_gate.py` **不是只读工具**——不带 `--no-record` 时会创建评分记录；`--list-records` 只读，`evaluate()` 是纯算术 API（不做证据校验），`--no-record` 仍要求 `--check-report` 并执行证据校验/判定，只是不落评分记录。`--record-dir` 指定写入目录；不能把它当纯只读命令放进免确认白名单。
- 退出码：`0` 绿色通道；`1` 带病提醒（非阻断）；`2` 强制阻断（红线/证据不足）、参数错误、记录写入失败。
- 示例：单个 Critical → 60 分，命中红线 → 强制阻断；单个 Major（无豁免）→ 85 分但命中红线 → 强制阻断；
  一条新增静态 Warning → 98 分但命中红线 → 强制阻断；没有 `--check-report` → 退出 2，无绿色结论。

### 6.1 check_result.py 参数

```bash
python shared/scripts/check_result.py build --manifest <tools.tsv> --out <check-result.json> \
       [--baseline <上一次 check-result.json>] [--suite driver|review|commit|generic]
```

- 检查脚本负责写 `--manifest`（TSV，7 列：name/category/exit_code/log_path/required/note/command），
  一般不由模型手写；手工构造的清单也必须是真实日志与退出码，**伪造检查结果属于禁止行为**。
- `build` 退出码：0 可作绿色证据；1 证据不完整或命中红线；2 参数/IO/基线格式错误。检查脚本会把非 0 作为自身非 0 退出。
- baseline 必须是本工具生成的 check-result（schema 校验）；无效基线直接退出 2，不会当作"无存量"。

## 7. 各环节如何落地

| 环节 | 要求 |
|---|---|
| `elinux-code-review` 完整 / 修复 / 优化 | 先跑 `run_static_checks.sh`；需要 W=1 编译证据时同时跑 `check_driver.sh`（或由交付方提供）。把 check-result 传给 `quality_gate.py --check-report`，按 `shared/report-templates/review-report.md` 填"质量门禁"；结论只能是 **绿色通道 / 带病提醒 / 强制阻断** 之一；必须写明证据路径与摘要、红线是否命中及原因、扣分算式、最终得分 |
| commit 模式 | `prepare.py` 会生成只含 checkpatch 的 check-result（`@checkreport`），该报告 `coverage.compile=false`，单独评分必被阻断；要绿色必须再提供覆盖 W=1 编译/静态检查的 check-result。使用 `shared/report-templates/commit-review-report.md`；问题级别映射：严重=Critical、一般=Major、轻微=Minor、建议=Suggestion；报告必须写门禁结论、分数、证据与红线 |
| W1 / W2 审查关卡 | "强制阻断"退回修正/触发回退；"带病提醒"可继续但交接卡必须记录得分、证据与清理建议；"绿色通道"通过。回退上限遵循 workflows 与 loop_guard |
| `elinux-driver-dev` 交付前自检 | 对**自检修正后的最终代码**运行 `check_driver.sh`，把 check-result 交给门禁，并如实填写遗留问题；强制阻断就继续修正，不得宣称可交付/可合入；带病提醒可交付但必须如实标注并给出清理建议；无法运行检查时写"未验证/阻断"，不写绿色 |
| W3 自检 | 与 review 同一套门禁；报告只列修正项，但必须给出门禁结果、红线状态、得分与 check-result 路径 |

不要在对话或报告里省略红线状态、证据路径、分数或三档判定；也不要用"总体不错"替代门禁结论。
**禁止预填** 100 分 / 绿色通道 / "已按 checklist 自检通过"等未执行检查的结论；模板里的 `{{n}}` 必须由真实命令输出代入。

## 8. 每轮评分留痕（强制）

**每一轮评分都必须生成独立记录文件，后续轮次不得覆盖旧记录。**

- 默认开启：每次通过 CLI 评分都会在 `--record-dir`（默认 **项目根** 的 `eldk-output/score-records`；从项目内子目录调用也会落到项目根，
  向上查找 `.git` / `.embedded-kit.yaml` / `eldk-output` 标记）的 stage 子目录中新建
  `round-NNNN_<UTC时间>_<随机ID>.json`；文件以独占方式创建（`O_EXCL`），只新增、不回写。
- **stage 目录名带原文哈希**（如 `w1_review--<hash12>`）：`w1/review`、`w1_review`、`W1_Review` 清洗后不会再共用目录或轮次序列；
  记录里的 `stage` 字段保留原文。
- **并发唯一**：轮次号在 stage 级互斥锁（原子 `mkdir`，带超时与陈旧锁回收）内"读最大轮次 → 新建下一轮"，
  多进程并发不会得到同一个 `round-NNNN`；实测 12 个并发进程得到 12 个不同轮次。
- **畸形记录不崩**：`--list-records` 遇到非法 JSON、非对象、`round:"bad"` 等记录会跳过或在排序时降级，不抛 traceback。
- 每轮必须用 `--stage` 标明流程（建议：`w1_review` / `w2_review` / `w3_self_check` / `driver_build` / `commit_review`），
  并用 `--target` 标明被评对象（文件会自动记录 SHA256）；`--reviewer` 可记录评审人。缺省 stage 为 `review`。
- 记录（schema `elinux-devkit/quality-round/v2`）包含：
  - `environment`：捕获时间与时区、主机名、OS/平台/Python、系统用户/评审人、cwd、Git HEAD/分支/工作区状态、项目配置、被评目标及 SHA256；
  - `evidence`：本轮 check-report 的路径、sha256、generated_at、complete/ok/coverage、new/existing 计数、
    每项检查的命令/状态/退出码/日志哈希、`gaps`，以及聚合后的 `aggregated_new`；
  - `score` / `decision` / `verdict` / `redline_hit` / `redline_reasons` / `exit_code`；
  - `counts` / `deductions` / `deduction_details` / `total_deducted` / `formula` / `thresholds` / `waiver`（恒不支持）；
  - `modifications`（本轮修改点与修改原因）与 `changed_files`。
- **需要修改代码的轮次**：每个修改点用一组 `--change "<修改点>"` + `--reason "<修改原因>"`（可重复，必须一一对应且数量相等），
  并用 `--files a.c b.h` 列出本轮修改涉及的文件。修改记录写入每条 `modifications[].{point, reason, files}` 及顶层 `changed_files`。
  首轮只评审、不做修改时可省略（记录为 `[]`）。
- 临时复算可用 `--no-record`，但不得用于正式评审/自检轮次；记录写入失败按评分失败处理（退出码 2），修复后重评并生成新记录，不能重写旧文件。
- 旧版 v1 记录仍可通过 `--list-records` 查看（按原有 `stage` 字段过滤），不会被删除或覆盖；v2 新记录使用 schema v2 与带哈希的 stage 目录。

## 9. 残余限制（必须如实告知用户）

- 门禁的"真实证据"来自检查脚本生成的 check-result。工具能校验 schema、计数与明细一致、退出码非 0、必需检查完整，
  但**不能从密码学上证明日志确实由真实工具产出**；模型/操作者仍然可以伪造日志文件。需要强审计时由 CI 在受控环境重跑检查并比对。
- 没有 `--check-report` 时 CLI 直接阻断；这会把"暂时无法运行检查"的环境变成不可绿色，这是有意的 fail-closed 取舍。
- baseline 用于排除存量；它必须与当前代码同源、由同一套检查项生成。换基线或换检查项可能把存量算成新增（更保守）或反之，报告应写明基线来源。
- 自动门禁不支持 Major 豁免；需要例外时走独立人工审批，并且本工具仍报强制阻断。不要把审批文本写进 waiver 参数。
- 证据没有强制的时间戳/目标哈希绑定策略；请在本轮代码最终修改后重跑检查，并在报告中写清 `generated_at` 与 check-report 的 sha256。
