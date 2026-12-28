# 团队编码规范（内核 / 驱动）

> 基线：Linux 内核官方规范 `Documentation/process/coding-style.rst`
> 本文件只列出**补充**和**强调**的规则。和官方规范冲突时：**主线交付以官方规范为准（含 GPIO 标准命名）；vendor/内部交付团队约定优先**（见 elinux-driver-dev SKILL.md"团队约定"节）。
> 标有 `[团队]` 的条目请根据团队实际情况修改。

## 1. 基础格式（强调）

- Tab 缩进，宽度 8；行宽建议 ≤ 80，最大 100（checkpatch 默认按 100 检查）
- 函数的左花括号另起一行，其他语句的花括号不换行
- 不使用 `typedef` 包装结构体（opaque 类型除外）
- 所有文件第一行写 SPDX 标识：
  - `.c`：`// SPDX-License-Identifier: GPL-2.0`
  - `.h`：`/* SPDX-License-Identifier: GPL-2.0 */`
  - binding YAML：`# SPDX-License-Identifier: (GPL-2.0-only OR BSD-2-Clause)`

## 2. 命名

- 驱动内全部非 static 符号使用统一前缀，如 `sht3x_`
- 不导出的函数和全局变量一律加 `static`
- 私有数据结构命名为 `struct <prefix>_priv` 或 `struct <prefix>_data`，团队内统一一种 `[团队]`
- 寄存器宏使用 `<PREFIX>_REG_<NAME>`；位域使用 `GENMASK()` / `BIT()`，配合 `FIELD_GET()` / `FIELD_PREP()`

## 3. 资源管理与错误处理

- 优先使用 `devm_*` 托管接口；混用 devm 和非 devm 时，注意释放顺序（devm 资源在 remove 返回后才释放）
- 需要自定义清理时，使用 `devm_add_action_or_reset()`，不要在 remove 中手动处理
- probe 中的错误使用 `dev_err_probe()` 返回，以正确处理 `-EPROBE_DEFER`
- 非 devm 资源使用 goto 回滚，标签按"释放什么"命名：`err_disable_clk:`，不要用 `err1:`
- 不吞掉错误码：调用方得到的应该是原始错误码，不要统一改成 `-EINVAL`
- 驱动中禁止 `BUG()` / `BUG_ON()`，改用 `WARN_ON_ONCE()` 并返回错误

## 4. 并发

- 每个锁的声明处写注释，说明它保护哪些成员
- 中断上下文和 spinlock 临界区内禁止调用可能睡眠的函数（`kmalloc(GFP_KERNEL)`、`mutex_lock`、`msleep`、`copy_*_user`、`i2c_transfer` 等）
- 与中断共享数据时，进程上下文使用 `spin_lock_irqsave()`
- 无锁访问共享变量使用 `READ_ONCE()` / `WRITE_ONCE()`，需要时显式加内存屏障，并注释配对关系
- 先初始化所有资源，最后才注册中断和对用户态可见的接口（chardev、sysfs、子系统 register）

## 5. 日志

- 使用 `dev_err/dev_warn/dev_info/dev_dbg`，不用裸 `printk`
- 高频路径（中断、数据路径）禁止使用非 dbg 级别的打印；确有需要时用 `dev_*_ratelimited`
- 错误日志写明操作和错误码：`dev_err(dev, "failed to enable vdd: %d\n", ret);`
- probe 成功时不打印 info 日志 `[团队：可放宽]`

## 6. 用户态接口

- `copy_from_user` / `copy_to_user` 必须检查返回值，失败时返回 `-EFAULT`
- 从用户态获得的长度和索引先校验边界，再使用；注意整数溢出（`check_add_overflow` / `array_size`）
- sysfs 输出使用 `sysfs_emit()`
- 新增 ioctl 必须定义在 uapi 头文件中，结构体使用固定宽度类型（`__u32` 等），并考虑 32/64 位兼容

## 7. 设备树

- 新 compatible 必须有对应的 YAML binding，并通过 `make dt_binding_check`
- compatible 格式为 `"vendor,device"`，vendor 前缀需已登记在 `vendor-prefixes.yaml` 中
- 驱动读取可选属性时提供默认值，读取必选属性失败时返回错误
- `[团队]` GPIO 属性命名统一 `oem,<名称>-gpio`（rst/en/pwr/pd/wake），驱动 con_id 为去掉 `-gpio` 的部分（如 `"oem,rst"`）；仍用 gpiod 接口，极性由 DT 描述。**主线交付豁免**，用标准 `reset-gpios` 等。修改已有驱动不得擅自重命名其 GPIO 属性。`oem` 前缀未注册 / `-gpio` 单数 deprecated 属**预期告警**，标注"团队约定导致，可忽略"，不得为消除告警而违反约定。详见 elinux-driver-dev SKILL.md 团队约定 1。

## 8. 提交信息

```
<subsystem>: <driver>: <简要描述，祈使句，≤ 75 字符>

<为什么改：问题现象 / 背景>
<怎么改：方案要点>
<测试情况>

Fixes: <12位sha> ("<原提交标题>")     # 修复问题时必填
Signed-off-by: Name <email>
```

- 一个提交只做一件事；纯格式调整与功能修改分开提交
- `[团队]` 内部提交额外附带 `Bug-Id: <缺陷单号>`

## 9. 原厂 BSP 树的补充约定 `[团队]`

- 修改原厂代码时，用 `/* <TEAM>: 原因 */` 注释标注，便于后续 rebase
- 不直接修改原厂公共头文件中的结构体布局（影响二进制模块兼容）
- 私有驱动放在 `drivers/<team>/` 目录下，不混入原厂目录

## 10. AI 生成标识、作者信息与 TODO `[团队]`

- 作者姓名/邮箱优先取个人定制配置 `.embedded-kit.user.yaml` 的 `user.name` / `user.email`（用 `kitctx.py user --json` 读取）；未配置时用 `git config` 探测并请用户确认，**禁止编造姓名/邮箱**；仍无时用 `TODO(AUTHOR)` 占位（不要编造邮箱；占位不算合格交付）
- 作者姓名与邮箱必须**真实、可验证、能签署 DCO**：`Signed-off-by` 使用实际提交人的身份，个人邮箱与企业邮箱均可，**不得强制只接受某一邮箱域**。确有团队邮箱域偏好时，作为默认关闭的项目级配置在 `.embedded-kit.yaml` 中声明（例如 `custom.author_email_domains`）并在交付说明写明，仅对该团队生效，不得作为套件通用硬门槛
- `TODO(AUTHOR)` / `TODO(DEVICE-SPECIFIC)` 等待确认项须有责任人：取个人配置 `user.todo_owner` / `user.todo_contact`（缺省 `user.name` / `user.email`），并在交付报告中逐项列出；未配置时写 `TODO(OWNER)`，不得编造
- 新增 .c/.h 文件头带 `AI-GENERATED` 双语声明（SPDX 在第一行）；修改已有文件不改原文件头，新增/大改函数加单行 `AI-GENERATED` 标记
- binding YAML 的 maintainers 填作者，description 注明 AI 生成；Kconfig/Makefile/dts 不加标识
- 统一检索关键字 `AI-GENERATED`。详见 elinux-driver-dev SKILL.md 团队约定 2

## 11. 禁止清单

| 禁止 | 替代 |
|---|---|
| 驱动中 `BUG_ON()` | `WARN_ON_ONCE()` + 返回错误 |
| 内核中 `filp_open` 读写文件 | `request_firmware()` |
| 原子上下文中 `msleep` / `mdelay` 长延时 | 改到线程化中断 / workqueue；短延时用 `udelay`（< 10us） |
| `volatile` 修饰共享变量 | `READ_ONCE` / `WRITE_ONCE` / 原子操作 |
| 非必要的 `in_interrupt()` 判断分支 | 明确的上下文约定 |
| 魔法数字 | 命名宏 |
| 自行实现链表 / 环形缓冲区 / bitmap | `list_head`、`kfifo`、`bitmap_*` |
