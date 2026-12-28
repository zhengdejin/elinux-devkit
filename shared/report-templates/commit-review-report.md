# Commit 审查报告模板

> 由 elinux-code-review 的 commit 模式使用。用 Write 写入 `eldk-output/reports/code-review/commit/review-<short-sha>.txt`（prepare.py 的 `@report` 给出确切路径，不再写仓库根目录）。
> 行号基于目标提交；同类问题合并为一条并列出所有位置。写完后对话中最多回复 4 行：报告路径、模式及是否自动提交、各级问题数量、质量门禁结论（含得分）。
> 质量门禁规则见 `shared/quality-gate.md`；级别映射：严重=Critical、一般=Major、轻微=Minor、建议=Suggestion。
> **证据前提**：`quality_gate.py` 只认 `--check-report <check-result.json>`。`prepare.py` 会输出 `@checkreport <path>`，但它只覆盖 checkpatch，`coverage.compile=false`，单独评分会被阻断；要得到绿色结论，还须把覆盖 W=1 编译/静态检查的 check-result（如 `check_driver.sh` 的输出）一并传入（`--check-report` 可重复）。无法运行检查/没有证据时写"未验证（强制阻断）"，不得预填 100 分或绿色。

```
Commit : <full sha> (<short>)   Base: <base|empty-tree>
Mode   : auto|specified   AutoCommit: yes|no   HEAD: yes|no   Merge: no|yes(first-parent)
Author : <name> <email>   Date: <date>
Subject: <subject>
Type   : <type>   Analyzer: <prepare.py / codegraph / ...>

[概览] <2~3 句>
[上下文] 补充查看: <文件:行段，没有则写"无">；未覆盖: <# 行和工具局限>
[问题]
Critical-1 <file:line> <标题>
  问题: <描述与影响>
  建议: <修改方式，代码不超过 10 行>
Major-1 ...
Minor-1 ...
Suggestion-1 ...
（没有问题则写"未发现问题"；静态告警若未定级，只写静态检查结果，不要在这里重复列出）
[检查证据] check-report <path>（sha256 <...>，generated_at <...>，complete=<true|false>，coverage compile=<true|false> static=<true|false>，new compile errors/warnings=<n>/<n>，new static errors/warnings=<n>/<n>）；baseline <path|未提供，全部按新增计>；日志 <logdir>
[质量门禁] Critical <n> / Major <n> / Minor <n> / Suggestion <n> / 新增编译 Warning <n> / 新增静态 Warning <n>；W=1 编译 Error <n>；新增静态 Error <n>；扣分 max(0, 100 − 40×<n> − 15×<n> − 3×<n> − 1×<n> − 2×<n> − 2×<n>) = <n>/100；红线: 未命中|命中（原因）|证据不足（缺口）；判定: 绿色通道（可合入仓库）|带病提醒（建议清理后再合入）|强制阻断（严禁入库）
[评分记录] <record.path>（第 <round> 轮，stage=<stage>；每轮独立新建，不覆盖旧记录；修改轮次另含逐项修改点/原因/文件）
[豁免] 无。自动门禁不支持 Major 豁免（--waived-major/--waiver-by 已禁用），Major 永远命中红线。
[人工审批] <无；或写"业务接受 Major <n> —— 独立审批：责任人/角色、原因、日期、审批链接"。该审批不改变本工具的强制阻断结论与分数。>
[结论] 绿色通道（可合入仓库）|带病提醒（建议清理后再合入）|强制阻断（严禁入库）|未验证（强制阻断）（必须与 quality_gate 判定一致，不得另写"通过"等模糊结论）
[备注] <需要人工确认或构建验证的点；wt=dirty 时注明"工作区改动未纳入审查"；工具未运行/证据缺口逐项列出>
```

> 复现命令：`python shared/scripts/quality_gate.py --check-report <check-result.json> [--check-report <覆盖编译的证据.json>] --critical <n> --major <n> --minor <n> --suggestion <n> --stage commit_review --target <sha> --reviewer <评审人>`。检查计数只来自 check-result；不要再传 `--static-warnings` / `--compile-errors` / `--waiver-by` 等已禁用参数。
