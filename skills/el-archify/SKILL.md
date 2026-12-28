---
name: el-archify
description: 套件内画图与一页报告的入口（基于第三方 archify）。当用户要求画架构图、时序图、流程图、状态机、调用链图、ER 图、数据流图、时间线、瀑布图，或要求"做成一页"、"用页面讲"、"做一页报告"、"可视化一下"时使用；el-router 在 W1/W2/W3 收尾询问后用户同意也走这里。产出经校验的 HTML 图、explainer 一页报告，以及 1920×1080 翻页 deck。
---

# el-archify：画图 / 一页报告 / 翻页 deck

## 覆盖声明（优先级最高）

本技能是套件内使用 archify 的**唯一入口**。以下规则**覆盖** `external/archify/SKILL.md` 中的相反约定：

- **对本技能的任务**，explainer 模式为 **on-demand**：只在用户要求时做页面，或 el-router 收尾询问后用户同意。不要主动生成。
- 产物目录**不用** `.archify/`，按下面"输出约定"统一放项目根的 `eldk-output/diagrams/`（见 `shared/output-layout.md`）。
- **不运行更新检查、不提示升级**：所有命令前置 `ARCHIFY_UPDATE_CHECK_DISABLED=1`；若回复里仍出现更新提示，删掉它。
- `demo` / `doctor` / `start` / `story` / `pr` / `code-analysis` **不可用**（对应目录已删），不要调用。
- **不要读 `external/archify/SKILL.md` 全文**——它有 25KB 且含与上面冲突的默认值。只读下面点名的 references 章节。

## 定位套件与 CLI

> **Shell 与工具依赖（如实说明）**：本 SKILL 的 Bash 代码块面向 **Git Bash（Windows）/ WSL / Linux 的 bash**，PowerShell 原生不能照抄 `realpath`/`grep`/`awk`/`head`/`mkdir -p`/`VAR=value node`。Windows 原生 PowerShell 请用下面的 PowerShell 片段（已给出等价写法）。`node` 必须已安装且在 PATH；**不要假定 `node ≥18`、Chrome/Edge、poppler 等外部工具必然存在**——每次先探测，缺失时按本文规则报告或降级，不要自行安装，也不要假称已做浏览器检查。本文 `$VAR` 在 Bash 中是 shell 变量；下文命令均为 Bash 形式，PowerShell 的通用改法见下方 PowerShell 示例。

每次执行前先解析 `KIT_ROOT` 为套件根**绝对路径**（symlink 挂载时 `../..` 会落错地方，必须先规范化真实路径）：

**Git Bash / WSL / Linux：**
```bash
SELF="$(realpath "<本 SKILL.md 的实际路径>")"                 # 先解析符号链接
KIT_ROOT="${EL_KIT_ROOT:-${CLAUDE_PLUGIN_ROOT:-}}"
[ -z "$KIT_ROOT" ] && KIT_ROOT="$(grep -E '^kit_root:' .embedded-kit.yaml 2>/dev/null | awk '{print $2}')"
[ -z "$KIT_ROOT" ] && KIT_ROOT="$(cd "$(dirname "$SELF")/../.." && pwd)"
KIT_ROOT="$(realpath "$KIT_ROOT")"                            # 必须是绝对路径
ARCHIFY="$KIT_ROOT/external/archify"
CLI="$ARCHIFY/bin/archify.mjs"
node -v && ARCHIFY_UPDATE_CHECK_DISABLED=1 node "$CLI" --help | head -1   # 自检：node ≥18 且 CLI 可达
```

**Windows PowerShell（原生；不依赖 `realpath`/`grep`/`awk`/`head`）：**
```powershell
# 在项目根执行；把下面的占位路径换成本 SKILL.md 的真实绝对路径
$Self = (Resolve-Path -LiteralPath '<本 SKILL.md 的实际路径>').Path
$KIT_ROOT = if ($env:EL_KIT_ROOT) { $env:EL_KIT_ROOT } elseif ($env:CLAUDE_PLUGIN_ROOT) { $env:CLAUDE_PLUGIN_ROOT } else { $null }
if (-not $KIT_ROOT -and (Test-Path -LiteralPath '.embedded-kit.yaml')) {
  $m = Select-String -LiteralPath '.embedded-kit.yaml' -Pattern '^kit_root:\s*(.+?)\s*$' | Select-Object -First 1
  if ($m) {
    $KIT_ROOT = $m.Matches.Groups[1].Value.Trim().Trim('"', "'")
    $KIT_ROOT = ($KIT_ROOT -split '\s+#')[0].Trim()     # 去掉未加引号的行尾注释
  }
}
if (-not $KIT_ROOT) { $KIT_ROOT = (Resolve-Path -LiteralPath (Join-Path (Split-Path -Parent $Self) '..\..')).Path }
$KIT_ROOT = (Resolve-Path -LiteralPath $KIT_ROOT).Path      # 必须是绝对路径
$ARCHIFY = Join-Path $KIT_ROOT 'external\archify'
$CLI = Join-Path $ARCHIFY 'bin\archify.mjs'
$env:ARCHIFY_UPDATE_CHECK_DISABLED = '1'
node -v
node $CLI --help | Select-Object -First 1      # 自检：node ≥18 且 CLI 可达
```

`node -v` 低于 18 或 CLI 不存在：直接报告"需要 node ≥18 / 套件未完整部署"，**不要尝试安装**。

PowerShell 中不要写 `ARCHIFY_UPDATE_CHECK_DISABLED=1 node ...`；先 `$env:ARCHIFY_UPDATE_CHECK_DISABLED = '1'`，再 `& node $CLI ...`。后文 Bash 命令的通用改法：`$DIR/candidate.json` → `(Join-Path $DIR 'candidate.json')`，`$KIT_ROOT/skills/...` → `(Join-Path $KIT_ROOT 'skills\...')`。PowerShell 示例：
```powershell
$env:ARCHIFY_UPDATE_CHECK_DISABLED = '1'
& node $CLI finalize architecture (Join-Path $DIR 'candidate.json') (Join-Path $DIR 'slug.html') --quality showcase --json
& node $CLI finalize explainer (Join-Path $DIR 'candidate.archify.md') (Join-Path $DIR 'slug.html') --json
& node (Join-Path $KIT_ROOT 'skills\el-archify\scripts\build_deck.mjs') (Join-Path $DIR 'slug.html') (Join-Path $DIR 'slug.deck.html') --title '中文标题'
```

参考文档按需取用（不要整读大文件）：`node "$KIT_ROOT/skills/el-archify/scripts/pick_ref.mjs" list` 列出图型与 explainer 节，`diagram <type>` 取单个图型示例，`explainer [节名...]` 取 explainer 写作规范的相关节。

所有命令在**本地**执行，不经 SSH（即使配置了 `build_host`）：产物要本地打开，浏览器在本地，服务器大概率没有 node/Chrome。路径含空格或中文时全部加双引号。

下文 `$DIR` 固定为 `<项目根>/eldk-output/diagrams/<YYYYMMDD-HHMMSS>-<slug>/`（见 `shared/output-layout.md`），先创建：

```bash
# Git Bash / WSL / Linux
DIR="$(pwd)/eldk-output/diagrams/<YYYYMMDD-HHMMSS>-<slug>"
mkdir -p "$DIR"
```
```powershell
# Windows PowerShell
$DIR = Join-Path (Get-Location).Path 'eldk-output\diagrams\<YYYYMMDD-HHMMSS>-<slug>'
New-Item -ItemType Directory -Force -Path $DIR | Out-Null
```

同一次产物的 candidate、HTML、deck、SVG、回执与 browser-check 证据都放在同一个 `$DIR`；不要写到仓库根、`reports/` 或 `.archify/`。

## 场景一：画一张图

**触发**：用户要一张图，不要整页报告。

1. 用 `node "$KIT_ROOT/skills/el-archify/scripts/pick_ref.mjs" diagram <type>` 取对应图型的最小 candidate（已通过 finalize），按"图型 → 嵌入式场景"表选题型。**不要整读 `references/diagram-examples.md`**（10 个示例全在里面，只取当前图型那一段）；不确定有哪些图型先跑 `pick_ref.mjs list`。
2. 按需读 `$ARCHIFY/schemas/<type>.schema.json` 里要用到的字段，和 `$ARCHIFY/references/authoring-defaults.md` 的布局原则。
3. 写 `"$DIR/candidate.json"`，然后：

```bash
ARCHIFY_UPDATE_CHECK_DISABLED=1 node "$CLI" finalize <type> "$DIR/candidate.json" "$DIR/<slug>.html" --quality showcase --json
```

- 退出码非 0 时读 stdout 的 `diagnostics[].message`——它给出**字段路径和修复建议**，照改后重跑，最多 3 轮。
- 原生图 `finalize` 会启动 Chrome/Edge 做 browser-check；本机两者都没有时提前告知"无法出截图证据，只做 validate + deliver"，不要假装做过视觉检查。
- 用户要 README 用图时导 SVG（**直接调 `export-svg.mjs`，不走主 CLI**）：

```bash
ARCHIFY_UPDATE_CHECK_DISABLED=1 node "$ARCHIFY/bin/export-svg.mjs" "$DIR/<slug>.html" "$DIR/<slug>.svg" light
```

交付：一行链接 `[图名](/abs/path/<slug>.html)`，需要时补一两句读图要点。

## 场景二：做一页报告（explainer）

**触发**：用户说"做成一页 / 用页面讲 / 做一页报告"，或 el-router 收尾询问选了 ③。

1. 读本技能 `references/panel-budget.md`：配额、排版建议、语法速查、示例草稿。
2. 用 `node "$KIT_ROOT/skills/el-archify/scripts/pick_ref.mjs" explainer` 取 `$ARCHIFY/references/explainer-authoring.md` 的四节（缺省 = **Draft / Compact native diagrams / Directive reference / Delivery**），**不要整读该文件**；需要别的节（如 `writing`、`panels-and-layout`）再按名取：`pick_ref.mjs explainer writing`。
3. 以**整个工作流的结论**为对象写 `"$DIR/candidate.archify.md"`：结论先行（第一段 + ≤4 条理由），然后 ≤8 个面板（根因 → 方案 → 验证），每个面板按配额控制信息量。`@meta locale` 跟随 `.embedded-kit.yaml` 的 `output.language`。
4. 交付：

```bash
ARCHIFY_UPDATE_CHECK_DISABLED=1 node "$CLI" finalize explainer "$DIR/candidate.archify.md" "$DIR/<slug>.html" --json
```

- explainer 不启动浏览器。失败时按 `diagnostics` 改草稿重跑。
- `@code` 会把仓库文件内容 base64 内嵌进 HTML——含公司源码的报告外发前**必须提示用户**。

## 场景三：翻页 deck

场景二通过后立即执行，不要单独问：

```bash
node "$KIT_ROOT/skills/el-archify/scripts/build_deck.mjs" "$DIR/<slug>.html" "$DIR/<slug>.deck.html" --title "<中文标题>"
```

- stdout 是一行 JSON 回执：`{ ok, pages, overflow[], cropped, checked }`。
- **退出码 1 = 有面板超出 1920×1080**。stderr 列出页码、标题、超出量。按 `panel-budget.md` 精简该面板，重新走场景二 → 场景三，最多 2 轮（每轮通过 `shared/scripts/loop_guard.py record --stage deck_overflow` 自动记录精简/拆页修改与溢出检测结果）；仍溢出且用户仍要 deck，加 `--allow-overflow` 并说明哪几页被裁。
- 无 Chrome/Edge 时自动跳过裁剪与检测（`checked:false`），回复中明确"未验证是否溢出、图未裁剪"。用户明确不要检测时加 `--no-check`。

交付链接指向 **deck**（`<slug>.deck.html`），explainer 原页作为附件一并保留。

## 图型 → 嵌入式场景

| 图型 | 典型场景 | 示例要点 |
|---|---|---|
| `architecture` | SoC 系统框图、驱动分层（core / vendor / board）、用户态-内核态边界 | 节点 `explanation` 写一句话职责；`layout.mode=auto` |
| `workflow` | 启动流程（BootROM → SPL → U-Boot → Kernel → rootfs）、probe 流程、release 流程 | 分支用 edge label；同列分支节点 `yOffset ±70` |
| `sequence` | I2C/SPI 读写、中断上下半部、系统调用路径、probe↔pm runtime | participant 用 subsystem 着色；y ≥160 递增 |
| `dataflow` | 视频管线（sensor → ISP → encoder）、网络收发包 | flow 带 `payload` 时必须有 `id` |
| `lifecycle` | 电源状态（run/suspend/resume）、连接状态机、probe↔unbind | `schema_version: 3`；终态 / 重试路径必须画 |
| `erd` | sysfs 属性关系、DTS → driver → resource 映射 | 带 `tag` 的实体必须给 `row/col` |
| `tree` | 内核源码目录、DTS 层级、模块依赖 | 只能一个根 |
| `class` | driver 模型（device/driver/bus/class） | 只画相关成员 |
| `timeline` | 启动时间线、故障复盘、版本演进 | `meta.evidence` 必填；`at` 用 ISO 8601 |
| `waterfall` | 一次请求 / 一次启动的耗时分解 | 与 optimize 的测量数据配合；`evidence: measured` |

## 输出约定

```
<项目根>/eldk-output/diagrams/<YYYYMMDD-HHMMSS>-<slug>/
├── candidate.json            # 场景一；或 candidate.archify.md（场景二）
├── <slug>.html               # archify 原始交付物
├── <slug>.deck.html          # 仅 explainer：翻页 deck（主交付物）
├── <slug>.svg                # 仅当用户要 README 用图
├── <slug>.delivery.json      # ┐ finalize 写的 sidecar 回执，
├── <slug>.finalize.json      # │ patch explainer / 严格 check 依赖它们，
├── <slug>.finalize-summary.json  # ┘ 不要清理
└── review-N/                 # 仅原生图：browser-check 证据；explainer 为空
```

`<slug>` 用英文短横线小写；目录名可以含中文，但命令里要加引号。

最终回复：结论 1~3 行，**最后一行**是 Markdown 链接 `[查看报告](/abs/path/<slug>.deck.html)`（绝对路径，含空格用 `<...>` 包裹，不用 `file://`）。不复述命令、检查项、哈希。

## 保密

- `.embedded-kit.yaml` 的 `confidentiality.patent_mode: strict` 时，含专利内容的报告**不落盘**，只给文字结论；用户明确要求才落盘并在回复中提醒。
- `redact_in_reports` 列出的项（ip、序列号、客户名）在节点 label、表格、`@code` 里都要先脱敏。
- **内网外发审批**：报告或 deck 需导出外部环境前，先运行 `python3 "$KIT_ROOT/shared/scripts/export_audit.py" "<报告目录或html>" --manifest "<清单.md>"` 检查是否包含 `@code` 内嵌源码或未脱敏信息，再提交人工审批（PowerShell 用 `python "$KIT_ROOT\shared\scripts\export_audit.py" ...`；`python`/`python3` 以本机实际命令为准）。
