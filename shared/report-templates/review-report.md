# 代码审查报告模板

> 由 elinux-code-review 使用。问题按严重级别排序，同一级别内按文件和行号排序。
> 质量门禁规则见 `shared/quality-gate.md`；本模板的"审查结论"必须由 `quality_gate.py --check-report <check-result.json>` 的真实输出驱动。
> 模板里的 `{{...}}` 是占位符，必须用命令回执/真实日志代入；**不要预填 100 分、绿色通道或"未发现问题"**。

---

## 审查结论

**总体评价**：{{quality_gate 输出的三档之一：绿色通道（可合入仓库） / 带病提醒（建议清理后再合入） / 强制阻断（严禁入库）；无 check-result 时写"未验证（强制阻断）"}}
**验证证据**：`{{check_report_path}}`（sha256 `{{...}}`，generated_at `{{...}}`，complete={{true/false}}，coverage compile={{true/false}} / static={{true/false}}）
**门禁命令**：`python shared/scripts/quality_gate.py --check-report {{check_report_path}} --critical {{n}} --major {{n}} --minor {{n}} --suggestion {{n}} ...` → 退出码 {{0/1/2}}
**红线门禁**：{{未命中 / 命中（原因：...） / 证据不足（缺口：...）}}
**量化评分**：{{score}}/100（以 quality_gate 的 `score` 字段为准；算式见下）
**评分记录**：`{{record_path}}`（{{stage}} 第 {{round}} 轮，独立文件，不覆盖历史）
**问题统计**：🔴 Critical {{n}} · 🟠 Major {{n}} · 🟡 Minor {{n}} · 🔵 Suggestion {{n}}
**静态检查（来自 check-result 的 `new`）**：W=1 编译 Error {{n}} / 新增 Warning {{n}} · 静态新增 Error {{n}} / 新增 Warning {{n}}；团队预期告警已扣除 {{n}} 条，baseline 存量 {{n}} 条（不计入红线/扣分）
**审查范围**：{{文件列表 / commit 范围}}，基线 {{内核版本}}，审查标准 {{upstream / vendor}}

## 质量门禁：注意证据，再由红线一票否决 + 确定性扣分

| 轨道 | 规则 | 本次结果 |
|---|---|---|
| 验证证据（前提） | `--check-report` 指向检查脚本生成的真实 check-result：`complete=true`、`coverage.compile` 与 `coverage.static` 均为 true、所有必需检查退出码 0；缺证据/未运行/未知 → 强制阻断，不能绿色 | {{通过 / 证据不足：...}} |
| 红线·编译与静态检查 | `W=1` 编译 Error=0 且新增 Warning=0；`filter_expected.py` 过滤团队预期告警、baseline 排除存量后，新增非预期静态 Error/Warning = 0 | {{通过 / 不通过：...}} |
| 红线·审查缺陷 | Critical=0 且 Major=0；**自动门禁不支持 Major 豁免**，任何 Major 永远阻断 | {{通过 / 不通过：C1、M1}} |
| 确定性扣分 | `max(0, 100 − 40×Critical − 15×Major − 3×Minor − 1×Suggestion − 2×新增编译 Warning − 2×新增静态 Warning)` | {{max(0, …) = n}}/100 |
| 评分区间 | 证据完整且红线未命中：≥85 绿色通道；70–84 带病提醒；<70 或命中红线/证据不足 强制阻断 | {{结论}} |

> 复现命令：`python shared/scripts/quality_gate.py --check-report <check-result.json> --critical <n> --major <n> --minor <n> --suggestion <n> --stage <stage> --target <被评对象> --reviewer <评审人>`。
> 检查计数（编译/静态 Error/Warning）只来自 check-result；`--static-warnings` / `--compile-errors` / `--waived-major` / `--waiver-by` 等参数已禁用，传入即参数错误。
> 每轮评分单独记录：默认写入 `<项目根>/eldk-output/score-records/<stage 目录>/round-NNNN_<UTC时间>_<随机ID>.json`，stage 目录名含原文哈希，并发/不同 stage 不会撞号。修改代码的轮次须逐项提供 `--change` / `--reason` 并用 `--files` 列出修改文件；`record_path` / `stage` / `round` 取自该命令回执，不得覆盖旧记录。
> 没有 `--check-report` 或证据不完整时，**不得给出绿色通道/带病提醒**；报告写"未验证（强制阻断）"并列出待执行命令。

## 严重级别定义

| 级别 | 含义 | 扣分 | 门禁含义 |
|---|---|---|---|
| 🔴 Critical | 崩溃、内存破坏、安全漏洞、死锁、数据丢失 | −40/条 | 命中红线；强制阻断，严禁入库 |
| 🟠 Major | 功能错误、竞态、资源泄漏、错误路径缺陷、API 误用 | −15/条 | 命中红线；自动门禁不支持豁免 |
| 🟡 Minor | 编码规范、可读性、非关键的冗余 | −3/条 | 扣分，用于区分评分区间 |
| 🔵 Suggestion | 更优写法、可维护性提升 | −1/条 | 扣分 |
| 新增 Warning（编译/静态） | check-result 的 `new` 中尚未被分级为缺陷的 Warning | −2/条 | 同时命中红线 |

> 非预期静态 Error 与 `W=1` 编译 Error 只命中红线，不另设扣分项。
> **静态告警与人工缺陷二选一**：一条工具告警若确认为真实代码问题并已定级进问题清单，就只按该级别计一次，**不得**同时算成静态 Warning；未定级的告警只计入静态检查桶（check-result 的 `new.static.warnings`）。禁止"已并入 m1/m2 又单列 static warning"的重复扣分。

## 问题清单

### 🔴 [C1] {{问题标题，例如：中断在私有数据初始化前注册}}

- **位置**：`{{drivers/xxx/xxx.c}}:{{123}}`
- **类别**：{{正确性 / 并发 / 资源 / 错误路径 / 安全 / 性能 / 可维护性 / 上游}}
- **描述**：{{问题是什么，在什么条件下触发}}
- **后果**：{{会导致什么}}
- **修改建议**：

```diff
{{建议的改动}}
```

### 🟠 [M1] {{}}
...

### 🟡 [m1] {{}}
...

### 🔵 [S1] {{}}
...

（只列人工审查确认的问题；工具告警若未定级，只写在下方"静态检查结果"，不要在这里重复列出。）

## 静态检查结果

> 以下数字必须来自 `check-result.json` 的 `checks[]` / `new` / `existing`，并写明 check-result 路径、baseline 路径（无则写"未提供 baseline，全部按新增计"）与日志目录。
> 未运行的工具在 `checks[]` 中是 `skipped` → 门禁阻断；报告须如实写"未运行（原因）"，不得写"通过"。

| 工具 | 退出码 / 状态 | 本次新增（new） | 存量（existing） | 预期告警已扣除 | 说明 |
|---|---|---|---|---|---|
| `W=1` 编译（build_w1） | {{0 / passed}} | Error {{n}} · Warning {{n}} | {{n}} / {{n}} | — | 日志 `{{log}}` |
| checkpatch.pl --strict | {{0 / passed}} | Error {{n}} · Warning {{n}}（CHECK 也按 Warning 计） | {{n}} / {{n}} | {{n}} | 日志 `{{log}}`；告警不得同时并入问题清单 |
| sparse（C=2） | {{0 / passed / skipped}} | Error {{n}} · Warning {{n}} | {{n}} / {{n}} | {{n}} | 退出码非 0 即失败 |
| smatch | {{0 / passed / skipped}} | Error {{n}} · Warning {{n}} | {{n}} / {{n}} | {{n}} | |
| coccinelle | {{0 / passed / skipped}} | Error {{n}} · Warning {{n}} | {{n}} / {{n}} | {{n}} | make 退出码非 0 即失败 |
| dt_binding_check | {{— / skipped}} | Error {{n}} · Warning {{n}} | {{n}} / {{n}} | {{n}} | 仅 `-b` 时运行 |

> 红线计数（全部来自 check-result 的 `new`）：W=1 编译 Error {{n}} · 新增编译 Warning {{n}} · 新增静态 Error {{n}} · 新增静态 Warning {{n}}。团队预期告警与 baseline 存量不计入。
> 工具未运行时在 check-result 中为 `skipped`（`complete=false`）；写明原因和人工替代项，**本次无绿色结论**。
> `check_driver.sh` 的 `coverage.compile=true`；`run_static_checks.sh` 只覆盖静态检查，若没有同时提供 W=1 编译证据，门禁会因 `coverage.compile=false` 阻断。

## 检查维度覆盖

| 维度 | 结果 |
|---|---|
| 正确性 | {{✅ / ⚠️ 见 C1}} |
| 并发与锁 | {{}} |
| 资源与错误路径 | {{}} |
| 安全（用户态拷贝、边界、整数溢出） | {{}} |
| 性能 | {{}} |
| 可维护性 | {{}} |
| 上游可接受度（提交信息、拆分、binding） | {{}} |

## 亮点（可选）

- {{值得肯定的设计}}

## 风险与假设

- {{例如：未看到 remove 路径的代码，相关结论基于推断}}
