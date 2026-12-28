# 上游提交规范（upstream 标准审查用）

> vendor/原厂树审查时只保留第 1 节（提交信息质量）与第 5 节（binding），其余跳过。团队补充约定见 `shared/coding-style.md` 第 8、9 节。

## 1. 提交信息

```
<subsystem>: <driver/组件>: <祈使句摘要，≤75 字符>

<为什么改：问题现象、背景、根因>
<怎么改：方案要点与取舍>
<测试情况：平台、方法、结果>

Fixes: <12位sha> ("<原提交标题>")      # 修复必填
Signed-off-by: Name <email>
```

| 检查项 | 常见问题级别 |
|---|---|
| 标题祈使句（"Fix ..."、"Add ..."），不用过去式/名词短语 | Minor |
| subsystem 前缀与 MAINTAINERS 中该目录的惯用前缀一致（`i2c: foo:`、`dt-bindings: iio: ...`） | Minor |
| 正文说清"为什么"，不复述 diff | Major（只有标题没有正文时） |
| 修复类带 Fixes 标签，sha 12 位、标题原文加引号括号 | Major |
| Signed-off-by 齐全（作者链） | Major |
| 一个提交一件事 | Major |

```bash
# 核对 Fixes 标签格式与 sha 存在性
git log --oneline -1 <sha>
# 内核自带脚本检查提交信息
scripts/checkpatch.pl --strict -g HEAD
```

## 2. 补丁拆分与 series

| 规则 | 说明 |
|---|---|
| 一个提交一个逻辑改动 | 格式调整、重构、功能、修复分开；review 时看到混合提交即 Major |
| series 顺序 | 准备性重构在前，功能在中，binding/文档可独立；每个提交都可编译（bisect 友好） |
| 修复独立 | 修复补丁不夹带新功能，便于回移 stable |
| 封面信 | ≥2 个补丁建议 cover letter（`git format-patch --cover-letter`），说明整体动机与测试 |
| 版本演进 | 重发时 `[PATCH v2]`，cover letter 或 `---` 线下写 changelog；不在正文留"v2: 改了啥" |

**审查识别**：diff 中出现与标题无关的文件/改动 → 拆分问题；series 中某提交单独 checkout 后编译断裂 → bisect 问题（有源码树时抽查）。

## 3. 静态检查门槛

| 工具 | 门槛 |
|---|---|
| checkpatch --strict | 无 ERROR；WARNING/CHECK 逐条处理或说明理由（`--ignore` 需正当） |
| sparse（C=2） | 新增代码无新告警；`__user`/`__iomem`/`__le32` 注解完整 |
| W=1 编译 | 无新 warning |
| smatch/coccinelle | 真问题修复，误报记录 |
| dt_binding_check | 新/改 binding 必过 |

完整构建检查用 elinux-driver-dev `check_driver.sh`；patch 级快查用本技能 `run_static_checks.sh`。

## 4. 维护者与发送

```bash
# 收件人列表（维护者 + 列表 + 相关人）
scripts/get_maintainer.pl --git --no-rolestats <patch文件>
# 发送（配置好 sendemail 后）
git send-email --to=<maintainer> --cc=<list> *.patch
```

| 检查项 | 说明 |
|---|---|
| 收件人覆盖 | get_maintainer 输出的维护者与邮件列表都要覆盖；漏列表是常见退稿原因 |
| 抄送相关人 | Fixes 指向的原作者、近期改过该文件的人（`git log --format='%an <%ae>' -- <file>`） |
| 纯文本 | 邮件客户端不得转 HTML/折行；git send-email 保证 |
| 回复评审 | 逐条回复，改完重发整组并标 vN；不顶帖（no top-posting） |
| 回复节奏 | 维护者通常 1~2 周；ping 间隔 ≥1 周，附原链接 |

## 5. 设备树 binding

- 新 compatible 必须有 YAML binding，`make dt_binding_check` 通过（编写规范见 elinux-driver-dev `dt-bindings.md`）
- binding 与驱动**同 series**：通常 binding 在前或独立提交，驱动引用之
- DTS 板级改动与驱动改动分开提交（不同维护者树）
- vendor 前缀已登记；未登记的前缀先提交 vendor-prefixes 补丁

## 6. 常见退稿原因速查

| 退稿意见 | 对应审查项 |
|---|---|
| "Please split this patch" | 第 2 节 |
| "Missing Fixes tag" | 第 1 节 |
| "checkpatch complains" | 第 3 节 |
| "You need a DT binding" | 第 5 节 |
| "Not cc'd the list" | 第 4 节 |
| "This breaks bisect" | 第 2 节 |
| "Describe why, not what" | 第 1 节 |
| "Use devm_/subsystem X instead" | 正确性/可维护性维度（checklist） |

## 7. stable 回移（修复类）

- 修复提交被合入后，stable 团队按 Fixes 标签自动挑选；`Cc: stable@vger.kernel.org` 可显式标注
- 不能直接应用的修复需要单独发 backport 补丁到 stable，说明原提交 sha 与适配差异
- 审查修复补丁时确认：改动最小、无新功能、Fixes 正确——这三点决定能否顺利回移