# 输出目录规范：非代码产物统一放 `eldk-output/`

> 适用于套件全部技能与脚本产生的**非代码产物**。优先级高于各技能里旧的示例路径；各 SKILL.md 的默认路径与本规范冲突时，以本规范为准。

## 1. 根目录

- 所有报告、手册、图表、评分记录、日志、审批清单、面试手册、专利草稿等**统一写入项目根目录（git 顶层目录；非 git 时为当前工作目录）下的 `eldk-output/`**。
- 目录不存在时由生成方自动创建；不得把文档产物散落在仓库根目录、当前目录根或 `.archify/`。
- 用户明确指定了其他输出路径时，以用户指定为准；未指定则按本规范。
- `eldk-output/` 是本地生成物，**不是源码**；建议加入 `.gitignore`（commit 审查脚本会自动把它加入本仓库的 `.git/info/exclude`，避免被自动提交）。

## 2. 代码例外

- 实际源码按工程真实目录原位输出/修改：驱动 `drivers/...`、DTS `arch/<arch>/boot/dts/...`、binding `Documentation/devicetree/bindings/...`、SoC 驱动 `sound/...` 等。**不要把源码放进 `eldk-output/`**。
- 不能直接应用到源码树的独立补丁、diff 包放 `eldk-output/patches/`。
- 工程配置 `.embedded-kit.yaml`、个人配置 `.embedded-kit.user.yaml` 不是输出产物，仍按原约定位置存放（项目根 / `~/.config/embedded-kit/`）。

## 3. 子目录约定（按用途）

在 `eldk-output/` 下按实际目的分子目录；以下是推荐名，新用途可新增目录，但**必须仍在 `eldk-output/` 下**。

| 子目录 | 放什么 |
|---|---|
| `eldk-output/reports/code-review/` | 代码审查 Markdown / HTML 报告；commit 审查报告放 `.../code-review/commit/review-<short-sha>.txt` |
| `eldk-output/reports/bug-analysis/` | 故障分析报告（Markdown / HTML） |
| `eldk-output/reports/code-optimize/` | 性能优化报告、基线/测量汇总 |
| `eldk-output/reports/kernel-analyze/` | 内核源码分析报告（Markdown / HTML） |
| `eldk-output/reports/bsp-bringup/` | BSP bring-up 报告、本板差异清单 |
| `eldk-output/reports/driver-dev/` | 驱动交付说明、设计说明、测试方案 |
| `eldk-output/reports/`（根下） | el-router 汇总报告等跨技能通用报告 |
| `eldk-output/manuals/` | 用户手册、操作手册（如套件 manual HTML） |
| `eldk-output/diagrams/<YYYYMMDD-HHMMSS>-<slug>/` | el-archify 的 candidate、HTML explainer、deck、SVG、delivery/finalize 回执、browser-check 证据 |
| `eldk-output/score-records/<stage>/round-NNNN_<UTC时间>_<随机ID>.json` | quality_gate 每轮独立评分记录（隐含默认 `--record-dir eldk-output/score-records`） |
| `eldk-output/loops/` | loop_guard 状态 `.loop.json`、`loop-history.md` 等迭代追踪 |
| `eldk-output/audit/` | export_audit 的审批清单 / 脱敏自检报告 |
| `eldk-output/evals/` | 行为回归输出、评测 prompts（如 `evals/behavior/`、`evals/prompts/`） |
| `eldk-output/patents/` | 专利交底书、权利要求草稿（`patent_mode: strict` 下仍禁止落盘） |
| `eldk-output/interviews/` | 面试题手册 HTML / XLSX / Markdown |
| `eldk-output/logs/` | 需要保留的 checkpatch / sparse / smatch / 构建 / 调试日志（临时日志可放系统临时目录） |
| `eldk-output/patches/` | 独立交付的 patch / diff 文件 |

目录内文件名沿用各技能原有命名（例如 `<主题>-review-report.html`、`<主题>-bug-report.html`、`<主题>-optimize-report.html`）。同一主题 Markdown 与 HTML 放同一子目录，HTML 由对应 Markdown 经 `md2deck.mjs` 生成。

## 4. 各技能默认落点

| 技能 | 非代码产物落点 |
|---|---|
| `elinux-code-review`（完整/修复/优化） | `eldk-output/reports/code-review/<主题>-review-report.md` 与同名 `.html`；评分记录自动在 `eldk-output/score-records/` |
| `elinux-code-review`（commit 模式） | `eldk-output/reports/code-review/commit/review-<short>.txt`（prepare.py 的 `@report` 给出绝对路径） |
| `elinux-driver-dev` | 交付说明 `eldk-output/reports/driver-dev/<主题>-driver-delivery.md`；源码按真实目录 |
| `elinux-bug-analysis` | `eldk-output/reports/bug-analysis/<主题>-bug-report.md` 与 `.html` |
| `elinux-code-optimize` | `eldk-output/reports/code-optimize/<主题>-optimize-report.md` 与 `.html`；测量附件同目录 |
| `elinux-kernel-analyze` | `eldk-output/reports/kernel-analyze/<主题>-kernel-report.md` 与 `.html` |
| `bsp-bringup` | `eldk-output/reports/bsp-bringup/<主题>-bringup.md`（DTS/defconfig 按真实源码目录） |
| `el-archify` | `eldk-output/diagrams/<YYYYMMDD-HHMMSS>-<slug>/` |
| `elinux-patent-writer` | `eldk-output/patents/`（仅用户明确要求时；strict 不落盘） |
| `elinux-interview-designer` | `eldk-output/interviews/` |
| `el-router` | 汇总报告 `eldk-output/reports/`；各阶段产物指向上述子目录 |

## 5. 执行要求

1. 生成任何非代码文档前，先创建目标子目录：`mkdir -p eldk-output/<purpose>`（Windows：`New-Item -ItemType Directory -Force`）。
2. 交付时在回复末尾给出产物相对/绝对路径（优先绝对路径），不要只说文件名。
3. 不要把 `eldk-output/` 里的自动产物当成源码提交或送入 `auto_commit.sh stage` 的提交范围；commit 审查脚本已将其加入 `.git/info/exclude`。
4. 输出物需要外发时，仍按 `shared/permissions.md` 与 `export_audit.py --manifest eldk-output/audit/<清单>.md` 执行人工审批。
