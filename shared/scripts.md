# 共享脚本（shared/scripts/）

套件通用脚本，各技能直接调用，不再让模型手工做这些重复劳动。相对套件根（`KIT_ROOT`）执行；解释器：Windows 用 `python`，其他平台 `python3`。

> **输出目录**：除源码按工程真实目录输出外，本文件产生的所有非代码产物统一写入项目根 `eldk-output/`（按用途分子目录，见 `shared/output-layout.md`）；下方示例路径已按该规范。

| 脚本 | 用途 | 何时调用 |
|---|---|---|
| `md2deck.mjs` | Markdown 分析报告 → 1920×1080 翻页 HTML（`html-style.md` 的脚本化实现，复用 archify 的 `deckCss`/`shell`） | 任何技能要输出 HTML 报告时（bug-analysis / code-optimize / code-review / kernel-analyze / el-router 选项 ②） |
| `kitctx.py` | `.embedded-kit.yaml` 解析、上下文卡片、配置校验、`get`/`env` 取值 | 加载项目上下文时（el-project-context / el-router 及所有读配置的技能） |
| `elrun.py` | 按 `remote-execution.md` 经 SSH 在编译服务器执行套件脚本并换算路径 | 远程模式下调用任一脚本（bug-analysis / driver-dev / code-review） |
| `filter_expected.py` | 折叠团队约定预期告警（oem 前缀未登记、`-gpio` 单数 deprecated），只留真问题 | 读静态检查/构建日志时；`check_driver.sh` / `run_static_checks.sh` 已自动调用 |
| `export_audit.py` | 外发前已知风险线索扫描与 SHA256 清单（非脱敏器、非通过证明；未知/不可解析文件强制人工核验） | 任何产物需导出到外部环境提交人工审批前 |
| `loop_guard.py` | 自动 Loop 熔断与防死循环状态机（轮次上限 + 连续同错提前熔断） | Loop-1（构建自检）/ Loop-2（W1 审查）/ Loop-3（溢出拆页） |
| `check_result.py` | 把检查脚本的真实日志/退出码/基线整理成 check-result JSON（new/existing、coverage、缺口） | 质量门禁前；由 check_driver/run_static_checks 自动调用 |
| `quality_gate.py` | fail-closed 质量门禁：必须读取本轮 `check-result.json`，无证据/检查不完整阻断；每轮评分自动写独立 JSON 记录 | driver-dev 交付前自检、code-review 定级后、W1~W3 审查关卡 |
| `skills/el-archify/scripts/pick_ref.mjs` | 按需取 archify 参考文档的单个片段（图型示例 / explainer 节），避免整读 20KB+ 文件 | el-archify 场景一（`diagram <type>`）与场景二（`explainer` 四节） |
| `skills/el-router/scripts/route_intent.py` | 按 `intent-patterns.md` 特征表打分，输出候选意图、判定、建议顺序与参考工作流 | el-router 步骤 2 判定意图（可心算也可跑脚本） |

## md2deck.mjs

```bash
node shared/scripts/md2deck.mjs <report.md> <out.html> [--title T] [--subtitle S] [--date YYYY-MM-DD]
                               [--no-check] [--allow-overflow]
```

输入约定（写 Markdown 时照此组织即可，**无需再读 `shared/html-style.md`**——规范由脚本实现）：

- 第一行 `# 标题` → 封面；可选 frontmatter（`subtitle` / `kicker` / `date`）
- 每个 `## 页面标题` 起一页；首个 `##` 之前若有正文则自动成为"概览"页
- 支持标题(###/####)、段落、有序/无序列表（可嵌套）、GFM 表格、围栏代码块、引用块（→ callout）、分隔线、行内代码/粗体/斜体/链接、`{good:文字}` / `{caution:文字}` / `{bad:文字}` 徽标、原始 HTML 块

输出：stdout 一行 JSON 回执 `{ok, pages, overflow[], checked, output}`。安装了 Chrome/Edge 时会做 1920×1080 溢出检测：**退出码 1 = 有页面溢出**，stderr 列出页码与超出像素；按提示精简该页或拆成两个 `##` 后再跑（最多 2 轮）；确实放不下且用户接受未裁剪溢出时加 `--allow-overflow`，只在真实溢出的页面标注“未裁剪，可能被遮挡”，不会裁内容、也不会污染其他页。无 Chrome/Edge 时自动跳过检测（`checked:false`），回复中说明未验证溢出；`--no-check` 显式跳过。

原则：**先写 Markdown（内容），再用脚本转 HTML**——不要手写整份翻页 HTML。若内容需要原生 SVG 图（时序/架构等），优先走 `el-archify` 场景一画图后嵌入或改用 el-archify 的 explainer；md2deck 的原始 HTML 块可透传 `<div class="diagram-preview">…<svg>…</svg></div>`。

## kitctx.py

```bash
python shared/scripts/kitctx.py card                  # [项目上下文] 一行卡片 + vmlinux/调试配置 + 假设项
python shared/scripts/kitctx.py validate [--check-ssh] [--strict]
python shared/scripts/kitctx.py get project.kernel.version [--default V]
python shared/scripts/kitctx.py where                 # 解析到的配置文件路径
python shared/scripts/kitctx.py env                   # 输出 shell 可 eval 的 KIT_* 变量
python shared/scripts/kitctx.py json
python shared/scripts/kitctx.py user [--json]         # 个人定制信息（姓名/邮箱/TODO 责任人/自定义键值）
python shared/scripts/kitctx.py --user-config FILE user --json
```

- 配置查找：`--config` / `EL_KIT_CONFIG` → 当前目录及向上至 git 顶层 `.embedded-kit.yaml` → `~/.config/embedded-kit/default.yaml`。显式 `--config` 或环境变量指向不存在文件会报错退出 2，不再静默回退默认。
- 个人定制配置查找：`--user-config` / `EL_KIT_USER_CONFIG` → 项目配置同目录及向上的 `.embedded-kit.user.yaml` → `~/.config/embedded-kit/user.yaml`；字段见套件根 `.embedded-kit.user.yaml.example`。只读合并，仅允许 `user` / `custom` 顶层白名单，不会让个人文件覆盖 `project.*`；`todo_owner`/`todo_contact` 缺省回退 `name`/`email`
- `user` 子命令输出个人定制信息；`get user.email` / `env` 的 `KIT_USER_NAME`、`KIT_USER_EMAIL`、`KIT_USER_TODO_OWNER`、`KIT_USER_TODO_CONTACT` 可直接取值。`todo_owner`/`todo_contact` 缺省回退 `name`/`email`
- 无 PyYAML 时使用严格的内置 YAML 子集解析器：支持套件配置写法；URL/主机端口列表、引号转义可正确解析；块标量、锚点/别名、Tab 缩进、重复键等不支持语法明确报错退出 2，不静默读错
- `validate` 只读探测：kernel.version（优先 `kernel.release`，rc/localversion 后缀差异 WARN 而非 FAIL）、vmlinux 是否含 `.debug_info`、`.config` 架构（含 x86/powerpc）、gcc 可执行、`build_host` 连通性（`--check-ssh`）；远程路径本地不存在标 SKIP 不误报

## elrun.py

```bash
python shared/scripts/elrun.py skills/<skill>/scripts/<script>.sh <args...>
python shared/scripts/elrun.py --stdin oops.log skills/<skill>/scripts/symbolize.sh -e ... -k ...
python shared/scripts/elrun.py --dry-run <script-rel> <args...>
python shared/scripts/elrun.py check
python shared/scripts/elrun.py map Z:/kernel/a.c        # 本地 → 服务器
python shared/scripts/elrun.py unmap /work/kernel/a.c  # 服务器 → 本地
```

- 有 `build_host` 段 → 经 SSH 执行（远程套件路径取 `build_host.kit_root`，缺省回退本地 `kit_root`）；无 → 本机执行
- 若存在本地路径映射：当前目录在映射内时自动 `cd` 到对应服务器目录再执行（便于相对路径生效）
- 参数中的本地路径按 `path_map` 最长前缀自动换为服务器路径（含 `path:12` / `path:10-20` 形式）；`--no-convert` 关闭
- 自动修复 Git Bash (MSYS) 把 `/work/x` 误转成 `C:/Program Files/Git/work/x` 的问题
- `--stdin FILE` 把本地文件送入远程命令的标准输入（symbolize.sh 读日志）
- 安全边界：脚本参数规范化后必须位于 `kit_root` 内（拒绝 `..`/外逃，含 symlink 实路径校验）；`build_host.ssh.alias/host/user` 不得以 `-` 开头或含空白/控制字符，port 必须为 1..65535。远端脚本参数路径越界或配置非法时退出 2。

## pick_ref.mjs（技能内脚本）

```bash
node skills/el-archify/scripts/pick_ref.mjs list               # 列出图型与 explainer 节
node skills/el-archify/scripts/pick_ref.mjs diagram <type>     # 取单个图型示例（带速查行）
node skills/el-archify/scripts/pick_ref.mjs explainer [节...]  # 缺省 = Draft / Compact native diagrams / Directive reference / Delivery
```

节名归一化为短横线（`writing`、`panels-and-layout`、`charts`…），支持唯一前缀；有歧义时列候选。

## route_intent.py（技能内脚本）

```bash
python skills/el-router/scripts/route_intent.py "<用户输入>" [--files <文件名...>] [--json]
echo "..." | python skills/el-router/scripts/route_intent.py
```

- 按 `skills/el-router/references/intent-patterns.md` 第 3 节打分：强信号×5 + 文件×3 + 关键词（最多 2 种）×2 + 负向 -3，阈值 4；VIS 独立判定（画图动词，否定词命中即出局）
- 输出：得分明细、候选、判定（single / multi / clarify / out_of_scope）、依赖顺序、`workflow` / `workflow_stages`（W1~W6）。非 VIS 按依赖层排序：诊断/测量（BUG/OPT/KAN）→实施（DRV/BSP）→审查（REV）→转化（PAT/INT）→VIS；同层才看得分，不能把“修改实现”排在根因诊断或性能基线前
- 启发式补充：关键词虚词归一；KAN 的 snake_case 符号作第 2 关键词；“看看代码/为什么慢/偶尔崩/追一下调用链/修一下”等文档期望表口语已覆盖；与 VIS 共现的逗号并列正向弱意图仍保留；`Call trace:` 邻域检查不包含自身；`Web/Qt` 只有“纯用户空间且无内核/板端信号”才判 out_of_scope。最终仍以模型判断为准

## 测试

```bash
node --test shared/scripts/md2deck.test.mjs                 # md2deck 单元测试
python -m unittest discover -s shared/scripts -p "test_*.py"  # kitctx / elrun / loop_guard / quality_gate / check_result 等单元测试
node --test skills/el-archify/scripts/                        # deck 测试 + pick_ref 测试
python -m unittest discover -s skills/el-router/scripts -p "test_*.py"   # route_intent 测试
python -m unittest discover -s evals -p "test_evals.py"                 # 评测器 argv/旧输出/超时进程树测试
python -m unittest discover -s skills/elinux-bug-analysis/scripts -p "test_*.py"
python -m unittest discover -s skills/elinux-code-optimize/scripts -p "test_*.py"
python -m unittest discover -s skills/elinux-interview-designer/scripts -p "test_interview_builders.py"
python -m unittest discover -s skills/elinux-patent-writer/scripts -p "test_patent_guard.py"
```

## filter_expected.py

```bash
python shared/scripts/filter_expected.py --log <checkpatch.log | dt_binding_x.log | ...> [--outdir D]
python shared/scripts/filter_expected.py --dir <检查脚本 OUTDIR> [--outdir D] [--json]
python shared/scripts/filter_expected.py --log f.log --count   # vendor=N gpio=N unexpected=M
```

- 识别为**预期告警**（不应当作问题修复）：`oem` 厂商前缀未登记、`oem,<x>` compatible 未归档、`-gpio` 单数 deprecated
- 默认只计数折叠，其余原样输出；`--keep-expected` 列出预期告警明细；`--max N` 限制非预期行数
- 退出码 0 始终；`check_driver.sh` / `run_static_checks.sh` 已内嵌调用：从 checkpatch/binding 计数中扣除预期告警，并在 `OUTDIR/filtered/` 生成精简日志（只读这个目录）

## export_audit.py

```bash
python shared/scripts/export_audit.py <文件或目录...> [--manifest eldk-output/audit/audit.md] [--json]
```

- 定位是**已知模式辅助扫描**，不是脱敏器，也不是“通过”证明。扫描 IPv4、任意邮箱域、MAC、本地绝对路径、HTML 内嵌线索、专利词、私钥/令牌字面量、`AI-GENERATED` 标识，并计算 SHA256。
- 能解析 docx/xlsx/pptx（OOXML 文本）与文本型 PDF（pypdf 或 pdftotext）；UTF-16/UTF-8/GB18030 做解码探测。**未知二进制、损坏/加密文档、无法可靠解码的文本会记 WARN `unscanned_content`，退出 1**，不再静默跳过。
- 退出码：`0` 未检出 HIGH/WARN 已知规则项（仍需人工复核，不是安全保证）、`1` 发现需人工核验项、`2` 参数/读取错误。清单不写绝对路径，审批建议不再出现“通过”。

## loop_guard.py

```bash
python shared/scripts/loop_guard.py record --state eldk-output/loops/loop.json --stage driver_build --status fail \
    --changes "修正 probe 时钟释放顺序" --files drv.c \
    --verify-cmd "check_driver.sh -k ... -d ..." --verify-exit 1 --log err.log --history-md eldk-output/loops/loop-history.md
python shared/scripts/loop_guard.py report --state eldk-output/loops/loop.json [--stage driver_build] [--out eldk-output/loops/loop-history.md]
python shared/scripts/loop_guard.py status --state eldk-output/loops/loop.json [--stage driver_build]
python shared/scripts/loop_guard.py reset  --state eldk-output/loops/loop.json [--stage driver_build]
```

- **每轮自动记录**：持久化每轮时间戳、本轮修改说明（`--changes`）、涉及文件（`--files` / `--git-diff`）、验证命令与退出码（`--verify-cmd` / `--verify-exit`）、验证结果摘要（`--verify-summary` 或从 `--log` 自动提取），并可同步生成 Markdown 迭代追踪表（`--history-md` / `report`）。状态保存用临时文件+原子替换并加跨进程锁；结构/JSON 非法的状态文件报错退出 2、保留原文件不清空。
- **熔断机制**：自动对失败日志归一化后计算错误签名；连续 `same_error_abort`（默认 2）轮相同**非空**错误退出码 `3`（提前熔断），达到 `max_retries`（默认 3）退出码 `4`，其余 `0`。没有日志/空日志算“未知”，不参与同错熔断。`status=pass` 与 `--verify-exit` 非零矛盾时拒绝记录（退出 2）。
- **输出位置**：`--state` / `--history-md` / `--out` 统一放 `eldk-output/loops/`（见 `shared/output-layout.md`）

## check_result.py 与 quality_gate.py

```bash
# 检查脚本生成真实证据（check_driver 或 run_static_checks 都会写 OUTDIR/check-result.json）
bash skills/elinux-driver-dev/scripts/check_driver.sh -k <KDIR> -d <MODDIR> -o <OUTDIR>
# 可选：把上一轮 check-result 作为基线，只把 new 计入门禁
bash skills/elinux-driver-dev/scripts/check_driver.sh -k <KDIR> -d <MODDIR> -o <OUTDIR2> -B <OUTDIR>/check-result.json

# 正式判定必须带证据；--critical/--major/--minor/--suggestion 才是人工审查定级计数
python shared/scripts/quality_gate.py --check-report <OUTDIR>/check-result.json \
  --critical 0 --major 0 --minor 2 --suggestion 1 --stage w1_review --target drivers/foo.c
python shared/scripts/quality_gate.py --list-records --stage w1_review --json
```

- **无证据不得绿色**：CLI 缺 `--check-report`、文件非法、`complete=false`、必需检查未运行/被跳过/退出码非 0、coverage 缺编译或静态覆盖、证据自相矛盾 → 退出 2 强制阻断。手工 `--static-warnings`/`--static-errors`/`--compile-errors`/`--compile-warnings` 参数已禁用（传入即参数错误）；检查计数只能来自 check-result。
- 自动门禁**不支持 Major 豁免**：`--waived-major`/`--waiver-by` 已禁用，Major 永远红线。人工审批走工具外流程且不改变本工具结论。
- 红线：本轮 `check-result` 完整且必需检查退出码 0；`new` 编译/静态 Error 与 Warning 均为 0；人工 `Critical=0` 且 `Major=0`。W=1 编译 Warning 与静态 Warning 都计 −2/条且红线（旧口径冲突已统一）。
- 扣分：Critical −40、Major −15、Minor −3、Suggestion −1、新增编译 Warning −2、新增静态 Warning −2，下限 0。静态告警已确认为代码问题并定级后，只按该人工级别计一次，不再同时算 static warning。
- baseline：`check_result.py build --manifest ... --out ... [--baseline prev.json]` 会输出 new/existing；未给 baseline 全部按 new（保守）。基线必须同源有效；`-B` 旧报告排除存量。
- 评分区间：证据完整且红线未命中时 ≥85 绿色、70–84 带病提醒、<70 或命中红线/证据不足强制阻断。
- **每轮独立记录**：默认写入 `<项目根>/eldk-output/score-records/<stage slug+原文哈希>/round-NNNN_<UTC时间>_<随机ID>.json`。stage 级互斥锁保证并发唯一；畸形旧记录被安全跳过。记录 schema v2 含 `environment`、`evidence`（路径/哈希/覆盖/缺口）、`score`、`redline_hit`、`counts`、`deductions`、带 `max(0,…)` 的 `formula`、`modifications`、`changed_files`。
- `--no-record` 仍校验证据和判定，只是不落记录，正式评审禁用；`--list-records` 只读。质量门禁/记录会写文件，**不在任何默认免确认白名单**。
- 退出码：`0` 绿色；`1` 带病提醒；`2` 强制阻断/证据不足/参数错误/记录失败。完整契约见 `shared/quality-gate.md`。
