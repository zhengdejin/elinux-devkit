# 版本更新记录（elinux-devkit）

> 版本号在 `.claude-plugin/plugin.json` 与 `.claude-plugin/marketplace.json` 同处维护；每次发版在此追加一节（新版本在上）。
> 技能自身的 `version` 字段（如 `elinux-kernel-analyze`）仍按技能独立演进，与套件版本不绑定。

---

## v1.4.2（2026-12-25，审计整改）

**主题**：修复 1.4.1 审计确认的全部 14 项 P1、26 项 P2、6 项 P3，把“写在提示词里的承诺”改成可验证或如实降级。**本节的 fail-closed 质量门禁、权限边界、外发审计语义与 v1.4.1 旧描述冲突时，以本节和当前文档为准。**

### 质量门禁与静态检查

- `quality_gate.py` 的正式 CLI **必须有 `--check-report <check-result.json>`**；无证据、schema 非法、`complete=false`、必需检查跳过、coverage 缺编译/静态、退出码非 0 或证据矛盾一律退出 2 强制阻断。手工 `--static-*`/`--compile-*` 计数参数已禁用；纯 `evaluate()` 仅保留为算术 API。
- **不再支持自动 Major 豁免**：`--waived-major`/`--waiver-by` 被拒绝，Major 永远红线。业务例外只能走工具外独立人工审批，且不改变本工具分数/判定/退出码。
- 新增 `shared/scripts/check_result.py`（schema `elinux-devkit/check-result/v1`）：消费检查脚本的真实日志、退出码、必需项；区分 compile/static、error/warning 与 expected，按 issue 指纹跨工具去重；`-B/--baseline` 产出 `new`/`existing`，门禁只用 `new`。
- `check_driver.sh` / `run_static_checks.sh` 写出 `OUTDIR/check-result.json`，修正 sparse/smatch/coccicheck 的 make 非零但日志无 warning 时仍 PASS；未安装/`-s` 跳过记必需检查缺口。W=1 编译 Warning 与静态 Warning 统一为红线并 −2/条；已定级进人工问题清单的告警不得再重复扣 static warning。
- 轮次记录升级 schema v2：默认落项目根；stage 目录带原文哈希；stage 锁保证并发 round 唯一；畸形旧记录不崩；封顶公式为 `max(0, …)`；记录含 check-report 路径/哈希/覆盖/缺口。删除“预填绿色100分”的工作流示例。

### 权限、外发与许可

- 删除 `.claude-plugin/plugin.json` 的 `settings.permissions.allow`——Claude Code 该字段只接受 agent/subagentStatusLine，旧配置不会被加载，不能再宣称“插件自带免确认”。`shared/permissions.json` 只保留 Read/Grep/Glob，**不再放行任何 Bash、`find -delete`、`git branch -D` 或可写脚本**；文档明确所有 Bash/写入需确认。
- `export_audit.py` 改为**已知风险线索扫描**，不称脱敏器或通过证明：任意邮箱域/私钥 token/本地路径都 WARN；解析 OOXML（docx/xlsx/pptx）、文本型 PDF、UTF-16/GB18030；未知/损坏/加密/不可解析内容记 `unscanned_content` 并退出 1。清单不写绝对路径，不再输出“通过”。
- 新增专利受控写出脚本 `patent_guard.py`（默认 strict 拒绝写、授权才原子写、无授权不建目录）。文档同时明确：它不是 OS 级 hook，直接 Write/Edit/Bash 重定向仍能绕过，真正硬隔离需要宿主/容器。
- 根目录补 Apache-2.0 `LICENSE`。

### 评测与共享工具

- `evals/run_evals.py`：断言增加 `min_output_chars`、正则候选标题、真实文件/内容检查与 argv-only `file_checks`/`commands`（`shell=False`，拒绝字符串命令/空断言）；结构语法检查改用 built-in `compile()`，不写 `__pycache__`。14 个用例补真实产物、长度、错误结论/禁止落盘断言；仍有语义局限，定位降级为回归冒烟而非正确性证明。
- `run_behavior_evals.py`：每次 run 删除重建 output/metrics/workdir；agent 非零退出/超时必失败；超时杀进程树；pass@1 改成功率而非第一次；默认按 pass^k 判整轮稳定通过；文档不再称普通 cwd 为安全沙箱。
- `elrun.py`：脚本路径规范/realpath 后必须留在 kit_root；拒绝 `..` 外逃与 `-` 开头的 SSH alias/host/user；port 校验；远端映射根目录 unmap 往返一致；显式缺失配置报错。
- `loop_guard.py`：空日志不再产生 `"empty"` 签名误触同错熔断；`status=pass + verify_exit!=0` 拒绝；非法状态报错并保留原文件；原子写+跨进程锁。
- `md2deck.mjs`：只在真实溢出页标“未裁剪”提示，不再全局污染且假装已裁剪；修封面页数、`--title` 残留原 H1、危险 `javascript:/data:` href。`filter_expected.py` 保持保守原语义，不再被质量门禁误当计数来源。

### 路由、上下文与专业内容

- `route_intent.py` 按依赖层排序（BUG/OPT/KAN → DRV/BSP → REV → PAT/INT → VIS）；补文档期望表口语、VIS 否定、逗号共现、Call trace 邻域、out_of_scope、W6；W1/W2/W3 输出完整阶段并推荐新驱动写任务。
- `kitctx.py`：显式配置/环境路径不存在报错而非回退；rc/localversion 后缀只 WARN、基础版本不一致才 FAIL；严格 YAML 子集对不支持语法报错；个人配置仅合并 `user/custom`；LOCKDEP 用正确 CONFIG；支持 x86/powerpc 架构校验。Git Bash 实跑补充发现 `detect_env.sh` 空平台列表输出成 Parser 不接受的跨行 `[]`、且写出 `/d/...` 路径原生 Windows Python 不识别；现输出合法 `platforms: []`，并用 `cygpath -w` 将 kit_root/源码/配置/工具路径转为 `D:\...` 后再写 YAML。
- `elinux-driver-dev` 移除 Gmail-only 作者规则，允许真实可验证可签 DCO 的个人/企业邮箱；不再用占位邮箱充当作者。BSP DDR 改为原厂工具按实际颗粒 revision/拓扑/PCB/频率重新生成并四步验证，禁止把改参考参数列优先。
- `parse_kernel_log.py`：报告头/end trace 强制拆独立事故；x86 `address:`/CR2 地址提取；VA 位宽读取并传入地址分类、未知标 unknown；RISC-V/x86 不再回退 ARM64 文档。`boot_time_analyze.py` 标 nested/self 并只汇总顶层，空条目返回 1。`symbolize.sh` 仅真实 PC/ARM64 Oops 首帧免减一（无 bash 环境未实跑，已静态核对）。
- `elinux-interview-designer`：schema 校验（track/difficulty/kind/id/weight/scorecard 等）非法即非零且不落盘；三轨主题/默认评分卡实现承诺；候选人等元数据嵌 script 安全转义防 `</script>`/U+2028；`merge_xlsx` 从人工填写评级与维度分重算，不依赖未计算公式缓存，缺分明确失败；命令统一 KIT_ROOT 绝对路径/项目根 cwd 并自动建目录。
- `datasheet-lookup` 与 `el-archify` 文档补 KIT_ROOT 绝对入口、工具可用性探测、Git Bash/PowerShell 区别与 PowerShell 命令。清理空 `mcp-servers/` 残留和 target-board MCP 假注释。

### 验证

- 新增/扩展单测覆盖 check_result/quality_gate 并发与 fail-closed、外发绕过、评测 argv/旧输出/超时杀树、kernel 解析 VA/嵌套、CLI 与 YAML 契约、面试 schema/重算/XSS、专利守卫、路由排序等。本次环境实跑：Python **183**（shared 88 / evals 10 / router 29 / bug 27 / optimize 7 / interview 12 / patent 10）+ Node **47**（md2deck 10 / archify 37）全部通过；结构回归通过且不再跳过 shell（5/5 `bash -n`），53 个 JSON 均可解析，无 `__pycache__`。5 个 shell 脚本原为 CRLF 会让 Linux bash 解析失败，已统一 LF，并用 ShellCheck 0.12 warning 级验证全部 0 诊断；另在 **Git Bash 5.3.20 / Git 2.56.1** 下用假工具实跑 check_driver/run_static_checks/quality_gate/detect_env/kitctx/symbolize/auto_commit 关键路径（含 sparse 非零无 warning 仍阻断、x86/ARM64 返回地址减一），结果见审计证据 `post-gitbash/gitbash-e2e.txt`。真实内核树编译与真实 sparse/smatch 工具仍不由假工具夹具替代，未宣称端到端内核构建；没有真实 Claude CLI，因此行为评测未伪造模型基线成绩。

---

## v1.4.1（2026-12-25）

> 历史记录。其中“插件默认只读许可”“手工 Major 豁免”“外发脱敏自检可作审批通过”“TODO 邮箱强制 @gmail.com”等描述已被 v1.4.2 废止。

**主题**：代码开发与评审引入「红线一票否决 + 确定性扣分制」质量门禁与每轮独立评分留痕；统一非代码产物输出目录；新增个人定制配置（用户名 / email / TODO 责任人 / 自定义键值）。

### 代码质量门禁（新增）

- **新增 `shared/quality-gate.md`**：统一定义「红线一票否决 + 确定性扣分制」。
  - 红线一票否决（必须 100% 满足）：`W=1` 编译无 Error；`checkpatch / sparse / smatch` 经 `filter_expected.py` 过滤团队预期告警后，新增非预期 Error/Warning = 0；`Critical = 0` 且 `Major = 0`（特殊权衡的 Major 须模块负责人显式签字豁免并记录签字人；豁免仅解除红线，仍按 −15/条扣分）。
  - 确定性扣分（100 分制，下限 0）：Critical −40/条、Major −15/条、Minor −3/条、Suggestion −1/条、静态检查未过滤 Warning −2/条；非预期静态 Error 与 `W=1` 编译 Error 只命中红线，不另设扣分项。
  - 评分区间（红线未命中时）：≥85 绿色通道（可合入仓库）；70–84 带病提醒（建议清理后再合入，非阻断）；<70 或命中红线强制阻断（严禁入库）。
- **新增 `shared/scripts/quality_gate.py` 与 `shared/scripts/test_quality_gate.py`**：门禁计算器（文本 / `--json`），支持 `--static-warnings`、`--static-errors`、`--compile-errors`、`--waived-major` / `--waiver-by`；退出码 0 绿色通道、1 带病提醒、2 强制阻断 / 参数错误。单测覆盖 85/84/70/69 分界、Major/Critical 红线、静态 Warning/Error 红线、豁免、分数下限与 CLI 契约。
- **每轮独立评分记录（新增）**：`quality_gate.py` 的 CLI 默认启用轮次留痕，每轮在 `--record-dir`（默认 `eldk-output/score-records`）的 `--stage` 子目录下以 `O_EXCL` 独占新建 `round-NNNN_<UTC时间>_<随机ID>.json`，只新增、不覆盖旧记录。记录含 `environment`（时间/主机/OS/Python/用户/Git/项目上下文/目标 SHA256）、`score` / 判定 / 红线、`counts` / `deductions` / `deduction_details` / `formula`，以及 `modifications`（每个修改点 `point` + `reason` + `files`）与 `changed_files`。支持 `--change` / `--reason`（成对等量）、`--files`、`--target`、`--reviewer`、`--stage`；`--no-record` 仅用于临时核算，`--list-records` 只读查看历史。
- **`elinux-code-review`**：SKILL.md 第 4 步改为先执行红线门禁与确定性扣分并复核分数，并要求每轮评分写独立记录、修改轮次逐项记录修改点与原因；`references/checklist.md` 同步规则；`shared/report-templates/review-report.md` 新增「质量门禁：红线一票否决 + 确定性扣分制」表、静态检查红线计数、各级扣分与评分记录栏；`commit-review-report.md` 改为 Critical/Major/Minor/Suggestion 四级并强制写入红线、豁免、得分、三档判定与评分记录；W1/W2/W3 衔接表按新判定更新。
- **`elinux-driver-dev`**：第 6 步新增「交付前质量门禁（红线一票否决 + 确定性扣分制，强制）」及每轮评分留痕/修改留痕要求，对自检修正后的最终代码统计遗留问题、运行 `quality_gate.py` 并把红线状态 / 扣分算式 / 得分 / 判定 / 评分记录路径写入交付报告；`shared/report-templates/driver-delivery.md` 新增「质量门禁自检」节。
- **编排与评测**：`skills/el-router/references/workflows.md` 在 W1~W3 统一接入门禁（强制阻断退回修正，绿色通道通过，带病提醒可继续但须记录清理建议），并要求代码评分轮次逐轮独立留痕；`shared/report-templates/handoff-card.md` 增加质量门禁栏与记录路径；`evals` 的代码开发 / 代码评审用例补充门禁与得分断言。
- **默认许可**：`plugin.json` 与 `shared/permissions.json` 将只读的 `quality_gate.py` 纳入免确认清单（39 → 41 条），`shared/permissions.md` 同步。

### 输出目录规范（新增）

- **新增 `shared/output-layout.md`**：除实际源码按工程真实目录输出外，所有非代码产物统一写入项目根 `eldk-output/`，按用途分子目录：报告 `eldk-output/reports/<skill>/`、手册 `eldk-output/manuals/`、archify 图/deck `eldk-output/diagrams/<时间戳>-<slug>/`、评分记录 `eldk-output/score-records/`、loop 状态 `eldk-output/loops/`、外发清单 `eldk-output/audit/`、面试/专利 `eldk-output/interviews/`、`eldk-output/patents/`、评测输出 `eldk-output/evals/`、日志 `eldk-output/logs/`、独立补丁 `eldk-output/patches/`。
- **脚本默认值同步**：`quality_gate.py --record-dir` 默认改为 `eldk-output/score-records`；`run_behavior_evals.py --out-dir` 默认改为 `eldk-output/evals/behavior`；commit 审查 `prepare.py` 的 `@report` 改到 `eldk-output/reports/code-review/commit/review-<short>.txt`，并将 `eldk-output/` 写入 `.git/info/exclude`（`auto_commit.sh stage` 同步排除）。
- **文档同步**：`el-router`、`elinux-code-review`、`elinux-bug-analysis`、`elinux-code-optimize`、`elinux-kernel-analyze`、`bsp-bringup`、`elinux-driver-dev`、`el-archify`、`elinux-patent-writer`、`elinux-interview-designer`、README 与评测断言统一到 `eldk-output/` 约定；`el-archify` 产物改为 `eldk-output/diagrams/...`。

### 个人定制配置（新增）

- **新增 `.embedded-kit.user.yaml.example`**：与项目配置分离的个人配置文件样例，字段含 `user.name`、`user.email`、`user.todo_owner`、`user.todo_contact` 与任意 `custom.<key>`；可放项目根 `.embedded-kit.user.yaml` 或 `~/.config/embedded-kit/user.yaml`，建议前者加入 `.gitignore`。
- **`shared/scripts/kitctx.py`**：新增 `--user-config FILE`、`user [--json]` 子命令、`EL_KIT_USER_CONFIG` / 项目向上查找 / 家目录兜底；个人配置以只读方式合并，`get user.email`、`env` 的 `KIT_USER_NAME` / `KIT_USER_EMAIL` / `KIT_USER_TODO_OWNER` / `KIT_USER_TODO_CONTACT` 可直接取值；`todo_owner` / `todo_contact` 缺省回退 `name` / `email`。新增 3 个单测。
- **TODO 与作者信息接入**：`elinux-driver-dev` 团队约定 2、第 0 步作者信息门槛与交付模板优先读取用户配置；`TODO(AUTHOR)` 占位与 `TODO(DEVICE-SPECIFIC)` 待确认项责任人 / 联系方式取自用户配置（缺省回退作者信息，未配置写 `TODO(OWNER)`）；`el-project-context`、`shared/coding-style.md`、`shared/scripts.md`、README 同步说明。
- **配置样例对齐**：补齐 README 引用的 `.embedded-kit.yaml.example`，不再将项目配置样例误置于套件根。

### 测试

- 单元测试：**102 个**（Python 60 + Node 42；`quality_gate` 10 个、`kitctx` 用户配置 3 个）。
- 评测用例：14 个（覆盖 11 个技能），其中代码评审 / 驱动开发用例增加质量门禁断言。

---

## v1.4.0（2026-12-23）

**主题**：全面修复 P0~P2 工程缺陷，补齐全技能评测覆盖度并同步权限与打包规范。

### 修复（P0 / P1）

- **`skills/el-archify/scripts/build_deck.mjs`（P0）**：`measureDeck()` 调用无头 Chrome/Edge 时新增独立临时 `--user-data-dir` 并在 `finally` 清理（同时修正 `file:///` 尾随空格），彻底解决宿主浏览器已打开时的单实例进程锁冲突（Windows `Error code: 32`）；`measure.test.mjs` 8/8 全部通过（全 Node 测试 42/42 通过）。
- **`skills/el-router/scripts/route_intent.py`（P1）**：
  - 修复“强主意图 + 弱次意图 + 动作连接词”场景下（如 Oops + `帮我修复`）漏判多意图的问题，稳定触发 W1 故障闭环；
  - 将无扩展名的中文文件特征（`专利`/`岗位`/`面试`）限定仅匹配 `--files` 或带扩展名的文件名，避免普通文本误加分；
  - 新增 `死锁`/`deadlock` 关键词及 `根据...面试题` W6 联结判定；
  - 用户空间应用（`Qt`/`Web`/业务逻辑）负向规则未达阈值时返回明确 `out_of_scope` 判定，避免误入嵌入式澄清。
- **`shared/scripts/export_audit.py`（P1）**：移除 `RE_PATENT` 中的 `patent_mode` 配置关键字误报，避免常规技术文档提及配置项时触发 `HIGH` 级专利告警。

### 规范、评测与打包（P2）

- **权限清单同步**：`shared/permissions.json` 补齐 `Bash(cd:*)`，与 `.claude-plugin/plugin.json` 的 `settings.permissions.allow` 保持 **39 条**完全一致。
- **配置与元数据卫生**：将根目录误置的 `.embedded-kit.yaml` 规范重命名为 `.embedded-kit.yaml.example`，清理残留 `__pycache__`，并将 `.claude-plugin/plugin.json` 占位 URL 替换为规范仓库地址。
- **评测集全技能覆盖**：新增 `el-project-context/case-001-switch-kernel`、`bsp-bringup/case-001-early-boot`、`elinux-interview-designer/case-001-security-w6` 3 个行为用例，总用例数由 11 增至 **14 个**（覆盖全部 11 个技能）；总单元测试数达 **89 个**（Python 47 + Node 42）。

---

## v1.3.2（2026-12-22）

**主题**：面向无外网内网环境与人工审批外发约束的自动 Loop 闭环与安全护栏改造。

### 新增

- **`shared/scripts/export_audit.py`**（及单测 `test_export_audit.py`）：外发审批前脱敏自检与清单生成工具——扫描内网 IPv4、内部邮箱（`@gmail.com`）、本地绝对路径、HTML 内嵌源码（`snippet` / `base64`）、专利敏感词及 `AI-GENERATED` 标识，并输出带 SHA256 与人工核验项的审批清单（`--manifest`）。
- **`shared/scripts/loop_guard.py`**（及单测 `test_loop_guard.py`）：自动 Loop 熔断与每轮修改/验证结果自动记录器——持久化每轮时间戳、修改说明（`--changes`）、涉及文件（`--files`/`--git-diff`）、验证命令/退出码与结果摘要，支持导出 Markdown 轮次追踪表（`report` / `--history-md`）；同时对失败日志归一化计算 SHA256 错误签名，支持最大重试轮次熔断（退出码 `4`）与连续同错提前熔断（退出码 `3`）。
- **`evals/` 评价器全面升级**：`run_evals.py` 修复 `REF_RE`（覆盖 `.mjs` 与 `agents/`）并新增 `files_exist`/`files_not_exist`/`file_checks`/`commands` 真实产物断言；新增 `run_behavior_evals.py`（隔离沙箱、多轮 `pass@k`/`pass^k`、耗时与 Token 度量）；新增 `code-optimize`、`driver-dev`（版本门禁）、`patent-writer`（strict 不落盘）3 个红线行为用例（总用例 8 → 11）及 `evals/test_evals.py`。
- **`.embedded-kit.yaml`**：新增 `automation` 配置段（`offline_mode`、`export_approval_required`、`max_retries`）。

### 规范与权限更新

- `skills/el-router/SKILL.md`、`skills/el-router/references/workflows.md`：新增「自动 Loop 编排与 HITL 硬关卡」，明确四大内环（Loop-1~4）与六大人工接管红线。
- `skills/el-archify/SKILL.md`、`skills/elinux-driver-dev/SKILL.md`、`skills/elinux-code-review/SKILL.md`：集成 `loop_guard.py` 防死循环与 `export_audit.py` 外发前自检要求。
- `.claude-plugin/plugin.json`、`shared/permissions.json`、`shared/permissions.md`：将 `export_audit.py`、`loop_guard.py`、`evals/run_evals.py` 纳入只读免确认白名单，明确禁止自动 `git push`、物理刷写与 `strict` 专利落盘。

---

## v1.3.1（2026-12-18）

**主题**：融合 `new-claude-skill`——新增 SoC 知识库与芯片手册检索子代理，吸收两个通用技能的增量部分。

### 新增

- **`agents/datasheet-lookup.md`**：插件级子代理（TRM/Datasheet/Errata 精准检索，多轮分页定位不整读大 PDF）；文档根取 `.embedded-kit.yaml` 的 `chip_docs.root`（默认 `~/chip-docs`），`pdfgrep` 缺失时以 `pdftotext`/`pypdf` 兜底。
- **`shared/soc/`**：跨技能 SoC 知识库，索引 `shared/soc/README.md`（别名 → 文档映射 + 何时加载 + 新增步骤）。
  - `ti-am62ax.md`（AM62A3/A7/A3-Q1）：TRM/Errata 章节页码、MAIN/MCU/WKUP Pinmux 域铁律、TISCI 时钟/电源、tiboot3 启动链、BCDMA/PKTDMA、reserved-memory、McASP 踩坑。
  - `ti-j722s.md`（TDA4VEN/TDA4AEN/AM67A）：Pinmux 域、vision-apps overlay 外设控制权争夺、CSI2RX/解串器 VC 拓扑、异构核 reserved-memory。
- `.embedded-kit.yaml` 新增 `chip_docs.root`（本地芯片手册根目录，默认 `~/chip-docs`）。

### 吸收到既有技能（不新建技能）

- `skills/bsp-bringup/SKILL.md`：补 **2.6 构建系统排错**（Yocto/Buildroot/Kbuild：Host 工具污染 / 交叉 flags / 依赖死锁；最小侵入 `.bbappend`、`<pkg>-dirclean`、`BR2_EXTERNAL`）；第 0 步加 SoC 知识库加载说明。
- `skills/elinux-driver-dev/SKILL.md`：第 1 步加 SoC 知识库加载说明。
- `skills/elinux-driver-dev/references/peripheral-audio-codec-pa.md`：新增 **7. 音频问题分层排查**（声卡注册 → tinyalsa 直测 → 硬件/DMA 时序 → Android HAL/AudioFlinger/AudioPolicy），含内核版本差异提醒。
- `skills/el-router/SKILL.md`、`skills/el-project-context/SKILL.md`：项目 `soc` 命中别名表 → 加载 `shared/soc/<soc>.md`；`chip_docs.root` 字段说明。

### 明确未融合

- `kernel-driver-dts`（与 `elinux-driver-dev` 重复）、`bootloader-build`（主体已由 `bsp-bringup` 覆盖，只吸收构建排错小节）、`linux-android-audio` 内核侧（已在 `peripheral-audio-codec-pa.md`，只吸收 Android 侧）——**不新建技能**。
- `chip-docs/` 约 220 MB（含 162 MB TRM PDF）**不随套件分发**，改为 `chip_docs.root` 配置指向本地/远程文档库。

---

## v1.3.0（2026-12-17）

**主题**：把模型在对话里手工做的重复劳动脚本化（省 token），并加入非写入操作的默认许可。

### 新增共享脚本（`shared/scripts/`，详见 `shared/scripts.md`）

| 脚本 | 作用 |
|---|---|
| `md2deck.mjs` | Markdown 分析报告 → 1920×1080 翻页 HTML。复用 `el-archify/scripts/build_deck.mjs` 的 `deckCss()`/`shell()`（`shell()` 新增可选 `extraCss`，导出 `shell`/`escapeHtml`）。支持 `#` 封面、`##` 分页、嵌套列表、GFM 表格、围栏代码块、引用块→callout、`{good:...}` 徽标、原始 HTML 块；有 Chrome/Edge 时做溢出检测（退出码 1 = 溢出并报页号/超出像素）。 |
| `kitctx.py` | `.embedded-kit.yaml` 解析、上下文卡片、配置校验与取值：`card`（一行 `[项目上下文]` 卡片）/ `validate`（Makefile 版本、vmlinux `.debug_info`、`.config` 架构、gcc、可选 `--check-ssh`）/ `get` / `env` / `where` / `json`。无 PyYAML 时用内置 YAML 子集解析器；远程路径本地不存在标 `SKIP`。 |
| `elrun.py` | 按 `shared/remote-execution.md` 经 SSH 执行套件脚本：最长前缀路径换算（含 `path:12` 形式）、`--stdin` 管道、`--dry-run`、`check`、`map/unmap`；无 `build_host` 自动退化本机执行；修复 Git Bash/MSYS 把 `/work/x` 误转为 `C:/Program Files/Git/work/x`；Windows 本机 `.py` 用 `python`（`python3` 是 Store stub）。 |
| `filter_expected.py` | 折叠团队约定预期告警（`oem` 前缀未登记、`oem,<x>` compatible 未归档、`-gpio` 单数 deprecated），支持 `--log`/`--dir`/`--outdir`/`--count`/`--json`/`--keep-expected`/`--max`。 |

### 新增技能内脚本

| 脚本 | 作用 |
|---|---|
| `skills/el-archify/scripts/pick_ref.mjs` | 按需取 archify 参考文档的单个片段：`list` / `diagram <type>` / `explainer [节...]`（缺省 4 节：Draft / Compact native diagrams / Directive reference / Delivery）；fence 感知切节，不整读 20KB+ 文件。 |
| `skills/el-router/scripts/route_intent.py` | 按 `references/intent-patterns.md` 特征表打分，输出得分、候选、判定（single/multi/clarify）、建议技能顺序（VIS 恒最后）与参考工作流（W1~W6）。含虚词归一、KAN 符号名启发式、弱信号+连接词编排；stdin 按 UTF-8 解码（Windows 管道）。 |

### 静态检查与审查流程

- `check_driver.sh`、`run_static_checks.sh` 内嵌调用 `filter_expected.py`：checkpatch / dt_binding 计数中自动扣除预期告警，并在 `OUTDIR/filtered/` 生成精简日志。
- **修复** `run_static_checks.sh` 既有 bug：`for f in "${FILES[@]:-}"` 在 `-p`/`-d` 模式下展开成空串导致直接退出（`-p` 模式无法运行）。
- `check_driver.sh` / `run_static_checks.sh` 查找可用的 python 解释器（跳过 Windows Store stub）。

### 省 token 的文档结构改动

- `elinux-kernel-analyze`：把「Kernel Knowledge Base」整节（目录映射、Symbol→File 映射、子系统文件模式，约 14.7KB）外移到 `skills/elinux-kernel-analyze/references/kernel-file-map.md`，**仅三阶段回退路径的 Phase 1 按需读**（有 codegraph 不读）。SKILL.md 42.3KB → 28.4KB。
- 各技能 SKILL.md 中「生成 HTML 前先读 `html-style.md`」的说法改为「用 `md2deck.mjs` 生成，样式/翻页/四套风格/全屏由脚本内嵌，无需查阅规范文件」。
- 通过 `shared/scripts.md` 统一说明共享与技能内脚本的用法、测试命令。

### 默认许可：非写入操作免确认

- `.claude-plugin/plugin.json` 新增 `settings.permissions.allow`（32 条）：`Read`/`Grep`/`Glob`、只读 git（status/log/diff/show/branch/rev-parse）、只读查看（ls/cat/head/tail/wc/find/grep/rg/pwd/file/tree/uname/which/echo）、套件只读脚本（kitctx/filter_expected/md2deck/pick_ref/build_deck/route_intent）。
- 写操作（Edit/Write）、git 写、远程执行（elrun/ssh）、编译检查（check_driver/run_static_checks/make）**不在**默认允许范围。
- 新增 `shared/permissions.md`（说明与清单）与 `shared/permissions.json`（用户级兜底可复制到 `~/.claude/settings.json` 的 `permissions.allow`）。

### 文档

- `README.md`：快速开始说明默认许可；依赖段补技能内脚本；目录结构补 `shared/permissions.*`、`VERSION.md`；迭代段补脚本单测命令；新增「版本与更新」节。
- `elinux-devkit-manual.html`：版本号 v1.2.0 → v1.3.0；修正过时计数（10 SKILLS→11 SKILLS、10 个技能→11、evals 5 用例→8 用例、archify 3.3.2→3.3.3）；套件构成/架构/编排/上下文/源码分析/可视化/安装/使用手册页补充脚本化与默认许可说明。

### 测试

- `shared/scripts/`：22 个 Python 单测（kitctx / elrun / filter_expected）+ 5 个 md2deck node 测试。
- `skills/el-archify/scripts/`：37 个 node 测试（含新增 8 个 pick_ref）。
- `skills/el-router/scripts/`：13 个 route_intent unittest。
- `evals/run_evals.py` 结构回归通过；`claude plugin validate .` 通过。

---

## v1.2.0

初始公开版本基线（本仓库起点）：11 个技能（`el-router`、`el-project-context`、`elinux-driver-dev`、`elinux-code-review`、`elinux-bug-analysis`、`elinux-code-optimize`、`elinux-kernel-analyze`、`bsp-bringup`、`elinux-patent-writer`、`elinux-interview-designer`、`el-archify`）、8 个评测用例、`external/archify` 3.3.3 瘦身版、提交审查脚本（`prepare.py`/`diffpack.py`/`show_at.py` 等）、日志解析/符号化/优化解析脚本，以及 `shared/html-style.md` 翻页报告规范。

> 1.2.0 之前的历史未在本仓库中逐版记录。
