# 审查主清单（七维度）

> 用法：第 3 步逐维度过；W3 自检与 driver-delivery 模板的"checklist 自检"也用本文件。
> 每项给出"怎么查"。深入模式库见各节末尾的交叉引用。严重级别定义见 `shared/report-templates/review-report.md`。
> 定级完成后按 `shared/quality-gate.md` 判定，**前提是先有本轮 check-result.json**：用 `check_driver.sh`（W=1 编译 + 静态检查）或 `run_static_checks.sh`（静态检查）生成真实证据，再用 `quality_gate.py --check-report <check-result.json>` 出结论；没有证据/未运行/证据不完整一律强制阻断（未验证），不得给出绿色或 100 分。红线 = 证据完整、`W=1` 编译 Error=0 且**新增 Warning=0**、经 `filter_expected.py` 过滤团队预期告警并相对 baseline 排除存量后新增非预期静态 Error/Warning=0、`Critical=0` 且 `Major=0`（**自动门禁不支持 Major 豁免**）；100 分起按 Critical −40 / Major −15 / Minor −3 / Suggestion −1 / 新增编译 Warning −2 / 新增静态 Warning −2 扣分；≥85 绿色通道，70–84 带病提醒，<70、命中红线或证据不足强制阻断。
> 每轮评分都必须重跑检查、用 `quality_gate.py --check-report` 取回执，并保留自动生成的独立记录（默认 `<项目根>/eldk-output/score-records/<stage 目录>/round-NNNN_*.json`，每轮新建、不覆盖；stage 目录名含原文哈希，不同 stage 不冲突）；修改代码的轮次逐项用 `--change` / `--reason` 记录修改点与原因，并用 `--files` 列出修改文件。`--static-warnings` / `--compile-errors` / `--waived-major` / `--waiver-by` 已禁用，传入即参数错误。
> **静态告警二选一**：checkpatch/sparse/... 的告警若确认为代码缺陷，就定级进问题清单，只在缺陷级别计一次；未定级的才计入静态检查桶（check-result 的 `new.static.warnings`）。同一告警不得既进 Minor/Major 清单又算静态 Warning 扣分。

## 1. 正确性

| 检查项 | 怎么查 | 常见问题级别 |
|---|---|---|
| API 语义匹配 | 返回值类型：ERR_PTR 用 `IS_ERR`/`PTR_ERR`，NULL 用 NULL 判断，负错误码直接比较；三者混用即错 | Major |
| 错误码传播 | 调用方拿到的是原始错误码；`-EPROBE_DEFER` 未被改写成 `-ENODEV`/`-EINVAL` | Major |
| 版本匹配 | 接口签名与目标内核一致（probe/remove、devm 便捷接口）；对照 elinux-driver-dev `kernel-api-compat.md` | Major |
| 寄存器/位操作 | 位域用 GENMASK/FIELD_GET/FIELD_PREP；读改写是否误清其他位；`__iomem` 只用 readl/writel 族 | Critical（误写硬件）/ Major |
| 边界与 off-by-one | 循环上界、数组下标、`<=` vs `<`；长度计算含不含结尾符 | Major |
| 初始化顺序 | 中断/子系统/用户态接口注册时，其回调依赖的数据是否全部就绪 | Critical |
| 多实例 | 有无全局变量保存设备状态；static 局部变量是否隐含单例假设 | Major |
| 数学与单位 | 单位换算（Hz/kHz、us/ms）、有符号/无符号混算、除法截断方向 | Major |
| 条件逻辑 | 分支覆盖所有取值；`if (ret)` 与 `if (ret < 0)` 的语义差异（正返回值接口） | Major |

## 2. 并发与锁

| 检查项 | 怎么查 | 常见问题级别 |
|---|---|---|
| 原子上下文睡眠 | 硬中断/软中断/spinlock 临界区内有无 mutex、GFP_KERNEL、msleep、I2C/SPI/regmap（慢总线）、copy_*_user | Critical |
| 锁类型与上下文匹配 | 与中断共享的数据：进程侧 `spin_lock_irqsave`；线程化中断与进程共享可用 mutex；对照 lockdep.md 3.3 | Critical/Major |
| 锁序 | 多锁嵌套顺序全局一致；画出本补丁涉及的锁获取图查 ABBA | Critical（死锁） |
| 检查-then-使用竞态 | 判断标志/指针后未持锁就使用；解绑、热插拔路径尤其注意 | Critical（UAF） |
| 无锁共享 | 跨上下文读写的标志用 READ_ONCE/WRITE_ONCE；发布指针需屏障或 rcu_assign_pointer | Major |
| 注销与在途回调 | free_irq/cancel_work_sync/timer_delete_sync 是否在资源释放前；cdev/sysfs 注销后回调是否仍可能跑 | Critical |
| 锁声明注释 | 每个锁注释保护哪些成员（coding-style 第 4 节）；实际访问是否都在保护范围内 | Minor/Major |

深入：`concurrency-pitfalls.md`。

## 3. 资源与错误路径

| 检查项 | 怎么查 | 常见问题级别 |
|---|---|---|
| 失败路径逐条走 | 从每个 return 错误点倒推：已成功获取的资源是否全部释放、未获取的是否被误释放 | Major（泄漏）/ Critical（double free） |
| devm/手动混用 | 手动释放的资源不晚于依赖它的 devm 资源；remove 中手动断电时 devm 中断/子系统是否仍活着 | Critical |
| 获取顺序 | 对照"先就绪后可见"与 LIFO 释放；被依赖者先获取 | Major |
| goto 标签 | 标签按释放内容命名；回滚顺序与获取逆序一致；有无跳过多步释放 | Major |
| 异步执行体停止 | timer/work/kthread/DMA 在释放其访问的内存前同步停止；shutdown 中停 DMA | Critical |
| 引用计数 | fops/mmap 引用的对象非 devm，release 释放；get/put 配对 | Critical（UAF） |
| 成功路径泄漏 | 临时分配（of_node、firmware、page）在成功分支是否释放 | Major |

深入：`error-path-patterns.md`。

## 4. 安全

| 检查项 | 怎么查 | 常见问题级别 |
|---|---|---|
| 用户态拷贝 | copy_*_user 返回值检查；`__user` 指针不直接解引用；sparse 注解未被强转消除 | Critical |
| 长度/索引校验 | 来自用户态和硬件的长度先校验后使用；整数溢出用 check_add_overflow/array_size | Critical |
| ioctl | 命令号校验、定宽结构、compat_ioctl、reserved 字段检查 | Major/Critical |
| 信息泄漏 | 拷向用户态的结构体 padding 清零；不打印/导出内核指针（%p 已哈希，仍注意 %px 滥用） | Major |
| mmap | pgoff/长度范围校验；vm_flags 设置；映射生命周期引用 | Critical |
| 权限 | 危险操作 capable() 检查；sysfs 可写属性权限最小化 | Major |
| 双重_fetch | 同一用户态值拷贝两次分别校验和使用（TOCTOU）→ 只拷贝一次 | Critical |

深入：`security-checks.md`。

## 5. 性能

| 检查项 | 怎么查 | 常见问题级别 |
|---|---|---|
| 热路径打印 | 中断/数据路径中的非 dbg 打印；高频 dev_err 未 ratelimited | Major（可致延迟/日志风暴） |
| 锁粒度 | 大临界区包住了 I2C 传输/延时/拷贝；可缩小或换 per-instance 锁 | Suggestion/Major |
| 不必要的忙等 | msleep/mdelay 轮询硬件 → 中断或 readl_poll_timeout；原子上下文长 udelay | Major |
| 拷贝与分配 | 数据路径上的 kmalloc/memcpy 可预分配/零拷贝；GFP_ATOMIC 滥用 | Suggestion |
| 中断处理时长 | 硬中断里做重活 → 线程化中断/workqueue | Major（延迟类诉求时升级） |
| 缓存与对齐 | 高频共享数据 cacheline 伪共享；DMA 缓冲对齐 | Suggestion |

性能问题是否阻塞合入取决于诉求：W2 优化审查中"优化反而劣化"为 Major。

## 6. 可维护性

| 检查项 | 怎么查 | 常见问题级别 |
|---|---|---|
| coding-style 符合性 | 对照 `shared/coding-style.md`；checkpatch --strict 输出逐条确认 | Minor |
| 命名与前缀 | 非 static 符号统一前缀；寄存器宏命名；无魔法数字 | Minor |
| 函数长度与复杂度 | 单函数 > 100 行或嵌套 > 4 层建议拆分 | Suggestion |
| 重复代码 | 与既有 helper/子系统重复造轮子（链表、kfifo、bitmap） | Suggestion |
| 注释质量 | 解释"为什么"而非复述代码；锁/屏障/顺序约束必须有注释 | Minor |
| 日志质量 | dev_* 带设备与错误码；probe 成功不打印（团队约定） | Minor |
| 死代码 | #if 0、注释掉的代码、未使用的变量/函数 | Minor |

## 6a. 团队约定（vendor 标准必查；upstream 标准跳过 GPIO 命名项）

| 检查项 | 怎么查 | 常见问题级别 |
|---|---|---|
| GPIO 属性命名 | vendor/内部交付：dts/binding 中 GPIO 属性为 `oem,<名称>-gpio`；主线交付用标准命名（豁免） | Minor（vendor 不符）|
| con_id 对应 | `devm_gpiod_get*` 的 con_id 与 DT 属性一一对应（`"oem,rst"` ↔ `oem,rst-gpio`） | Major（取不到 GPIO） |
| 不擅自重命名 | 修改已有驱动时未重命名其既有 GPIO 属性（除非用户同意兼容方案） | Major（dts 失效） |
| AI-GENERATED 标识 | 新增 .c/.h 带 AI-GENERATED 文件头（SPDX 第一行）；修改函数带单行标记；原作者信息未改 | Minor |
| 作者信息 | MODULE_AUTHOR/文件头/binding maintainers 一致，使用真实、可验证、能签署 DCO 的姓名与邮箱（个人/企业均可，不得强制只接受某一邮箱域；团队邮箱域偏好仅在项目显式配置时适用）；TODO(AUTHOR) 占位不算合格交付 | Minor |
| 预期告警处理 | oem 前缀/-gpio 单数告警标注"团队约定导致，可忽略"，**未被当作问题"修复"** | —（自检纪律） |

深入：elinux-driver-dev SKILL.md"团队约定"节、`shared/coding-style.md` 第 7/10 节。

## 7. 上游可接受性（upstream 标准）

| 检查项 | 怎么查 | 常见问题级别 |
|---|---|---|
| 提交信息 | 祈使句标题 ≤75 字符、subsystem 前缀、为什么/怎么改/测试；修复带 Fixes 标签 | Major |
| 补丁拆分 | 一个提交一件事；格式与功能分离；series 逻辑顺序 | Major |
| binding | 新 compatible 有 YAML binding 且过 dt_binding_check | Major |
| checkpatch | --strict 无 ERROR；WARNING 逐条有理由 | Minor/Major |
| 模块元数据 | MODULE_LICENSE/DESCRIPTION/DEVICE_TABLE 齐全 | Minor |
| 维护者 | get_maintainer.pl 覆盖；抄送列表合理 | Suggestion |

深入：`upstream-submission.md`。vendor 标准时本节只保留提交信息质量与 binding 两项。

## 快速判定表（diff 审查时先扫这些）

| 看到 | 立即怀疑 |
|---|---|
| `request_irq` 出现在 probe 中部 | 初始化顺序（C） |
| `spin_lock` 后跟 `mutex_lock`/`kmalloc(GFP_KERNEL)`/`msleep` | 原子睡眠（C） |
| `kfree` 后还有路径访问该指针 | UAF（C） |
| `copy_from_user` 未检查返回值 | 安全（C） |
| `if (!ptr) return IRQ_HANDLED` 在中断里 | 掩盖初始化顺序的错误修复（M） |
| `msleep` 在"等硬件就绪" | 竞态掩盖/忙等（M） |
| probe 失败路径直接 `return ret` 且前面有非 devm 获取 | 泄漏（M） |
| `vma->vm_flags =` 直接赋值（6.3+） | 版本 API（M） |
| 全局 `static struct xxx *g_dev` | 多实例（M） |
| commit 标题 "fix bug" / 无 Fixes | 提交信息（M，upstream） |
