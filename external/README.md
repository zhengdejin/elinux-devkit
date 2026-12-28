# external/ —— 第三方技能

本目录放**整目录来源**的第三方技能，与套件自有技能隔离：

- 不注册为套件技能（Claude Code 插件只扫 `skills/`；README 方式二的 symlink 也只扫 `skills/*/`）
- 不做套件结构回归（`evals/run_evals.py` 的 `iter_files` 排除 `external/`）
- **保留文件一字不改**；只做整目录删除。升级时整目录替换
- 许可独立于套件（套件 Apache-2.0），各自带 `LICENSE*` / `NOTICE` / `THIRD_PARTY_NOTICES.md`

唯一的入口是套件自有的薄 wrapper `skills/el-archify/`，它用覆盖声明压过 archify 的默认行为（proactive 生成页面、`.archify/` 产物目录、联网检查更新）。**不要直接读 `external/archify/SKILL.md` 来使用 archify。**

## archify

| 项目 | 值 |
|---|---|
| 来源 | https://github.com/tt-a1i/archify |
| 版本 | 3.3.3（`skill-release.json`：`skillId: archify`, `channel: stable`） |
| 许可 | Apache-2.0 / MIT 双许可，见 `archify/LICENSE`、`archify/LICENSE-MIT`、`archify/NOTICE`、`archify/THIRD_PARTY_NOTICES.md` |
| 用途 | 10 种经校验的原生图（architecture / workflow / sequence / dataflow / lifecycle / erd / class / tree / timeline / waterfall）+ explainer 一页报告 |
| 体积 | 约 6.8 MB（原 25 MB） |
| 运行要求 | node ≥ 18；画图的 `finalize` 需 Chrome / Edge（browser-check），explainer 不需要 |

### 删除清单与理由

| 删除 | 大小 | 理由 |
|---|---|---|
| `modules/` | 17 MB | code-analysis 仓库架构诊断，与套件无关。`bin/finalize.mjs` 对它的两处 import 都在 `try/catch` 内，删除后"架构诊断推荐"静默跳过 |
| `pr/` | 193 KB | PR / diff 可视化。只有 `bin/archify.mjs` 的 `pr` 命令动态 import 它 |
| `examples/` | 376 KB | showcase 示例。只被 `doctor` 与 `demo` 引用；画图示例由 `skills/el-archify/references/diagram-examples.md` 替代 |
| `story/`（除 `vendor/`） | 474 KB | 导览 / 视频导出。**`story/vendor/` 必须保留**：`renderers/shared/svg-bake.mjs:5` 顶层 `import '../../story/vendor/html-parser.mjs'`，`export-svg` 命令走这条路，删了就崩 |

`references/` 中与已删功能相关的文件（`story-authoring.md`、`pr-review.md`、`repository-authoring.md` 的 code-analysis 段）**保留**——删文件等于改内容；wrapper 只点名所需章节，不会误入。

### 已知副作用（均非 wrapper 承诺的路径）

- `archify demo` 报错（缺 `examples/web-app.architecture.json`）
- `archify doctor` 报 code-analysis 缺失与 examples 夹具缺失
- `archify start` / `code-analysis` / `story` / `pr` 命令报 module not found
- architecture `finalize` 不再出现"架构诊断"（Architecture Diagnosis）推荐
- `archify/SKILL.md` 的 Type router 指向 `examples/<type>.json`，该目录已不存在

### 升级方法

1. 用新版替换整个 `external/archify/`（先 `rm -rf` 再复制，不要覆盖合并）
2. 重复上面的删除：`modules/`、`pr/`、`examples/`、`story/` 除 `vendor/` 外
3. 确认 wrapper 点名的文件仍在：`references/authoring-defaults.md`、`references/explainer-authoring.md`、`schemas/*.schema.json`、`story/vendor/`、`renderers/shared/svg-bake.mjs`
4. `cd <套件根> && python evals/run_evals.py`（`--skill el-archify` 会检查 wrapper 对 archify 文件的引用）
5. 冒烟：
   ```bash
   ARCHIFY_UPDATE_CHECK_DISABLED=1 node external/archify/bin/archify.mjs finalize explainer <任一 candidate.archify.md> /tmp/x.html --json
   ARCHIFY_UPDATE_CHECK_DISABLED=1 node external/archify/bin/archify.mjs export-svg /tmp/<某个 architecture.html> /tmp/x.svg light
   node skills/el-archify/scripts/build_deck.mjs /tmp/x.html /tmp/x.deck.html
   ```
6. 若 explainer 的 DOM 锚点变了（`data-archify-artifact="explainer"`、`#answer`、`section.panel`、`.masthead[data-title]`、`.diagram-preview`），`build_deck.mjs` 会报"archify 结构变化"并退出——按新结构更新它，不要改 archify
7. 新版若把 SVG 主题变量改名（`--text`、`--arrow`、`--lane-fill` …），更新 `build_deck.mjs` 的 `deckCss()` 映射块
