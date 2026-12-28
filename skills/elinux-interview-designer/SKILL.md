---
name: elinux-interview-designer
description: 设计嵌入式 Linux / Linux 安全方向面试题并生成面试手册。两种入口：① 简历锚定——按候选人简历真实经历出题（bsp / security / iot-security 三轨），输出带参考答案、追问链、评分区的 HTML/XLSX 手册；② 岗位级别——按初级/中级/高级/专家能力矩阵与领域题库出题，支持从真实故障案例转化场景题（W6）。当用户说"出一套面试题"、"给简历出面试题"、"招驱动工程师考什么"、"网络安全面试"、"根据这个bug出面试题"、"设计面试评分标准"、"生成面试评估表"时使用。
---

# 嵌入式 Linux / 安全面试题设计器

> **输出目录**：本技能全部非代码产物（题集 JSON、HTML / XLSX / MD / DOCX 手册）统一存入项目根 `eldk-output/interviews/`，入口 A 与入口 B 相同；见 `shared/output-layout.md`。

## 核心原则（取并集，强制）

1. **锚定真实经历**（入口 A 强制）：每道题挂钩简历中的具体技术锚点（芯片、内核版本、总线、协议、工具链、CVE、靶场、事件现象），禁止用通用八股题占位。
2. **考行为与推理，不考背诵**：每题有追问链，指向"为什么/怎么做/边界条件"。能背出来的知识点只作 L1 入口，区分度在 L2/L3。
3. **可证伪**：题目能区分"做过"和"看过"。优先问决策理由、失败案例、数据指标、边界条件。
4. **级别用可观察行为定义**（入口 B）：对照 `references/competency-model.md` 能力矩阵定级。初级=指导下完成；中级=独立完成并处理常见异常；高级=设计方案并预判风险；专家=跨 subsystem 权衡与疑难定位。
5. **分层递进**：追问链统一为 `事实 → 原理 → 权衡 → 极限` 四级（见下）。
6. **答案与评分分离呈现**：面试官材料含参考答案与评分点；候选人题面只含现象/任务描述，**不含答案与追问提示**。
7. **攻防对称（安全轨强制）**：任何攻击面题目必须配套 `defense`（检测 + 防御 + 修复）。只讲攻不讲防的题不合格。
8. **参考答案面向面试官**：得分要点清单 + 加分项 + 红旗信号，而非教科书长文。
9. **保密**：从真实案例转化时（W6）去除公司敏感信息（产品代号、客户名、内部路径、未公开方案细节），现象泛化到行业通用场景。**全轨适用**。
10. **难度配比**：入口 A 基础 30% / 中等 45% / 困难 20% / 开放 5%；入口 B 沿用梯度（2 题 L1 热身 → 5 题 L2 → 3 题 L3）。

**追问链四级与 L1~L3 映射**：L1=事实、L2=原理/边界、L3=设计/权衡，L4=极限（可选下探）。`competency-model.md` 与 `scoring-rubric.md` 中的 L1~L3 语义对应前三级，不变；每级写明"期望回答方向"与"卡住时的降级提示"。

## 伦理与合规红线（安全轨必读，强制）

- 题目场景一律限定为**授权环境**（自有靶机、CTF、公司资产、已签授权书的测试范围）。
- 参考答案讲**原理、检测点、修复方案**；不提供可直接复用的完整 exploit、免杀代码、真实目标信息。
- 涉及利用细节时，写到"触发条件与缓解绕过思路"层面即止，并在题目上标 `sensitive: true`（渲染为提示条）。
- 必须包含至少 1 道**职业伦理题**（如：客户让你越界测试 / 发现员工违规 / 挖到 0day 如何披露）。

## 第 0 步：判定入口与 track

**入口判定**：
- 用户提供简历（PDF/Word/文本/JD）并要求出题 → **入口 A（简历锚定）**。
- 用户给岗位/级别，或提供故障案例/技术方案要求转题（W6）→ **入口 B（岗位级别）**。
- 两者都给 → 以简历锚定为主，能力矩阵辅助定级。

**track 判定**（入口 A）：

| 信号 | track |
|---|---|
| 驱动、内核、设备树、BSP、u-boot、Yocto、单板 | `bsp` |
| 渗透、漏洞、SOC、等保、WAF、IDS、审计、逆向、密码学 | `security` |
| 固件、Secure Boot、TEE、OTA 签名、IoT/车载、设备安全 | `iot-security` |

简历同时命中开发与安全 → 取 `iot-security`，保留开发轨基础题组。track 存疑时向用户确认一次，不要猜。入口 B 默认 `bsp` 轨。

按 track 加载知识图谱：
- `bsp` → `references/knowledge-map-bsp.md`
- `security` → `references/knowledge-map-security.md`
- `iot-security` → `references/knowledge-map-iot-security.md` +（按需）前两者

## 第 0.5 步：确认输入

| 材料 | 必要性 | 缺失时的处理 |
|---|---|---|
| 简历（入口 A）/ 岗位与级别（入口 B） | 必需 | 入口 A 请用户提供简历；入口 B 问清级别，"驱动工程师"默认中级 |
| 题量与时长 | 必需 | 入口 A 默认 18~30 题（1 小时取 20）；入口 B 默认 10 题 / 60 分钟 |
| 领域侧重 | 强烈建议 | 按岗位/简历选 3~4 领域；未说明给均衡覆盖并声明 |
| 来源案例（W6，入口 B） | 可选 | 有 bug 分析交接卡/技术方案时走案例转题流程 |
| 团队技术栈（内核版本/SoC/构建系统） | 可选 | 有则题目贴近实际栈；无则用通用 ARM/Linux 场景 |

---

## 入口 A：简历锚定出题

### A1 解析简历，抽取技术锚点

读取简历（PDF/DOCX 先用可用工具提取文本）。逐条扫描实习/项目经历，抽取锚点并编号 `A1, A2, ...`，标注来源与验证重点。

**通用锚点**：硬件平台 / 内核与系统 / 驱动与子系统 / 系统编程 / 中间件协议 / 工具链 / 量化指标 / 疑点风险。

| 锚点类型 | 示例 |
|---|---|
| 硬件平台 | i.MX6ULL / RK3568 / STM32MP1 / 全志 T113 / 树莓派 |
| 内核与系统 | Linux 4.9 / 5.10、Buildroot、Yocto、Android、RT-Thread |
| 驱动与子系统 | 字符设备、platform、I2C/SPI/UART、V4L2、ALSA、netdev、MTD、input |
| 系统编程 | pthread、epoll、mmap、共享内存、socket、信号 |
| 工具链 | gcc/arm-linux-gnueabihf、Makefile/CMake、gdb/gdbserver、ftrace、perf |
| 量化指标 | "延迟 20ms→3ms"、"内存降 40%"、"启动 8s→3s" |
| 疑点/风险 | 表述含糊、职责边界不清、技术组合不自洽、版本时间线矛盾 |

**安全轨专属锚点**：攻防角色 / 靶场竞赛 / 漏洞产出（CVE/CNVD）/ 攻击面 / 防御设施 / 检测响应（MTTD/MTTR）/ 安全开发 / 密码身份 / 合规 / 疑点。

> 简历信息稀薄时，用知识图谱末尾「通用锚点包」补足，HTML 中标注 `[通用补充]`。

### A2 映射知识域

- **bsp** ≥6 域：C 与内存 · OS 原理 · 内核机制 · 驱动开发 · 并发同步 · 系统编程与 IPC · 调试与性能 · 构建与启动 · 硬件与总线 · 工程实践
- **security** ≥6 域：Linux 系统与权限安全 · 内核与容器隔离 · 网络协议攻防 · 边界防护与流量分析 · Web 与应用安全 · 二进制与漏洞利用 · 密码学工程 · 身份认证与授权 · 检测响应与取证 · 安全开发与供应链 · 云原生安全 · 合规与治理
- **iot-security** ≥5 域：信任链与安全启动 · 固件获取与逆向 · 存储与密钥保护 · 通信与协议安全 · 调试接口与物理攻击 · OTA 与生命周期 · 设备侧检测与加固 · 隐私与合规

### A3 生成题目（总量 18~30）

**bsp 轨结构**：① 项目深挖（每段主要经历 4~6 题）② 内核与驱动（5~8）③ 系统编程与并发（3~5）④ 调试与性能（3~4，优先故障现场场景题）⑤ 编码题（1~2，白板可完成、20 行内）⑥ 开放与软技能（1~2）。

**security 轨结构**：① 项目深挖（每段 4~6）② Linux 系统与权限（3~5）③ 网络协议攻防（3~5）④ 纵深方向（Web/二进制/云原生，4~6）⑤ 密码学工程（2~3）⑥ 检测响应取证（2~4，优先失陷现场）⑦ 安全开发合规伦理（2~3）。

**iot-security 轨结构**：① 项目深挖 ② 信任链与启动 ③ 固件与逆向 ④ 通信与协议 ⑤ 密钥与存储 ⑥ OTA 与漏洞响应 ⑦ 上机/白板 ⑧ 伦理与合规。

必填字段：`question / intent / difficulty / domain / anchor / key_points / answer / followups / bonus / red_flags`。
安全轨补充：`kind / attack / defense / refs / tools / sensitive`。

### A4 撰写参考答案

- `answer`：150~400 字，讲清机制与因果，可含代码/表格。
- `key_points`：3~6 条可独立打勾的得分点，按重要性降序。
- `attack` / `defense`：成对出现；`defense` 必须同时给**检测手段**（日志/流量/EDR 特征）与**修复手段**（配置/代码/架构）。
- `refs`：CVE / CWE / RFC / OWASP / NIST / 等保条款编号。
- `followups`：2~4 条递进追问（事实→原理→权衡→极限），注明期望深度。
- `red_flags`：说错即可判定"未实际做过"的硬伤。

答案质量标准、评级判定、时间分配见 `references/rubric.md`（含安全轨附录）。

### A5 生成交付物

> **输出目录与命令约定**：`interview.json`、HTML / XLSX / MD / DOCX 等全部非代码产物统一写入项目根 `eldk-output/interviews/`（见 `shared/output-layout.md`）。**下面所有命令都以项目根为当前工作目录**，`KIT_ROOT` 必须是套件根的**绝对路径**（不是相对路径）：Claude Code 插件内用 `${CLAUDE_PLUGIN_ROOT}`（PowerShell 为 `$env:CLAUDE_PLUGIN_ROOT`），否则先手动设为实际安装路径或设置 `EL_KIT_ROOT`。脚本会自动创建输出文件的父目录（Python 的 `mkdir(parents=True, exist_ok=True)`），无需手工 `mkdir`。

默认生成 HTML（现场用）：

1. 题集写入 `eldk-output/interviews/interview.json`（schema 见下；构建器会严格校验，不合法则非零退出且不生成交付物）。
2. 执行（**Git Bash / WSL / Linux**；Windows 下推荐 Git Bash）：
   ```bash
   # cwd = 项目根；KIT_ROOT = 套件根绝对路径
   KIT_ROOT="${EL_KIT_ROOT:-${CLAUDE_PLUGIN_ROOT:-/absolute/path/to/elinux-devkit}}"
   python3 "$KIT_ROOT/skills/elinux-interview-designer/scripts/build_html.py" \
     "eldk-output/interviews/interview.json" \
     -o "eldk-output/interviews/面试题_候选人姓名_岗位.html"
   ```
   Windows Git Bash 若没有 `python3` 命令，把 `python3` 换成 `python`。

   **Windows PowerShell**（等价写法）：
   ```powershell
   $KIT_ROOT = if ($env:EL_KIT_ROOT) { $env:EL_KIT_ROOT } elseif ($env:CLAUDE_PLUGIN_ROOT) { $env:CLAUDE_PLUGIN_ROOT } else { 'D:\absolute\path\to\elinux-devkit' }
   python "$KIT_ROOT\skills\elinux-interview-designer\scripts\build_html.py" 'eldk-output/interviews/interview.json' -o 'eldk-output/interviews/面试题_候选人姓名_岗位.html'
   ```
3. 报告：输出路径、题目总量、难度分布、覆盖知识域、攻防成对题数、实操题数。

环境不允许运行脚本时，按 `$KIT_ROOT/skills/elinux-interview-designer/scripts/build_html.py` 中 `TEMPLATE` 结构手写 HTML，保持单文件、内联 CSS/JS、离线可用。

**记录持久化机制**（向用户说明）：
- 自动保存：评级/勾选/笔记实时写入浏览器 localStorage，刷新不丢；顶部状态条显示保存时间。
- 归档：面试结束点「⬇ 导出 JSON」保存记录，任意机器「⬆ 导入 JSON」恢复；「⬇ 导出 Markdown」得到可粘进 ATS 的面评。
- 实时汇总：评级进度、A~E 分布、要点勾选率、按 scorecard 权重自动计算加权得分与建议结论（阈值见 rubric.md §5.4）。
- 隔离：按「候选人+岗位+日期+track」生成独立存储键，多份手册互不干扰。
- 风险提示：清浏览数据/隐私模式/换设备会使 localStorage 失效，**面试结束务必导出 JSON**。
- 自动总结：底部「面试总结」面板一键归纳「优势/劣势与风险/补充说明」，每条附题号证据链，支持覆盖/追加，可编辑并随 JSON/MD 导出。⚠ 自动归纳为规则推导，**必须经面试官复核后定稿**，不可直接作为录用依据。

**按需追加格式**：

| 用户诉求 | 追加产物 | 命令 |
|---|---|---|
| 要给 HR / 归档 | XLSX | `python3 "$KIT_ROOT/skills/elinux-interview-designer/scripts/build_xlsx.py" "eldk-output/interviews/interview.json" -o "eldk-output/interviews/面试_姓名.xlsx"` |
| 多候选人对比 | 对比总表 | `python3 "$KIT_ROOT/skills/elinux-interview-designer/scripts/merge_xlsx.py" eldk-output/interviews/面试_*.xlsx -o "eldk-output/interviews/对比总表.xlsx"` |
| 公司要 Word | DOCX | HTML 导出 MD 到 `eldk-output/interviews/` 后 `pandoc "eldk-output/interviews/面评.md" -o "eldk-output/interviews/面评.docx"`（先确认 pandoc 已安装；缺失时告知并保留 MD） |
| 纯文本 / git | MD | HTML 界面「⬇ 导出 Markdown」，保存到 `eldk-output/interviews/` |

> 上表命令同上：cwd = 项目根，`KIT_ROOT` 为套件根绝对路径；PowerShell 中把 `python3` 换 `python`，`$KIT_ROOT/skills/...` 换 `"$KIT_ROOT\skills\..."`。`merge_xlsx.py` 直接从人工填写的评级（面试记录 H 列）与维度分（评分卡 C 列）重算加权总分，**不依赖 Excel 公式缓存，也不要求先打开 Excel 重算**；但评分卡的每个维度都必须已填 1–5 分，有任何未评维度、非法评级或缺少评分卡时会退出 1 并明确列出原因（不会生成对比表）。输出父目录同样自动创建。

> HTML 现场记录体验最好；XLSX 适合复盘、给 HR、横向排名；两者可并存，以 HTML 导出的 JSON 为权威记录源。

---

## 入口 B：岗位级别 + W6 案例转题

### B1 选题蓝图

1. 按 `references/competency-model.md` 确定该级别**必考能力项**。
2. 从 `references/question-bank/` 对应领域选题改编（题库是素材不是终稿，按岗位栈与级别调整数值/场景）。
3. 题量分配（10 题示例）：领域核心题（2~3 领域）50% · 场景/故障题 30% · 编码/阅读题 20%。
4. 难度梯度：2 题 L1 → 5 题 L2 → 3 题 L3；候选人卡住降一级追问，不直接给答案。

### B2 题目结构（每题完整）

按 `templates/interview-set.md.tmpl` 输出，每题含：题面（自包含、无答案暗示）、考察点（能力矩阵条目）、追问链（L1→L2→L3，可选 L4；每级写期望方向与降级提示）、参考答案（要点式）、评分标准（`references/scoring-rubric.md` 0~4 分档）、危险信号。

### B3 案例转题（W6）

输入：elinux-bug-analysis 交接卡（根因+排查路径）或技术方案。

1. **现象描述**：只保留候选人可见信息（日志片段、现象），隐去根因与答案。
2. **追问链沿排查路径**：L1 读日志定位 → L2 假设与验证 → L3 根因机制与修复设计。
3. **参考答案**：用交接卡根因与正确修复；把"错误修复"（bug-pattern-library）设计成追问陷阱（"有人建议加 msleep 解决，你怎么看？"）。
4. **脱敏检查**：逐项核对敏感信息清单（原则 9），日志地址/符号可保留，公司标识必须去除。
5. 难度定级：按排查路径上下文数量与机制深度对照能力矩阵。

### B4 整卷交付

默认 Markdown 双卷：① 候选人题面卷（只含题面）② 面试官卷（完整结构 + 评分汇总表 + 时间分配）。评分汇总表：每题得分 × 权重 → 总评（scoring-rubric.md 总评分档）。

**要 HTML/XLSX 时**：把题目转成 `interview.json`（字段映射：题面→question、考察点→intent、追问链→followups、参考答案→answer+key_points、危险信号→red_flags、加分→bonus；difficulty/domain/anchor 补齐），走入口 A5 的脚本管线。

---

## 评分双轨说明

两套评分体系**不混用于同一份交付物**：

| 交付格式 | 评分体系 | 依据 |
|---|---|---|
| HTML / XLSX（入口 A，或 B 转 HTML） | A~E 评级 + scorecard 加权 | `references/rubric.md`（build_html/build_xlsx 脚本实现所依赖） |
| Markdown 双卷（入口 B / W6） | 每题 0~4 分档 + 权重总评 | `references/scoring-rubric.md` |

**0~4 → A~E 映射**（跨格式换算参考）：4→A（优秀）、3→B（良好）、2→C（合格）、1→D（偏弱）、0→E（不合格）。

## interview.json Schema（入口 A / B 转 HTML 共用）

```json
{
  "meta": {
    "track": "bsp|security|iot-security",
    "candidate": "姓名", "position": "岗位", "level": "校招/1-3年/3-5年",
    "date": "YYYY-MM-DD", "duration_min": 60,
    "resume_summary": "一句话画像", "focus": ["领域"],
    "ethics_notice": "本手册所有场景均限定授权环境；参考答案聚焦原理与防御，不含可武器化代码。"
  },
  "anchors": [
    {"id": "A1", "source": "实习经历-XX", "quote": "简历原文", "tech": ["技术"], "note": "验证重点"}
  ],
  "sections": [
    {"title": "一、项目深挖", "desc": "验证 A1，12 分钟", "questions": [
      {"id": "Q1", "domain": "域", "difficulty": "基础|中|困难|开放", "kind": "概念|检测|攻击面|防御|实操|设计",
       "anchor": "A1", "time_min": 6, "sensitive": false, "tools": ["工具"],
       "question": "题面", "intent": "考察意图",
       "key_points": ["得分点"], "answer": "参考答案",
       "attack": "攻击面（安全轨）", "defense": "检测+修复（安全轨）",
       "followups": ["递进追问"], "bonus": ["加分项"], "red_flags": ["红旗"],
       "refs": ["CVE/CWE/RFC"]}
    ]}
  ],
  "scorecard": [{"dim": "维度", "weight": 20}]
}
```

字段说明：`track` 决定 HTML 主题色与默认评分卡（见下）；`difficulty` ∈ {基础,中,困难,开放}；`kind` 可选；`sensitive: true` 渲染"仅授权环境讨论"提示条；`domain` 用对应轨的域名称。

### 严格校验与默认值（build_html / build_xlsx 共同执行）

- **枚举**：`meta.track` ∈ {`bsp`,`security`,`iot-security`}；`difficulty` ∈ {基础,中,困难,开放}；`kind` 若给出则 ∈ {概念,检测,攻击面,防御,实操,设计}。未知值直接失败。
- **必填与类型**：`meta.candidate`、`sections[].title`、`sections[].questions[]`、每题的 `id` / `domain` / `difficulty` / `question` / `answer` / `key_points`（非空字符串数组）必须齐备；`id` 必须是非空字符串且在整份 JSON 中**全局唯一**（`anchors[].id` 同样唯一且不可重复）；`anchor` 引用的锚点必须存在于 `anchors`。`attack` / `defense` 任一出现则另一边也必须出现（攻防成对）。
- **评分卡**：显式给出的 `scorecard[].dim` 非空且唯一，`weight` 必须是 > 0 的数字（不接受字符串/布尔/负数），权重之和必须等于 100。`scorecard` 省略或为 `[]` 时，按 track 自动套用 `references/rubric.md` §5.4 的默认评分卡（bsp/security/iot-security 三套，权重和均为 100）。
- **track 主题**：HTML 根据 `track` 写入对应的 `--track` 主题色（hero 顶边；bsp 绿 / security 红 / iot-security 紫）并切换方向副标题；语义化的 `--acc`（易/得分=绿）不随 track 改变。`track` 同时决定知识域覆盖提示所用的域列表。
- **失败行为**：校验失败时 `build_html.py` / `build_xlsx.py` 以退出码 2 结束，stderr 列出全部字段错误，且**不会创建或覆盖**输出文件。合法数据才会继续生成。

## 输出交付清单（取并集）

通用：
- [ ] 每段实习/项目均有专属题组（A）/ 必考能力项覆盖（B）
- [ ] 简历每个量化指标都被追问来源（A）
- [ ] 所有参考答案含 key_points
- [ ] 追问链四级（L1~L3 必含，L4 可选），每级有期望方向与降级提示
- [ ] 候选人题面不含答案与追问提示
- [ ] 难度有梯度，不全是同一难度

HTML/XLSX 追加：
- [ ] HTML 可离线打开、可打印、答案默认折叠
- [ ] 顶部工具栏（面试官/轮次、导出 JSON/MD、导入、清空、保存状态）
- [ ] 评级勾选自动持久化，实时汇总加权得分与建议结论
- [ ] red_flags / bonus 以勾选框呈现
- [ ] 底部面试总结面板可自动归纳并导出
- [ ] XLSX：4 Sheet 齐全（面试记录/参考答案/评分卡/面试总结），评级评分结论列带下拉验证，加权总分自动公式
- [ ] 已告知 TEXTJOIN 版本要求与降级方案

bsp 轨追加：
- [ ] ≥1 道故障排查场景题、≥1 道编码题

security / iot-security 轨追加：
- [ ] 每道攻击面题有配套 defense（检测 + 修复）
- [ ] ≥1 道失陷/应急场景题、≥1 道职业伦理题
- [ ] 关键结论有 refs（CVE/CWE/RFC/标准编号）
- [ ] 无可直接武器化的 exploit 代码

## 禁止事项

- 不要出纯背诵题作为主题（"列举中断下半部三种机制"只能做 L1 入口）
- 不要出有争议/无定论的题当标准答案题（可作开放讨论题并注明）
- 不要在候选人题面中泄露追问方向与答案
- 不要保留真实案例中的公司敏感信息
- 不要所有题同一难度（失去区分度）
- 不要评分标准只有"正确/错误"两档（Markdown 用 0~4，HTML 用 A~E）
- 不要用通用八股题替代简历锚点（入口 A）
- 不要出只讲攻不讲防的安全题（攻防对称强制）
- 不要提供可直接复用的完整 exploit / 免杀代码 / 真实目标信息
- 不要把自动总结直接作为录用依据（须面试官复核）
