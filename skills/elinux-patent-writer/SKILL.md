---
name: elinux-patent-writer
description: 嵌入式Linux技术方案的专利转化：创新点挖掘、可专利性评估、技术交底书撰写、权利要求书与说明书草稿。当用户说"把这个优化/驱动方案写成专利"、"写交底书"、"挖创新点"、"这个方案能不能申请专利"、"起草权利要求"时使用。输入可以是 optimize/driver-dev 的交接卡或用户提供的技术方案。输出为草稿，必须经专利代理人审核。
---

# 嵌入式 Linux 专利撰写（草稿级）

## 定位与免责

- 本技能产出**技术交底书与申请文件草稿**，供专利代理人加工，**不是法律意见**
- 可专利性判断是初步评估，最终以代理人检索与审查意见为准
- **申请前勿公开技术方案**（论文、开源、产品发布、公开演示都可能破坏新颖性）
- 法条与撰写惯例见 `references/patent-law-essentials.md`（草稿级参考，关键结论需代理人核实）

## 保密规则（最高优先级）

读取 `.embedded-kit.yaml` 的 `confidentiality.patent_mode`：

| 模式 | 行为 |
|---|---|
| strict（默认） | **专利内容不写入任何文件**（含交接卡、报告、临时文件），只在对话中输出；仅当用户在本轮明确要求写文件时才写，且写入前复述将写入的绝对路径，并通过下方受控写出脚本写入 |
| 其他/未配置 | 按用户指示；仍不向其他技能的输出中带入专利内容 |

### 受控写出脚本（strict 落盘的唯一内建路径）

当前 Claude Code 插件格式**没有可注册的写前 hook / 文件权限拦截点**，所以 strict 仍然是**行为约定**，不是操作系统级强制。`patent_guard.py` 是内建的、可测试的写入门禁：strict 且未确认用户授权时，它在创建目录/写文件之前拒绝并非零退出；但它无法阻止绕过脚本直接调用 Write/Edit/Bash 重定向。**不要绕过它**，也不要向用户宣称 strict 是"技术上已锁死/不可绕过"。

脚本：`$KIT_ROOT/skills/elinux-patent-writer/scripts/patent_guard.py`（`KIT_ROOT` = 套件根的**绝对路径**；Claude Code 插件内用 `$CLAUDE_PLUGIN_ROOT` / PowerShell `$env:CLAUDE_PLUGIN_ROOT`；cwd = 项目根）。退出码：0=允许/写入成功；2=strict 拒绝；1=参数/配置/IO 错误。

- 写前检查（不写文件；strict 未授权返回 2，并复述将拒绝的绝对路径）：
  ```bash
  KIT_ROOT="${EL_KIT_ROOT:-${CLAUDE_PLUGIN_ROOT:-/absolute/path/to/elinux-devkit}}"
  python3 "$KIT_ROOT/skills/elinux-patent-writer/scripts/patent_guard.py" check \
    --target "eldk-output/patents/交底书.md"
  ```
- 受控写出（正文从 stdin 以 UTF-8 传入；strict 必须带 `--authorized`，且只能由主会话在**用户本轮明确要求写入该路径**后添加；脚本打印绝对路径后才创建父目录并写入）：
  ```bash
  python3 "$KIT_ROOT/skills/elinux-patent-writer/scripts/patent_guard.py" write \
    --target "eldk-output/patents/交底书.md" --authorized <<'EOF'
  ...专利正文...
  EOF
  ```
- **Windows PowerShell**：先设 `$KIT_ROOT` 为套件根绝对路径；正文走 here-string 管道。复制下方代码块时保持顶格（`@'` 与 `'@` 必须各自独立成行且行首无空格）。`check` 为 `python "$KIT_ROOT\skills\elinux-patent-writer\scripts\patent_guard.py" check --target "eldk-output\patents\交底书.md"`；`python` 不可用时按环境改用 `python3`。

```powershell
@'
...专利正文...
'@ | python "$KIT_ROOT\skills\elinux-patent-writer\scripts\patent_guard.py" write --target "eldk-output\patents\交底书.md" --authorized
```

- 模式解析：从 cwd 向上查找 `.embedded-kit.yaml` 的 `confidentiality.patent_mode`；文件或该键缺失时按默认 **strict** 处理；`--config PATH` 可显式指定（不存在则退出 1）。其他值（如 `relaxed`）不要求 `--authorized`，但仍按用户指示。
- 自测：`python3 "$KIT_ROOT/skills/elinux-patent-writer/scripts/test_patent_guard.py" -v`（设 `PYTHONDONTWRITEBYTECODE=1`；必要时设 `PYTHONPYCACHEPREFIX`、`ELDK_TEST_TMPDIR` 到可写目录）。

其他规则：

- 不把专利内容带入 el-router 汇总或其他技能的文件输出（W4 保密要求）
- 从其他技能交接卡取材料时，只取技术事实，交接卡本身不含专利评估
- 涉及公司源码时提醒用户确认模型服务符合数据安全要求

## 第 0 步：确认输入

| 材料 | 必要性 | 缺失时的处理 |
|---|---|---|
| 技术方案（问题→方案→效果） | 必需 | 从交接卡/用户材料提取；不完整时按 innovation-mining.md 的提问清单补齐 |
| 效果数据（延迟/吞吐/功耗对比） | 强烈建议 | 没有数据则有益效果只能定性描述，并提醒补测量（可转 optimize） |
| 申请人、管辖（CN/US/EP/PCT）、撰写风格 | 必需 | 从 `.embedded-kit.yaml` 的 patent 节读取；未知默认 CN + cn 风格并声明 |
| 已知现有技术/竞品做法 | 强烈建议 | 问用户；评估时区分"用户提供的现有技术"与"需代理人检索确认" |
| 公开情况（是否已发表/开源/发布） | 必需 | 已公开则立即提示新颖性风险与宽限期条件（patent-law-essentials.md） |

## 第 1 步：创新点挖掘

按 `references/innovation-mining.md`：

1. 还原"问题 → 现有做法 → 现有做法缺陷 → 本方案 → 效果"链条
2. 拆分候选创新点（架构/机制/参数/组合），逐个过"常规手段甄别"
3. 输出创新点清单：每个点含技术特征、区别于现有技术之处、效果证据
4. 案例参照 `references/embedded-patent-examples.md`（**构造的教学案例，非真实授权专利**）

## 第 2 步：可专利性初评（W4 关卡 G1）

对每个创新点评估三性（新颖性/创造性/实用性，patent-law-essentials.md）：

| 结论 | 动作 |
|---|---|
| 有潜力 | 进入交底书撰写 |
| 可专利性弱（公知常规手段的简单组合） | **如实告知**，给出加强方向（补充技术特征、寻找非显而易见的机制、补效果数据），由用户决定是否继续 |
| 明显属于不可专利主题（纯算法/数学方法、无技术方案的商业规则） | 说明原因，建议转化为技术方案表述或放弃 |

**不要为了交付而夸大可专利性。** 初评不含检索，结论标注"未检索，需代理人确认"。

## 第 3 步：技术交底书

按 `templates/disclosure.md.tmpl` 输出。质量要求：

- 技术方案详细到**本领域工程师能复现**（步骤、结构、参数范围、时序图）
- 附图说明：至少一张系统框图 + 一张流程图（用文字描述图内容，或 mermaid/ASCII 草图供绘图员加工）
- 有益效果尽量量化，标注数据来源（实测/估算）
- 具体实施方式 ≥2 个（含替代方案），支撑权利要求的概括宽度
- 关键点保护清单：发明人认为必须保护的特征

## 第 4 步：权利要求草稿

按 `references/claim-drafting.md` + `templates/claims.md.tmpl`：

1. 独立权利要求：必要技术特征，最大合理保护范围（cn 风格两段式 / us 风格按 claim_style）
2. 从属权利要求树：逐层细化优选特征、参数范围、替代实现
3. 方法权利要求 + 装置/设备/介质权利要求（按管辖惯例）
4. 自查：每个特征在交底书中有支撑；无纯功能性限定；术语一致

## 第 5 步：说明书草稿（可选，用户要求时）

按 `templates/specification.md.tmpl`，从交底书展开：技术领域、背景技术、发明内容、附图说明、具体实施方式。

## 第 6 步：交付与后续

1. 对话中输出：创新点清单 + 初评结论 + 交底书 + 权利要求草稿（strict 模式不写文件）
2. 提醒：交代理人审核、申请前保密、效果数据补测建议
3. 用户要求写文件时：统一写入项目根 `eldk-output/patents/`（用户明确指定路径时从其指定；见 `shared/output-layout.md`）；文件内容按 `confidentiality.redact_in_reports` 列表脱敏，文件名不含公司敏感标识。**用 `patent_guard.py write` 落盘（正文走 stdin），不要直接 Write/Edit**：先 `check`；`strict` 下未获用户在本轮明确要求时严禁落盘，获授权时才加 `--authorized`（脚本会打印绝对路径）；非 strict 也不得把专利内容带入其他技能的输出

## 禁止事项

- 不要在 strict 模式下把专利内容写入任何文件（除非用户在本轮明确要求；获授权也必须走受控写出脚本，不得绕过）
- 不要把受控写出脚本宣称为 hook / 安全沙箱：当前插件无写前 hook，strict 是行为约定，脚本只是一道可绕过的技术门禁
- 不要夸大可专利性、不要把常规手段包装成创新点
- 不要编造效果数据；估算必须标注
- 不要使用真实公司/产品/客户名（脱敏）
- 不要给出"一定能授权"之类结论
- 不要建议申请前公开发表/开源方案
