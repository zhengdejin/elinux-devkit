# 驱动交付说明模板

> 由 elinux-driver-dev 使用。随代码一起交付。

---

## 概述

| 项 | 值 |
|---|---|
| 驱动名称 | {{sht3x-custom}} |
| 设备 | {{Sensirion SHT30 温湿度传感器}} |
| 总线 / 地址 | {{I2C, 0x44}} |
| 子系统 | {{IIO / input / 字符设备 / ...}} |
| 目标内核 | {{6.1.y}}（API 兼容范围：{{≥5.15}}；version_confirmed: {{true}}） |
| 交付形态 | {{主线提交 / 原厂树内 / out-of-tree}}（决定团队 GPIO 命名是否豁免） |
| 作者 | {{user.name}} <{{user.email}}>（来自 `.embedded-kit.user.yaml`；须为真实可验证、能签署 DCO 的署名，未确认时 TODO(AUTHOR) 占位，不代表可交付） |
| 生成方式 | AI 生成（elinux-driver-dev），合入前须人工审核并上板验证 |
| License | GPL-2.0 |

## 交付文件

| 文件 | 说明 |
|---|---|
| `drivers/{{iio/humidity}}/{{xxx}}.c` | 驱动源码 |
| `Documentation/devicetree/bindings/{{...}}.yaml` | DT binding |
| `drivers/{{...}}/Kconfig`、`Makefile` 片段 | 编译配置 |
| `arch/{{arm64}}/boot/dts/{{...}}.dts` 片段 | 设备树节点示例 |

## 设计说明

- **用户接口**：{{sysfs 属性 / 设备节点 / IIO 通道列表}}
- **并发模型**：{{哪些数据由哪个锁保护}}
- **中断处理**：{{threaded irq / 无中断（轮询）}}
- **电源管理**：{{runtime PM / system sleep 回调}}
- **关键假设**：{{例如：未使用 ALERT 引脚}}

## 电源与控制信号

| 信号 | DT 属性 | 获取方式 | 初始状态 | 有效电平（DT） | 备注 |
|------|---------|---------|---------|--------------|------|
| {{VDD}} | {{vdd-supply}} | {{regulator}} | - | - | |
| {{RESET}} | {{oem,rst-gpio}} | {{gpiod（optional）}} | {{断言（复位中）}} | {{ACTIVE_LOW}} | |
| {{EN}} | {{oem,en-gpio}} | {{gpiod（optional）}} | {{关闭}} | {{ACTIVE_HIGH}} | |

- 上电时序：{{VDD → (TODO: tPWR) → EN=1 → RESET 释放 → (TODO: tBOOT) → 读 Chip ID}}
- 下电时序：{{RESET 断言 → EN=0 → VDD 关闭}}（与上电严格相反）
- 休眠策略：{{断电 + regcache 恢复 / 保持供电 / 唤醒源不断电}}
- 时序待确认项：{{N}} 处（已计入 TODO(DEVICE-SPECIFIC) 统计）

## 待补充项（TODO(DEVICE-SPECIFIC)，共 {{N}} 处）

> TODO 责任人/联系方式取自个人配置：`user.todo_owner`（缺省 `user.name`）、`user.todo_contact`（缺省 `user.email`）；未配置写 `TODO(OWNER)`。

| 文件:行号 | 待补充内容 | 需查阅的手册章节 | 责任人 | 联系方式 |
|----------|-----------|----------------|--------|----------|
| {{xxx.c:42}} | {{Chip ID 寄存器地址及值}} | {{datasheet §X}} | {{user.todo_owner}} | {{user.todo_contact}} |

## 编译

```bash
# 内核树内编译
make ARCH={{arm64}} CROSS_COMPILE={{aarch64-linux-gnu-}} menuconfig   # 打开 CONFIG_{{XXX}}=m
make ARCH={{arm64}} CROSS_COMPILE={{aarch64-linux-gnu-}} {{drivers/iio/humidity/xxx.ko}}

# 外部模块编译
make -C {{KDIR}} M=$PWD ARCH={{arm64}} CROSS_COMPILE={{aarch64-linux-gnu-}} modules
```

## 设备树校验

```bash
make dt_binding_check DT_SCHEMA_FILES={{path/to/binding.yaml}}
make dtbs_check DT_SCHEMA_FILES={{path/to/binding.yaml}}
```

## 测试方法

| # | 测试项 | 命令 | 预期 |
|---|---|---|---|
| 1 | 加载 | `insmod xxx.ko && dmesg | tail` | probe 成功，无告警 |
| 2 | 功能 | {{`cat /sys/bus/iio/devices/iio:device0/in_temp_input`}} | {{合理数值}} |
| 3 | 卸载 | `rmmod xxx` | 无泄漏、无告警 |
| 4 | 压力 | `for i in $(seq 500); do insmod xxx.ko; rmmod xxx; done` | 无异常 |
| 5 | 异常路径 | {{拔掉设备 / 错误地址 / 关掉电源}} | probe 正确失败，资源回滚 |
| 6 | 调试开关 | 开启 KASAN、lockdep、DEBUG_ATOMIC_SLEEP 后重复 1~5 | 无告警 |

## 自检结果

> 以下勾选只能依据**本轮真实执行**的输出；未执行的项保持 `[ ]` 并写"未验证"，不得勾选。checkpatch/编译/静态检查的计数来自 `check_driver.sh` 生成的 check-result（见下节），不是模型自报。

- [ ] checkpatch.pl --strict 新增 error/warning = 0（预期告警已由 filter_expected 扣除；见下节 check-result）
- [ ] 按 elinux-code-review checklist 自检完成（逐维度给出结论，而不是一句"通过"）
- [ ] 所有错误路径资源释放完整
- [ ] 电源/复位/使能控制自查通过（外设驱动）
- [ ] 质量门禁 CLI 已用 `--check-report <check-result.json>` 得到判定（证据完整、红线状态与得分见下节；无证据时本项为未通过）

## 质量门禁自检（证据驱动；无证据不结论）

- 验证证据：`{{check_report_path}}`（check-result.json；sha256 `{{...}}`；generated_at `{{...}}`；complete={{true/false}}；coverage.compile={{true/false}}；coverage.static={{true/false}}）
- 门禁命令：`python $KIT_ROOT/shared/scripts/quality_gate.py --check-report {{check_report_path}} --critical {{n}} --major {{n}} --minor {{n}} --suggestion {{n}} --stage w3_self_check ...` → 退出码 {{0/1/2}}
- 红线门禁：{{未命中 / 命中（原因：...） / 证据不足（缺口：...）→ 强制阻断，严禁入库}}
- 遗留问题：Critical {{n}} · Major {{n}} · Minor {{n}} · Suggestion {{n}}（自动门禁不支持 Major 豁免；Major 永远红线）
- check-result 的 `new`：编译 Error {{n}} / 新增编译 Warning {{n}} · 静态 Error {{n}} / 新增静态 Warning {{n}}；`existing` 存量 {{n}} 条（不计入红线/扣分，需注明 baseline）
- 扣分算式（来自 quality_gate 回执）：`max(0, 100 − 40×{{n}} − 15×{{n}} − 3×{{n}} − 1×{{n}} − 2×{{编译新增 Warning}} − 2×{{静态新增 Warning}}) = {{n}}/100`
- 最终判定（以 quality_gate 回执为准）：{{绿色通道（可合入仓库，≥85）/ 带病提醒（建议清理后再合入，70–84）/ 强制阻断（严禁入库，<70 或命中红线或证据不足）}}
- 评分记录：`{{record_path}}`（{{stage}} 第 {{round}} 轮，独立文件，不覆盖旧记录）
- 本轮修改点与原因：{{逐项列出：修改点 ← 修改原因（涉及文件）；无修改写"无"}}（完整内容见该轮记录 `modifications` / `changed_files`）

> 没有 check-result、必需检查未运行或工具退出码非 0 时，本节只能写"未验证（强制阻断）"并列出待执行命令；**不得写绿色通道、不得写 100/100**。静态告警若已定级为问题，就只在缺陷级别计一次，不得再算进新增静态 Warning。

## 团队约定检查

- GPIO 属性：{{列出，如 oem,rst-gpio、oem,en-gpio；主线交付写标准命名并注明豁免}}
- con_id 对应：{{"oem,rst" ↔ oem,rst-gpio}}
- AI 标识：新增文件 {{N}} 个已标注，修改函数 {{M}} 处已标注
- 作者信息：{{MODULE_AUTHOR / 文件头 / binding maintainers 署名一致；使用真实、可验证、能签署 DCO 的姓名与邮箱（个人或企业均可）。团队邮箱域偏好仅在项目配置显式启用时适用，不得普遍强制；占位 TODO(AUTHOR) 不算合格交付}}
- 预期告警：{{如 -gpio 后缀 deprecated、oem 前缀未注册；标注"团队约定导致，可忽略"；无则写"无"}}
- 擅自重命名已有属性：{{无 / 说明}}

## 已知限制

- {{}}

## 风险与假设

- {{例如：寄存器时序参考 datasheet v1.2，未在实板验证}}
