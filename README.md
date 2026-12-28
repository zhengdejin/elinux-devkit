# Embedded Linux AI Develop Kit

面向嵌入式 Linux 工程师的 AI 技能套件。系统能自动识别用户意图，并调用对应的专业技能（Skill）。
覆盖驱动开发、代码分析与优化、代码 Review、内核故障日志分析、内核源码分析、BSP 启动、专利撰写、面试题设计，以及架构图 / 时序图 / 一页报告等可视化交付。

## 能力一览

| Skill | 用途 | 典型触发语 |
|---|---|---|
| `el-router` | 总控：意图识别与多技能编排 | "分析这个崩溃并修复"、"这个驱动有问题" |
| `el-project-context` | 项目上下文：内核版本、架构、工具链 | "配置项目"、"切换到 5.10 内核" |
| `elinux-driver-dev` | 驱动开发与移植 | "写一个 I2C 温度传感器驱动" |
| `elinux-code-optimize` | 性能、延迟、启动时间、内存、功耗优化 | "中断延迟太高"、"启动要 8 秒" |
| `elinux-code-review` | 内核/驱动代码审查（含 git 提交审查 commit 模式） | 粘贴 diff、"帮我 review 这个 patch"、"审查上个提交" |
| `elinux-bug-analysis` | Oops/panic/KASAN/死锁/hung task 等分析 | 粘贴 dmesg、"板子死机了" |
| `elinux-kernel-analyze` | 内核源码分析（省 token、codegraph 优先、HTML 报告） | "tcp_v4_connect 怎么实现的"、"追调用链" |
| `bsp-bringup` | U-Boot、设备树、Buildroot/Yocto、新板启动 | "新板子起不来"、"适配 RK3588 板子" |
| `elinux-patent-writer` | 创新点挖掘、技术交底书、权利要求书 | "把这个优化方案写成专利" |
| `elinux-interview-designer` | 面试题（简历锚定三轨 / 岗位级别+W6）、HTML/XLSX 手册 | "给简历出面试题"、"出一套中级驱动工程师面试题"、"网络安全面试" |
| `el-archify` | 画图（架构 / 时序 / 流程 / 状态机 / ERD 等 10 种）与一页报告（1920×1080 翻页 deck）；基于第三方 archify，W1/W2/W3 收尾可询问是否生成 | "画一下 probe 时序"、"做成一页报告"、"用页面讲" |

另有两类跨技能资源：`shared/soc/` 芯片平台知识库（`ti-am62ax`、`ti-j722s`，按 `project.soc` 自动加载，见 `shared/soc/README.md`）；`agents/datasheet-lookup.md` 文档检索子代理（SoC 与外围器件的 datasheet/TRM/spec 精准检索，避免主会话整读大 PDF）。

## 快速开始

### 方式一：Claude Code 插件（推荐）

```bash
git clone https://github.com/zhengdejin/elinux-devkit.git embedded-linux-kit
# 本地加载插件（具体参数以你所用 Claude Code 版本的文档为准）
claude --plugin-dir /path/to/embedded-linux-kit
```

插件会自动发现 `skills/` 下的全部技能，但**不会自动授予 Bash 或写文件权限**。Claude Code 插件 manifest 的 `settings` 只接受 `agent` / `subagentStatusLine`，因此套件不再在 `plugin.json` 中伪装权限默认值；所有 Bash/写入仍走确认。可选用户级纯读清单（仅 Read/Grep/Glob）及原因见 `shared/permissions.md` / `shared/permissions.json`，它需要你自行审阅合并，不是插件自动行为。

### 方式二：项目级 / 用户级 Skills

```bash
# 推荐保持套件目录完整，再用软链接逐个挂载技能
KIT=/opt/embedded-linux-kit
mkdir -p ~/.claude/skills
for s in "$KIT"/skills/*/; do ln -sfn "$s" ~/.claude/skills/"$(basename "$s")"; done

# 告诉各技能套件根目录在哪（用于定位 shared/）
echo 'export EL_KIT_ROOT=/opt/embedded-linux-kit' >> ~/.bashrc
```

> `el-archify` 依赖 `EL_KIT_ROOT` 或 `.embedded-kit.yaml` 的 `kit_root` 定位 `external/archify/` 的 CLI；symlink 挂载时**务必**设置其一（它会先 `realpath` 再上溯两级，但没有显式配置时在 Windows 下可能解析失败）。

### 方式三：Claude.ai / 桌面端

把单个技能目录打包为 zip 后上传。适合 `elinux-patent-writer`、`elinux-interview-designer` 这类文档型技能。
注意：网页端的脚本执行能力有限，日志分析等技能建议在 Claude Code 中使用；`el-archify` 需要 node 与本地 Chrome，**不支持**网页端。

## 项目配置

在你的工程根目录生成 `.embedded-kit.yaml`：

```bash
# 自动探测（内核版本、架构、工具链、构建系统、可用工具）
bash /opt/embedded-linux-kit/skills/el-project-context/scripts/detect_env.sh -w

# 或者从样例手动修改
cp /opt/embedded-linux-kit/.embedded-kit.yaml.example ./.embedded-kit.yaml
```

所有技能都会读取这份配置，避免重复询问内核版本、SoC 等信息。

### 个人定制配置（作者信息 / TODO 责任人）

把个人定制信息（用户名、email、TODO 责任人、自定义键值）放在独立于项目配置的 `.embedded-kit.user.yaml` 中，不同用户可以各自维护、不必改共享的项目文件：

```bash
cp /opt/embedded-linux-kit/.embedded-kit.user.yaml.example ~/.config/embedded-kit/user.yaml
# 或放到项目根 .embedded-kit.user.yaml（建议加入 .gitignore）
python /opt/embedded-linux-kit/shared/scripts/kitctx.py user --json
```

字段包括 `user.name`、`user.email`、`user.todo_owner`、`user.todo_contact` 和任意 `custom.<key>`。driver-dev 等技能的作者信息与 TODO 待确认项责任人优先取该配置（未配置时回退 `git config` / 占位符）；查询顺序与示例见 [`.embedded-kit.user.yaml.example`](.embedded-kit.user.yaml.example)。

### 输出目录规范（`eldk-output/`）

**除了实际源码按工程需要放在 `drivers/`、`arch/.../dts/`、`sound/...` 等真实目录外，其余产物统一写入项目根目录的 `eldk-output/`**，再按用途分子目录：

| 子目录 | 用途 |
|---|---|
| `eldk-output/reports/<purpose>/` | 审查 / 故障分析 / 优化 / 源码分析 / bring-up / 驱动交付等报告（如 `reports/code-review/`） |
| `eldk-output/manuals/` | 用户手册、操作手册 |
| `eldk-output/diagrams/<YYYYMMDD-HHMMSS>-<slug>/` | el-archify 的图、explainer、deck、SVG、回执与 browser-check 证据 |
| `eldk-output/score-records/<stage>/round-*.json` | quality_gate 每轮独立评分记录（默认 `--record-dir`） |
| `eldk-output/loops/` | loop_guard 状态与 `loop-history.md` |
| `eldk-output/audit/` | export_audit 审批清单 |
| `eldk-output/evals/` | 行为评测输出、评测 prompts |
| `eldk-output/patents/` · `eldk-output/interviews/` | 专利草稿（strict 不落盘）· 面试手册 |
| `eldk-output/logs/` · `eldk-output/patches/` | 需要保留的检查/构建日志 · 独立补丁 / diff |

目录不存在时自动创建；`eldk-output/` 是本地生成物，建议加入 `.gitignore`（commit 审查脚本会自动加入 `.git/info/exclude`）。完整规则与各技能落点见 [`shared/output-layout.md`](shared/output-layout.md)。

## Windows 工作机 + 远程编译服务器

源码在 Linux 服务器上、经 Samba 挂载到 Windows 读改，编译与检查经 SSH 在服务器执行——这套架构下**脚本零改动**，只需：

1. 在 `.embedded-kit.yaml` 中配置 `build_host` 段（SSH 目标 + Samba↔服务器路径映射），样例见 `.embedded-kit.yaml.example`；
2. 把套件部署到服务器一份（git clone 或 scp）；
3. 各技能自动按 `shared/remote-execution.md` 的约定经 SSH 远程执行脚本，路径自动换算。

注意：Windows 侧编辑源码保持 LF 行尾（`core.autocrlf=false`），否则服务器端编译与 checkpatch 会报错。无 `build_host` 段时一切按原有本机 Linux 方式运行。

## 使用示例

```text
> 这是板子重启前抓到的日志，帮我分析并修复  [粘贴 Oops 日志]
  → el-router 编排：elinux-bug-analysis → elinux-driver-dev → elinux-code-review

> review 一下这个 patch  [粘贴 git diff]
  → elinux-code-review

> 给 SHT30 写个驱动，挂在 i2c-3 上，地址 0x44，内核 6.1
  → elinux-driver-dev

> 系统启动到 shell 要 9 秒，这是 initcall_debug 日志，帮我优化
  → elinux-code-optimize

> 我们用 DMA 双缓冲 + 预测降低了摄像头采集延迟，帮我写专利交底书
  → elinux-patent-writer

> 给高级 BSP 工程师出 10 道面试题，要有追问和评分标准
  → elinux-interview-designer

> 审查一下上个提交  [在 git 仓库中]
  → elinux-code-review（commit 模式）

> tcp_v4_connect 是怎么实现的，追一下调用链
  → elinux-kernel-analyze

> 这是候选人简历，给嵌入式驱动岗出一套面试题  [粘贴简历]
  → elinux-interview-designer（简历锚定，HTML 手册）

> 画一下 I2C probe 的调用时序
  → el-archify（场景一：sequence 图）

> 分析这个崩溃并做成一页报告  [粘贴 Oops 日志]
  → el-router 编排：elinux-bug-analysis → el-archify（场景二 + 三：一页报告 + 翻页 deck）
```

## 依赖工具（按需安装）

| 工具 | 用途 | 使用技能 |
|---|---|---|
| `scripts/checkpatch.pl`（内核自带） | 编码规范检查 | review / driver-dev |
| sparse、smatch | 静态检查 | review |
| coccinelle (`spatch`) | 语义补丁 / 模式检查 | review |
| `scripts/decode_stacktrace.sh`（内核自带） | 调用栈符号化 | bug-analysis |
| gdb-multiarch / `${CROSS_COMPILE}gdb`、addr2line | 符号化、结构体分析 | bug-analysis |
| pahole | 结构体布局 | bug-analysis / optimize |
| crash | vmcore 分析 | bug-analysis |
| perf、trace-cmd、bpftrace | 性能分析 | optimize |
| dtc、dt-schema（`dt-validate`） | 设备树校验 | driver-dev / bsp |
| python3 ≥ 3.8 | 解析脚本 | 全部 |
| node ≥ 18 | archify CLI（画图 / 一页报告 / deck） | el-archify |
| Chrome / Edge | 画图时的 browser-check；deck 的 SVG 裁剪与溢出检测（一页报告本身不需要） | el-archify |
| codegraph（可选） | 符号级源码导航，省 token | kernel-analyze / bug-analysis / driver-dev / review |
| openpyxl（可选） | 面试 XLSX 手册 | interview-designer |
| pdfgrep / pdftotext | 芯片手册分页检索（`datasheet-lookup` 子代理，SoC 与外围器件 datasheet/TRM/spec）；`pdftotext` 为兜底 | bsp-bringup / driver-dev / bug-analysis / code-review / code-optimize |

运行 `detect_env.sh` 会列出当前环境已安装的工具。套件通用脚本（HTML 报告生成 `md2deck.mjs`、配置卡片/校验 `kitctx.py`、远程执行 `elrun.py`、预期告警过滤 `filter_expected.py`、外发风险线索扫描 `export_audit.py`、Loop 熔断状态机 `loop_guard.py`、证据生成 `check_result.py`、fail-closed 质量门禁 `quality_gate.py`）见 `shared/scripts.md`；技能内脚本（`el-archify/scripts/pick_ref.mjs`、`el-router/scripts/route_intent.py`）同见该文。权限边界见 `shared/permissions.md`。

## 目录结构

```
embedded-linux-kit/
├── .claude-plugin/plugin.json   插件元数据
├── LICENSE                      Apache-2.0 许可正文
├── .embedded-kit.yaml.example   项目配置样例
├── .embedded-kit.user.yaml.example 个人定制配置样例（用户名/email/TODO 责任人/custom）
├── agents/                      插件级子代理（datasheet-lookup：SoC/外围器件手册检索）
├── skills/                      全部技能（含 el-archify 薄 wrapper）
├── external/                    第三方技能（archify 瘦身版），许可独立，升级方法见 external/README.md
├── shared/                      共享报告模板、编码规范、术语表、HTML 视觉规范、权限声明（permissions.md / permissions.json）、质量门禁规则（quality-gate.md）、输出目录规范（output-layout.md）
│   ├── soc/                     SoC 知识库（ti-am62ax / ti-j722s），索引见 shared/soc/README.md
│   └── scripts/                 共享脚本：md2deck.mjs / kitctx.py / elrun.py / filter_expected.py / export_audit.py / loop_guard.py / check_result.py / quality_gate.py（见 shared/scripts.md）
├── evals/                       评测集与回归脚本（不扫 external/）
└── VERSION.md                   版本更新记录（含 1.4.2 审计修复 / 1.4.1 / 1.4.0 / 1.3.x / 1.2.0）
```

芯片手册（SoC 与外围器件的 TRM/Datasheet/Errata/TISCI/spec）不随套件分发：在项目 `.embedded-kit.yaml` 配置 `chip_docs.root`（默认 `~/chip-docs`），子目录名见 `shared/soc/README.md`；读取手册统一优先委派 `agents/datasheet-lookup.md` 子代理。

## 迭代与贡献

1. **沉淀故障案例**：新的真实故障写入 `skills/elinux-bug-analysis/references/bug-pattern-library.md`，
   同时把日志和已知根因加入 `evals/elinux-bug-analysis/`。
2. **修改任一 SKILL.md 后**运行回归：`python evals/run_evals.py --skill <name>`；脚本单测：`node --test shared/scripts/md2deck.test.mjs`、`node --test skills/el-archify/scripts/`、`python -m unittest discover -s shared/scripts -p "test_*.py"`（kitctx / elrun / filter_expected / loop_guard / quality_gate / check_result 等）、`python -m unittest discover -s evals -p "test_evals.py"`、`python -m unittest discover -s skills/el-router/scripts -p "test_*.py"`、`python -m unittest discover -s skills/elinux-bug-analysis/scripts -p "test_*.py"`、`python -m unittest discover -s skills/elinux-code-optimize/scripts -p "test_*.py"`、`python -m unittest discover -s skills/elinux-interview-designer/scripts -p "test_interview_builders.py"`、`python -m unittest discover -s skills/elinux-patent-writer/scripts -p "test_patent_guard.py"`。行为评测断言已加强但运行需真实 agent 适配器；没有真实模型基线时不得宣称评测质量已通过。
3. **新内核 LTS 发布后**更新 `skills/elinux-driver-dev/references/kernel-api-compat.md`。
4. **团队规范**统一写在 `shared/coding-style.md`，不要散落在各个技能中。
5. **HTML 报告 / 手册**（分析报告、用户手册等）强制遵守 `shared/html-style.md`：1920×1080 横版 + 翻页；视觉以 archify 3.3.3 `reader.css` 为底（浅灰纸面 + 白卡片 + 系统字体），顶栏下拉切换 clean / editorial / product / swiss 四种风格（默认 clean），并提供全屏按钮，单文件离线可开。专利与面试题输出保持各自独立设计。
6. **archify 升级**：按 `external/README.md` 的步骤整目录替换、重复删除清单、跑冒烟；**不要改 `external/archify/` 里的任何文件**，套件特有的行为全部放在 `skills/el-archify/` 的覆盖声明里。

## 版本与更新

当前版本 **1.4.2**（`.claude-plugin/plugin.json`）。这是对 1.4.1 的审计整改版，完整清单见 [`VERSION.md`](VERSION.md)：

- **质量门禁改为 fail-closed**：正式判定必须带本轮 `check-result.json`，没有证据/必需检查跳过/退出码非0/新增 Error 或 Warning 都阻断；检查脚本统一输出机器可读证据并支持 `-B` baseline 排除存量，修复 sparse/smatch/coccicheck 失败仍 PASS。
- **权限与保密不再夸大**：移除被 Claude Code 忽略的 manifest 权限字段与可写/可执行的“只读”Bash 白名单；外发审计对 PDF/DOCX/未知二进制不再静默放行，并明确它只是线索扫描；专利 strict 增加受控写出守卫，同时如实说明直接 Write/Edit 仍可绕过，需要 host 侧硬隔离。
- **评测与工具修复**：行为断言增加真实产物/长度/禁止结论，runner 每次清旧目录、非零退出失败、超时杀进程树、默认 pass^k；修复 `elrun` 路径/SSH 选项注入、`loop_guard` 空签名/状态矛盾、`md2deck` 溢出标注/页数/协议限制。
- **领域内容修复**：独立 WARNING 不再合并、x86 地址可提取、VA 位宽不清楚不再误判、路由按依赖顺序、BSP DDR 必须以原厂工具按实际拓扑生成并验证、作者不再强制 Gmail、面试合并重算分数且校验 schema/防 script 注入。

历史版本（1.4.1 / 1.4.0 / 1.3.x / 1.2.0）的记录保留在 VERSION.md 作变更史料；其中关于“默认只读许可”“自动 Major 豁免”“脱敏自检可作通过”的旧表述已被 1.4.2 明确废止。

## 免责声明

- 专利类输出仅为草稿，必须经专利代理人审核后再提交；申请前请勿公开技术方案。
- 面试题需结合团队实际情况调整。
- 涉及公司源码时，请使用符合公司数据安全要求的模型服务。

## License

套件本身：Apache-2.0。技能生成的内核驱动代码默认采用 `GPL-2.0`（SPDX 标注），以满足内核模块许可要求。`external/archify/` 为 Apache-2.0 / MIT 双许可的第三方作品（© tt-a1i），许可见其目录内 `LICENSE*` / `NOTICE`。
