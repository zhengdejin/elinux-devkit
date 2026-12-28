# panel-budget.md —— explainer 面板配额与起草模板（中文）

目的：让 agent 在写 `candidate.archify.md` 时就把每个面板控制在 1920×1080 以内，而不是事后靠 `build_deck.mjs` 溢出回炉。

- **总配额**：结论 + **≤ 8 个面板** + 来源 → deck ≤ 11 页。
- **单页可用区域**：1920×1080 舞台，扣掉顶栏 52px、页内边距、页脚，内容区约 **1920 × 940**。
- 下表数值是**起始估计**（未经逐项渲染验证）；`build_deck.mjs` 的溢出报告是最终裁判，首次溢出后回填本表。

## 1. 单面板配额

| 组件 | 上限 | 说明 |
|---|---|---|
| `@sequence` | ≤ 6 个 participant、≤ 10 条 message | 超过则横向拥挤、标签缩小 |
| `@workflow` | ≤ 12 个节点、≤ 3 条分支 | 纵向可读 |
| `@architecture` | ≤ 15 个节点、≤ 3 个 boundary | |
| `@tree` | ≤ 20 个节点、深度 ≤ 4 | |
| `@lifecycle` | ≤ 10 个状态 | |
| `@timeline` | ≤ 12 个事件、≤ 3 条 lane | |
| `@erd` | ≤ 6 个实体、每实体 ≤ 8 字段 | 更多则拆成两个面板 |
| `@steps` | ≤ 8 步 | 与图同面板（guided）时 ≤ 6 步 |
| Markdown 表格 | ≤ 8 行 × ≤ 5 列 | 单元格 ≤ 30 字 |
| `@facts` / `@callout` | ≤ 6 项 / ≤ 3 条 | |
| 普通文字面板 | ≤ 4 段、每段 ≤ 3 句 | 与 explainer Writing 规则一致 |

## 2. 排版建议

- **图 + 对应 `@steps` 放同一个面板**才会左右并排（guided 布局，图占 58%、步骤占 38%）。分开放则各占一页、右侧空一大片。
- 比较类用 Markdown 表格，单元格用 `{good:采用}` / `{caution:补充}` / `{bad:不采用}` 标结论，渲染成带图标的彩色徽标。
- 需要读者动手验证的用 `@steps`；需要读者注意的坑用 `@callout`。
- 结论**只加粗一句关键判断**，整段加粗会被 writing 规则警告"nothing stands out"。

## 3. 起草语法速查（踩过的坑）

| 写法 | 正确 | 错误 |
|---|---|---|
| 来源行号 | `lines=412:418` | `lines=412-418` |
| `@steps` 列顺序 | `\| id \| title \| detail \| diagram-id \| node \|` —— 第 4 列是**图 id**，第 5 列是**裸节点 id** | `\| … \| probe-path.drv \| probe-path \|`（写反 / 带前缀） |
| 步骤 id | 全局唯一：`sysfs1`、`sysfs2` | 两步都叫 `sysfs` |
| 时序图自消息 | 不允许 `from == to` | `bus \| bus \| 内部匹配 \|` |
| 时序图 y | ≥ 160，逐条递增 | `y: 140` |
| 节点 / 图 / 面板 id | 同一命名空间，全部唯一 | 图叫 `probe`，面板也叫 `probe` |

失败时 receipt 的 `diagnostics[].message` 会指出**行号、组件和修复示例**，照它改。

## 4. 中文示例草稿（W1 故障闭环，已通过 finalize + build_deck）

对象：一次 sht30 驱动 probe 阶段 NULL 解引用。结论先行 + 时序图（为什么会走到 probe）+ 方案对比表 + 验证步骤。

```md
# sht30 驱动 probe 阶段 NULL 解引用：根因与修复

**`sht30_probe()` 在设备树节点缺少 `compatible` 匹配项时直接解引用 `client->dev.of_node`，而 i2c core 在 `of_match_device` 失败后仍会走到 probe，导致 `of_node` 为空。**

- 调用栈定位到 `sht30_probe+0x48`，对应源码 `drivers/iio/temperature/sht30.c:212` 的 `of_property_read_u32(client->dev.of_node, …)`。
- 该板 DTS 把传感器挂在了 `i2c@2` 而非 `i2c@3`，但 `compatible` 写成了厂商私有字符串，未命中驱动的 `of_match_table`。
- i2c core 的 `i2c_device_probe` 在 `of_match_device` 失败后回退到 `id_table` 匹配；`id_table` 命中后 `client->dev.of_node` 仍为 NULL。

@answer scope="Linux 6.1.75 · i2c core · 单次复现"
@meta locale=zh-CN
@source dts title="板级 DTS（evb1.dts）" path=arch/arm64/boot/dts/evb1.dts lines=412:418
@source drv title="sht30 驱动 probe" path=drivers/iio/temperature/sht30.c lines=205:236

## probe 为什么会在 of_node 为空时被调用？

@sequence id=probe-path title="i2c core 匹配与 probe 调用"
| actor core | i2c core | backend |
| actor drv | sht30 驱动 | frontend |
| core | drv | of_match_device() 失败 | security |
| core | drv | 回退 i2c_match_id() 命中 | emphasis |
| core | drv | probe(client, id) | emphasis |
| drv | core | of_property_read_u32(NULL) → Oops | security |
| drv | core | return -EINVAL（修复后） | return |

## 修复方案怎么选？

| 方案 | 改动 | 风险 | 结论 |
| --- | --- | --- | --- |
| A. probe 内判空 `of_node` | 2 行，仅驱动 | 无 | {good:采用} |
| B. 修 DTS 的 compatible | 1 行，仅板级 | 其他板可能复现 | {caution:补充} |
| C. i2c core 在 of_match 失败时不调 probe | 改子系统 | 影响 all i2c drivers | {bad:不采用} |

## 修复后如何验证？

@steps id=verify-steps
| fix | 打补丁 | probe 入口加 `if (!client->dev.of_node) return -EINVAL;` | probe-path | drv |
| build | 编译烧写 | `make dtbs && make Image`，烧写后重启 | probe-path | core |
| dmesg | 看启动日志 | 应出现 `sht30 3-0044: of_node missing, skip` 而非 Oops | probe-path | drv |
| sysfs1 | 确认未注册 | `ls /sys/bus/iio/devices/` 不应出现 sht30 | probe-path | drv |
| dts | 修 DTS 后再测 | 把 compatible 改为 `sensirion,sht30`，重新烧写 | probe-path | core |
| sysfs2 | 确认已注册 | `/sys/class/hwmon/hwmon3/temp1_input` 可读 | probe-path | drv |
```

产出：6 页 deck（封面 / 结论 / 时序图 / 对比表 / 验证步骤 / 来源），无溢出。

若想让验证步骤与时序图并排，把 `@steps` 移到时序图那个 `##` 下面，并删掉 `probe-path` 面板标题——两者同一个面板即触发 guided 布局。
