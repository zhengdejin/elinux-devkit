# 权限边界：默认只允许纯读工具，不自动合并任何 Bash 白名单

## 结论

- **插件安装不会自动授予 Bash/写文件权限。** 本套件不再把 `settings.permissions.allow` 放在 `.claude-plugin/plugin.json`：Claude Code 插件 manifest 的 `settings` 仅 `agent` / `subagentStatusLine` 生效，其他键会被丢弃，不能拿来做权限承诺（见 [Plugin manifest reference](https://code.claude.com/docs/en/plugins/manifest-reference)）。
- 需要免确认时，用户可自行把 `shared/permissions.json` 的 `permissions.allow` 合并到**自己的** `~/.claude/settings.json`；这是可选、需人工复核的用户级配置，不是插件自动行为。
- 这份可选清单只有 `Read`、`Grep`、`Glob` 三个纯读工具。**不包含任何 Bash 前缀规则**。

## 为什么不放行“看起来只读”的 Bash

通配前缀无法约束子命令/参数的实际副作用，例如：

- `find:*` 可加 `-delete` / `-exec`；`rg:*` 可用 `--pre` 拉起命令；
- `git branch:*` 可创建/删除分支；`git log/diff/show` 可用 `--output=` 写文件；
- `cat/echo` 等可配合重定向写文件；`cd` 会改变后续相对路径语义。

套件脚本也不是天然只读：`quality_gate.py` 默认写评分记录，`loop_guard.py record/reset` 写状态，`export_audit.py --manifest`、`md2deck.mjs`、`build_deck.mjs`、`run_evals.py --gen-prompts`、`filter_expected.py --outdir` 都会写文件。

因此：**所有 Bash 命令、远程执行、编译/刷写、生成报告、写评分记录都走正常确认**。确需只读时可使用明确的只读/no-record 模式（例如 `quality_gate.py --list-records`、带 `--check-report` 的 `quality_gate.py --no-record`、`loop_guard.py status`、`export_audit.py --json` 不传 `--manifest`）；它们仍不会被加入自动免确认清单。

## 仍属高危确认项

- 写入类工具：`Edit` / `Write` / 任意 Bash 重定向；生成文件/记录/清单同样算写入。
- git 写操作：`git commit`、`push`、`checkout`、`reset`、`rebase`、`branch` 带写参数等。
- 远程执行（`elrun.py` / `ssh`）、编译、加载模块、刷写/重启板卡。
- 专利 `strict`：不落盘；需要落盘必须用户明确授权，并由写出守卫检查。

## 校验建议

更新自己的用户权限后，在目标 Claude Code 版本中做一次真实安装/工具调用验证；不要只凭 JSON schema 通过就认为权限已生效。套件不再声称“插件自带 41 条免确认许可”。
