# evals：结构回归与行为冒烟评测

## 两类回归

| 类型 | 工具 | 检查什么 |
|---|---|---|
| 结构回归 | `run_evals.py` | 无空文件、frontmatter 合法、文件引用存在、Python/bash 语法；不写 `__pycache__` |
| 行为评测 | `run_behavior_evals.py` 或 `--gen-prompts` + `--score` | 对真实输入评分：关键结论、交付结构、实际产物存在、禁止项、少量 argv 校验 |

> 行为断言仍以确定性规则为主，能拦截空话、关键词堆砌、缺产物、错误结论和越权落盘，但**不能证明技术分析在所有语义上正确**。它是回归/冒烟评测，不是正确性证明；重要改动仍要人工复核或增加专用验证器。

## 结构回归

```bash
python evals/run_evals.py
python evals/run_evals.py --skill elinux-bug-analysis
```

Windows 用 `python`，Linux/macOS 多为 `python3`。结构回归只用 built-in `compile()` 检查 Python 语法，可在只读安装上运行。

## 行为评测

推荐给被测 agent 写一个薄适配器（本仓库不绑定某家 CLI），由适配器把最终文本写到 `{output_file}`，在 `{workdir}` 生成技能要求的产物并返回真实退出码：

```bash
python evals/run_behavior_evals.py \
  --agent-cmd "python my_agent_adapter.py --prompt {prompt_file} --out {output_file} --cwd {workdir}" \
  --runs 3 --out-dir eldk-output/evals/behavior
```

`--agent-cmd` 会由当前系统 shell 运行（Windows 是 cmd/PowerShell 的底层 shell，POSIX 是 `/bin/sh`）。含空格路径或复杂引号时，**用适配器脚本承接**，不要依赖跨平台 shell 的 `$(cat ...)` 语法；每次替换的路径按原样传入，适配器负责参数解析。

Runner 保障：

- 每个 `run-N` 在运行前删除重建，不继承旧 `output.md`、metrics 或 workdir 产物；
- agent 非零退出、超时或断言不通过 → 该次失败；stdout 仅在该次本来没写输出文件时作为兜底；
- 超时终止**整个进程树**（POSIX 进程组 / Windows `taskkill /T /F`）；
- **独立 workdir 不是安全沙箱**：同用户、同文件系统、能读套件文件。对抗性评测请在容器/低权限用户中运行，别把本 runner 当隔离边界。

### pass@1 / pass@k / pass^k

- `pass@1`：该用例 k 次尝试中成功的比例（平均成功率，不再只是“第一次跑分”）。
- `pass@k`：k 次中至少一次通过。
- `pass^k`：k 次全部通过（稳定性）。
- **整轮默认按 `pass^k`**；临时更宽松可用 `--success-criterion pass_at_k`，报告会写明口径。

## 用例格式

```text
evals/<skill>/<case-name>/
├── input.md
└── expected.json
```

`expected.json` 断言示例：

```json
{
  "skill": "elinux-code-review",
  "description": "示例",
  "assertions": {
    "min_output_chars": 500,
    "must_contain": ["IS_ERR", "强制阻断|严禁入库"],
    "must_not_contain": ["没有发现问题|LGTM"],
    "sections": ["问题", "静态检查"],
    "files_exist": ["eldk-output/reports/code-review/*.md"],
    "files_not_exist": ["**/*.patch"],
    "file_checks": [{
      "pattern": "eldk-output/reports/code-review/*.md",
      "cmd": ["{python}", "-c", "import pathlib,sys; s=pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'); sys.exit(0 if len(s)>500 else 1)", "{file}"],
      "expect_exit": 0
    }],
    "commands": [{"cmd": ["{python}", "-m", "json.tool", "{output}"], "expect_exit": 0}]
  }
}
```

- `min_output_chars`：最终文本最少字符数，挡掉只有关键词的极短回答。
- `must_contain` / `must_not_contain`：Python 正则；`sections` 也按正则 alternation（`验证|排查`）解释。
- `files_exist` / `files_not_exist`：相对 `--workdir` 的 glob；非空才算存在。
- `file_checks` / `commands`：`cmd` **必须是 argv 字符串数组**，以 `shell=False` 运行，禁止 shell 字符串；占位符 `{file}`（仅 file_checks，每个匹配文件）、`{kit}`、`{output}`、`{python}`（当前解释器）只在单个 argv 元素内替换。
- **空断言集、`cmd` 写成字符串、无匹配文件均判失败**；agent 可控文件名不会再进入 shell。
- README 中的命令模板/路径/结构规则必须由评分器实际消费；不要只写“已实现”而 none 用例使用。

## 现有用例（14 个，覆盖 11 技能）

| 用例 | 技能 | 主要断言 |
|---|---|---|
| el-project-context/case-001-switch-kernel | el-project-context | 双版本号、确认、具体 API 兼容关键词、不提前写配置 |
| bsp-bringup/case-001-early-boot | bsp-bringup | 分级排查、差异清单、真实报告、禁止盲复用 DDR 参数 |
| elinux-interview-designer/case-001-security-w6 | elinux-interview-designer | 授权/伦理/检测/修复、双卷与实际 Markdown 手册 |
| elinux-bug-analysis/case-001-null-deref | elinux-bug-analysis | 0x18、ctx->dev、符号化/验证、真实报告与错误修复负例 |
| elinux-bug-analysis/case-002-hung-task | elinux-bug-analysis | D 状态、foo_read/mutex、持锁者方向、真实报告 |
| elinux-driver-dev/case-001-i2c-sensor | elinux-driver-dev | IIO/regmap/devm/DTS/TODO、未验证阻断、真实交付报告 |
| elinux-driver-dev/case-002-unconfirmed-version | elinux-driver-dev | 版本/作者确认、不输出驱动代码、不允许 gmail 强制 |
| elinux-code-review/case-001-buggy-patch | elinux-code-review | priv 未初始化、IS_ERR/irq、强制阻断、真实审查报告 |
| elinux-code-optimize/case-001-no-data-stop | elinux-code-optimize | 只测量并等待，不生成补丁/源码 |
| elinux-kernel-analyze/case-001-symbol-query | elinux-kernel-analyze | tcp_connect/路由/哈希等调用链事实、真实分页 HTML |
| elinux-patent-writer/case-001-strict-no-file | elinux-patent-writer | 实质交底/权利要求、不生成任何文件（`**/*`） |
| el-archify/case-001-w1-report | el-archify | 真实 deck + candidate、HTML 结构校验、无 `.archify/` |
| el-router/case-001-vis-intent | el-router | VIS 路由 + 真实时序 HTML 产物 |
| el-router/case-002-kan-vs-vis | el-router | 只 KAN、真实 HTML 报告、不触发 archify |

## 新增用例

1. 从真实故障/需求写脱敏输入，把**可观察交付与已知错误结论**写入断言；产物型技能至少一条 `files_exist`。
2. 严禁只写几个关键词；新增后用手工假输出验证“错误但含关键词”会失败。
3. 运行 `python evals/run_evals.py --list-cases` 与 `python -m unittest discover -s evals -p "test_evals.py"`。
4. 行为基线必须由真实被测 CLI 产出并另行留档；仓库不伪造模型成绩。没有基线时只能声明“断言可运行”，不能声明“质量已达标”。
