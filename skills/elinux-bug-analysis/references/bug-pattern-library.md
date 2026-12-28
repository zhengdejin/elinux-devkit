# 驱动根因模式库

用于第 6 步"形成假设"。每个模式包含：**特征**（日志与现象）、**根因**、**验证方法**、**正确修复**、**错误修复**。

模式编号：L 生命周期 / C 并发 / M 内存 / H 硬件交互 / X 执行上下文 / B 构建与版本。

## 0. 症状 → 模式索引

| 症状 | 优先考虑 |
|---|---|
| IRQ 处理函数中 NULL+偏移 | L1、L2、L7 |
| rmmod / unbind 后崩溃，或 UAF 释放栈在 `devres_release_all` | L2、L3、L4 |
| 访问栈在 fops（read/ioctl/release），释放栈在 remove | L4 |
| PC 跳到模块区的非法地址 | L3、L8 |
| 偶现、压力测试下出现 | C1~C5 |
| `list_del corruption` / LIST_POISON | C4 |
| 访问 `0xffff...fff4` 之类地址 | M1 |
| KASAN slab-out-of-bounds，栈中有 `copy_from_user` | M2 |
| 数据偶尔错误但不崩溃 | C6、M5 |
| SError、外部中止、无日志卡死 | H1、H5 |
| soft lockup / RCU stall，pc 在驱动循环 | H2 |
| `irq N: nobody cared` | H3、X2 |
| `scheduling while atomic` / `sleeping function called` | X1 |
| 每次崩溃位置都不同 | M5（DMA 写越界）、B1、硬件问题 |
| 只在 suspend/resume 后出问题 | H1、H6 |

---

## L：生命周期与初始化顺序

### L1 中断注册早于资源初始化

- **特征**：probe 期间或刚加载模块时崩溃；IRQ 处理函数中 NULL+偏移；被打断的通常是 probe 本身或 idle
- **根因**：`request_irq` 一返回中断就可能触发（硬件上有 bootloader 遗留的挂起中断，或共享中断线），而处理函数要用的缓冲区、锁、work、drvdata 尚未初始化
- **验证**：在处理函数入口打印关键指针；在 `request_irq` 与后续初始化之间加 `mdelay(100)` 放大窗口
- **正确修复**：

```c
/* 所有中断处理函数会用到的资源先就绪 */
spin_lock_init(&priv->lock);
INIT_WORK(&priv->work, foo_work_fn);
priv->ctx = devm_kzalloc(dev, sizeof(*priv->ctx), GFP_KERNEL);
if (!priv->ctx)
	return -ENOMEM;
platform_set_drvdata(pdev, priv);

foo_hw_mask_and_clear_irq(priv);              /* 先在硬件上屏蔽并清除挂起状态 */

ret = devm_request_irq(dev, irq, foo_irq_handler, 0, dev_name(dev), priv);  /* 最后注册 */
if (ret)
	return dev_err_probe(dev, ret, "request irq failed\n");

foo_hw_unmask_irq(priv);
```

  需要先注册、稍后使能时，使用 `IRQF_NO_AUTOEN`（5.12+），在准备完毕后 `enable_irq()`
- **错误修复**：在处理函数中加 `if (!priv->ctx) return IRQ_HANDLED;`（掩盖时序，且若中断是电平触发且未清除会导致风暴）

### L2 remove / unbind 时释放顺序错误（devm 与手动资源混用）

- **特征**：rmmod、unbind、probe 失败回退时崩溃；UAF 释放栈在 remove 或 `devres_release_all`，访问栈在 IRQ / work
- **根因**：**devm 资源在 `remove()` 返回之后才按注册的逆序释放**。如果中断用 `devm_request_irq` 注册，而 `remove()` 中手动释放了缓冲区或 cancel 了 work，那么在 `remove()` 返回到 devm 释放中断之间，中断仍可能触发并访问已释放资源或重新排队 work
- **验证**：在 remove 中释放资源后加 `mdelay()`，同时持续触发中断
- **正确修复**：
  - 要么全部用 devm，并且**依赖关系与注册顺序一致**（先注册的后释放）
  - 需要在中断释放之后执行的清理，用 `devm_add_action_or_reset()` 在 `devm_request_irq` **之前**注册：

```c
static void foo_cancel_work(void *data)
{
	struct foo_priv *priv = data;

	cancel_work_sync(&priv->work);
}

INIT_WORK(&priv->work, foo_work_fn);
ret = devm_add_action_or_reset(dev, foo_cancel_work, priv);  /* 先注册 → 后执行 */
if (ret)
	return ret;
ret = devm_request_irq(dev, irq, foo_irq_handler, 0, dev_name(dev), priv);
/* 释放顺序：free_irq → cancel_work_sync，work 不会再被中断重新排队 */
```

  - 也可使用 `devm_work_autocancel()`（较新内核）
  - 如果全部手动管理，remove 中顺序为：**屏蔽硬件中断 → free_irq / disable_irq → 停止异步执行体 → 释放内存**
- **错误修复**：在 remove 中先 `cancel_work_sync` 再依赖 devm 释放中断（中断可以在两者之间重新排队）

### L3 异步执行体没有停止

- **特征**：UAF 或 PC 跳到已卸载模块的地址（EC=0x21 / prefetch abort）；访问栈在 `call_timer_fn`、`__hrtimer_run_queues`、`process_one_work`、`tasklet_action`、`kthread`
- **根因**：资源释放前没有停止 timer / work / tasklet / kthread / 通知回调，或者停止方式不是同步的
- **正确修复**：

| 执行体 | 同步停止 | 注意 |
|---|---|---|
| `timer_list` | `timer_shutdown_sync()`（6.2+）/ `del_timer_sync()` | 回调中会重新 `mod_timer` 时，旧接口需要配合"停止"标志；6.2+ 的 shutdown 会阻止重新激活 |
| `hrtimer` | `hrtimer_cancel()` | 回调返回 `HRTIMER_RESTART` 时同样需要标志 |
| `work_struct` | `cancel_work_sync()` | work 会重新排队自己时，先设置停止标志 |
| `delayed_work` | `cancel_delayed_work_sync()` | 同上 |
| tasklet | `tasklet_kill()`（先确保不会再被调度） | 新代码建议改用 threaded IRQ 或 workqueue |
| kthread | `kthread_stop()` | 线程循环中必须检查 `kthread_should_stop()` |
| 自建 workqueue | `destroy_workqueue()` | 会 drain 所有 work |
| notifier / 回调注册 | 对应的 unregister | 必须与注册配对，包括错误路径 |

- **错误修复**：用 `del_timer()`（非同步，回调可能正在另一个 CPU 上运行）；释放后把指针置 NULL

### L4 用户态持有 fd 时设备被解绑

- **特征**：先 unbind/rmmod，再操作仍打开的设备文件（或进程退出 close）时崩溃；UAF 访问栈在 fops，释放栈在 remove
- **根因**：fops 使用的私有数据随设备解绑被释放（尤其是 devm 分配），但 file 的生命周期由用户态决定
- **验证**：打开设备文件 → unbind → 再 read/ioctl/close
- **正确修复**：
  - 被 fops 引用的对象**不要用 devm 分配**，改为 kref 引用计数：open 时 get，release 时 put，remove 时 put 自己那一份
  - remove 中在锁保护下设置 `priv->removed = true` 并唤醒等待者；fops 在锁内检查该标志并返回 `-ENODEV`
  - 使用 `cdev_device_add()`/`cdev_device_del()` 保证 cdev 与 device 生命周期一致
- **错误修复**：在 fops 中检查 `if (!priv)`（指针本身已经悬空）

### L5 devm 内存被手动释放

- **特征**：`double-free`/`invalid-free`，第二次释放在 `devres_release_all`
- **正确修复**：devm 分配的内存不要 `kfree`；确实需要提前释放时用 `devm_kfree()`
- **错误修复**：删除 devm 释放（不可能做到）或忽略告警

### L6 probe 错误路径泄漏或重复释放

- **特征**：probe 失败后（尤其是 `-EPROBE_DEFER` 反复重试）内存、时钟引用、中断、GPIO 泄漏，或者 double free；第二次 probe 报 `-EBUSY`
- **正确修复**：优先使用 devm 系列；手动资源使用"逆序 goto"标签，每个标签只释放已经成功获取的资源；`-EPROBE_DEFER` 用 `dev_err_probe()` 返回
- **错误修复**：在错误路径中把所有资源都释放一遍（释放了未获取的资源）

### L7 drvdata 设置太晚

- **特征**：子设备 probe、中断、sysfs 回调中 `dev_get_drvdata()` 返回 NULL
- **正确修复**：`platform_set_drvdata()`/`i2c_set_clientdata()` 放在注册中断、创建子设备、创建 sysfs、注册到子系统**之前**

### L8 模块卸载后回调仍被调用

- **特征**：PC 在模块区但模块已卸载；`Unable to handle kernel paging request` 且 FAR == pc
- **根因**：向其他子系统注册的回调（notifier、debugfs/procfs 文件、sysfs 属性、`file_operations` 缺少 `.owner = THIS_MODULE`）没有注销
- **正确修复**：exit/remove 中注销所有注册项；`file_operations` 设置 `.owner`；使用 `debugfs_remove_recursive()`

---

## C：并发

### C1 中断与进程上下文共享数据缺少 irqsave

- **特征**：lockdep `inconsistent lock state`（HARDIRQ-ON-W → IN-HARDIRQ-W）；偶现死锁（hard lockup 或无日志卡死）；数据偶尔错乱
- **正确修复**：进程上下文使用 `spin_lock_irqsave()`，硬中断处理函数中使用 `spin_lock()`；与软中断共享用 `spin_lock_bh()`。参考 lockdep.md 第 3.3 节

### C2 检查后再操作（check-then-act）

- **特征**：偶现 NULL 或 UAF；代码形如 `if (priv->buf) use(priv->buf);`，而另一个上下文会把 `priv->buf` 释放并置 NULL
- **正确修复**：检查与使用在同一把锁内；或者用引用计数在锁内 get 之后再在锁外使用；读多写少时用 RCU（`rcu_dereference` + `kfree_rcu`）
- **错误修复**：使用 `READ_ONCE` 读两次、加 `mb()`（屏障不提供互斥）

### C3 completion / 等待条件的复位时机

- **特征**：偶发超时或 hung task；或者等待者立刻返回但数据未就绪
- **根因**：`reinit_completion()` 放在启动硬件之后（中断已经 complete，又被清掉）；或者上一次超时后迟到的中断 complete 了下一次传输
- **正确修复**：先 `reinit_completion()`，再启动硬件；超时后让硬件停止并清除中断，再处理迟到的完成（例如用传输序号）

### C4 链表遍历与删除并发

- **特征**：`list_del corruption`、LIST_POISON 地址、遍历中死循环（soft lockup）
- **正确修复**：所有增删改与遍历在同一把锁下；遍历中删除用 `list_for_each_entry_safe()`；删除后需要再次判断的节点用 `list_del_init()` + `list_empty()`；RCU 链表用 `list_del_rcu()` + 宽限期后释放
- **错误修复**：只在删除处加锁而遍历处不加

### C5 ABBA 锁顺序

- **特征**：lockdep `possible circular locking dependency`；两个任务都卡在 `mutex_lock`
- **正确修复**：参考 lockdep.md 第 7 节

### C6 内存屏障与 DMA 描述符顺序

- **特征**：不崩溃，但偶尔 DMA 处理了旧数据、描述符内容不完整、丢包；只在多核或高负载下出现
- **根因**：CPU 写描述符字段与"把所有权交给硬件"的写入之间缺少顺序保证；或者读硬件状态后读数据缺少屏障；使用 `writel_relaxed()` 敲门铃
- **正确修复**：

```c
desc->addr = cpu_to_le32(dma_addr);
desc->len  = cpu_to_le32(len);
dma_wmb();                                    /* 描述符内容先于 OWN 位可见 */
desc->ctrl = cpu_to_le32(DESC_OWN);
writel(1, priv->base + DOORBELL);             /* writel 保证此前的内存写对设备可见；writel_relaxed 不保证 */
```

  读取方向：先读 OWN/状态位，`dma_rmb()`，再读数据字段
- **错误修复**：在各处随意加 `mb()` 直到"好像不出问题了"

### C7 引用计数 get/put 不对称

- **特征**：`refcount_t: underflow`、`addition on 0`；对象泄漏；UAF
- **常见位置**：`of_node_put`（`of_find_*`、`of_parse_phandle`、`for_each_child_of_node` 中途 break）、`put_device`（`bus_find_device`、`class_find_device`）、`kobject_put`、`i2c_put_adapter`、`fwnode_handle_put`
- **正确修复**：每个返回"已持有引用"的接口都要配对 put；6.4+ 可用 `for_each_child_of_node_scoped()` 等作用域版本自动 put

---

## M：内存

### M1 返回值检查错误（NULL 与 ERR_PTR 混淆）

- **特征**：故障地址为 `0xfffffffffffffffe`、`0xfffffffffffffff4`（加上成员偏移后可能略有不同）；或 NULL+偏移
- **正确修复**：按接口约定检查

| 返回 ERR_PTR | 返回 NULL | 可选接口（不存在时返回 NULL） |
|---|---|---|
| `devm_ioremap_resource`、`devm_platform_ioremap_resource`、`devm_clk_get`、`devm_regulator_get`、`devm_gpiod_get`、`devm_reset_control_get`、`devm_regmap_init_*`、`kthread_run`、`debugfs_create_*`（且无需检查） | `kmalloc` 系列、`devm_ioremap`、`of_*` 查找类接口、`platform_get_resource`、`dev_get_drvdata` | `devm_clk_get_optional`、`devm_gpiod_get_optional`、`devm_reset_control_get_optional_*`（**出错时仍返回 ERR_PTR**） |

  `platform_get_irq()` 返回负的错误码，不是 0；`of_irq_get` 可能返回 `-EPROBE_DEFER`
- **错误修复**：统一用 `IS_ERR_OR_NULL` 而不理解接口语义（会把可选资源"不存在"当作错误）

### M2 用户或硬件提供的长度、索引未校验

- **特征**：KASAN `slab-out-of-bounds` Write，栈中有 `_copy_from_user`；UBSAN `array-index-out-of-bounds`
- **正确修复**：所有来自用户态、硬件寄存器、协议字段的长度和索引，在使用前与缓冲区大小比较；数组索引在边界检查后使用 `array_index_nospec()`（防投机执行）；使用 `memdup_user()`、`copy_from_user` 的长度取 `min()`

### M3 大小计算溢出

- **特征**：分配了比预期小的缓冲区，随后越界
- **正确修复**：`kmalloc_array(n, size, ...)`、`kcalloc`、`struct_size(p, member, n)`、`array_size()`、`check_mul_overflow()`
- **错误修复**：`kmalloc(n * size)`、`sizeof(*p) + n * sizeof(p->member[0])` 手算

### M4 栈溢出

- **特征**：`Insufficient stack space`、`kernel stack overflow`、`stack-protector: Kernel stack is corrupted`；调用栈乱码
- **根因**：栈上大数组或大结构体、递归、ARM32 只有 8KB 栈
- **验证**：编译告警 `-Wframe-larger-than`；`CONFIG_DEBUG_STACK_USAGE`；`scripts/checkstack.pl`
- **正确修复**：大缓冲区改为堆分配或放进 priv；递归改迭代

### M5 DMA 缓冲区误用

- **特征**：数据错乱（尤其是收到的数据是旧数据）、随机内存踩踏、KASAN 检测不到的损坏、`DMA-API: device driver maps memory from stack` 等 DMA-API debug 报告
- **常见错误与修复**：

| 错误 | 修复 |
|---|---|
| 栈上或 vmalloc 内存用于 DMA | 使用 kmalloc 或 `dma_alloc_coherent` |
| 映射后 CPU 继续访问缓冲区，或读数据前没有 sync/unmap | `dma_sync_single_for_cpu()` 后再读；交给设备前 `dma_sync_single_for_device()` |
| 方向写错（`DMA_TO_DEVICE` 用于接收） | 方向必须与数据流向一致 |
| 没有检查 `dma_mapping_error()` | 每次映射后检查 |
| DMA 缓冲区与其他数据共享 cache line | 单独分配，或按 `ARCH_DMA_MINALIGN` 对齐（`____cacheline_aligned` 不一定足够） |
| 设备写入长度超过映射长度 | 在硬件描述符中写入正确的最大长度；接收长度以硬件实际报告为准且需校验 |
| 设备在 unmap/释放后仍在 DMA | 释放前先停止 DMA 引擎并等待其空闲 |

- **验证**：`CONFIG_DMA_API_DEBUG`；有 IOMMU 时开启，越界访问会产生 IOMMU fault

### M6 未初始化的内存

- **特征**：随机行为、读到 `0x6b6b...`（SLUB 下未清零的复用对象）或 `0x5a5a...`；UBSAN `invalid-load`
- **正确修复**：使用 `kzalloc`；结构体用 `= {}` 初始化

### M7 向用户态泄露内核数据

- **特征**：不崩溃；安全审计或 KMSAN 发现
- **根因**：结构体填充字节（padding）未清零就 `copy_to_user`
- **正确修复**：`memset(&s, 0, sizeof(s))` 后再赋值并拷贝

---

## H：硬件交互

### H1 时钟或电源未开时访问寄存器

- **特征**：ARM64 SError / `0x96000210` 类同步外部中止；ARM32 imprecise external abort；无日志卡死；只在 runtime PM 进入 suspend 后、系统 resume 后或卸载过程中出现
- **根因**：probe 中先读写寄存器再开时钟；runtime PM 挂起后仍有路径（中断、sysfs、debugfs、定时器）访问寄存器；中断在设备挂起后到来
- **验证**：在寄存器访问函数中检查 `pm_runtime_suspended(dev)` 并 WARN；临时关闭 runtime PM（`echo on > /sys/devices/.../power/control`）观察是否消失
- **正确修复**：每个访问寄存器的入口都 `pm_runtime_resume_and_get()`，结束后 `pm_runtime_put_autosuspend()`；中断处理函数中若设备可能已挂起，使用 `pm_runtime_get_if_active()` 判断；suspend 前 `disable_irq()` 或在硬件上屏蔽中断
- **错误修复**：让时钟常开（功耗问题，并掩盖设计缺陷）

### H2 轮询硬件没有超时

- **特征**：soft lockup、RCU stall、workqueue lockup，pc 在驱动的 `while` 循环中
- **正确修复**：

```c
u32 val;
int ret;

/* 可睡眠上下文 */
ret = readl_poll_timeout(priv->base + STATUS, val, val & READY, 10, 10000);
/* 原子上下文：readl_poll_timeout_atomic(..., delay_us, timeout_us)，超时尽量短 */
if (ret) {
	dev_err(priv->dev, "wait ready timeout, status=0x%08x\n", val);
	return ret;
}
```

  regmap 对应 `regmap_read_poll_timeout()`
- **错误修复**：只加超时但不处理（超时后继续当作成功）

### H3 中断没有清除，或触发类型配置错误（中断风暴）

- **特征**：

```
irq 45: nobody cared (try booting with the "irqpoll" option)
...
handlers:
[<...>] foo_irq_handler [foo_sensor]
Disabling IRQ #45
```

  或者系统在某个设备开始工作后极度卡顿、RCU stall，`/proc/interrupts` 计数暴涨
- **根因**：电平触发中断在处理函数中没有清除中断源；DTS 中配置为电平但硬件是边沿（或相反）；处理函数返回 `IRQ_NONE` 次数过多
- **正确修复**：处理函数中读状态 → 写清除 → 处理；DTS 中断类型与硬件一致；threaded IRQ 处理电平中断必须加 `IRQF_ONESHOT`（上半部为 NULL 时内核会强制要求）
- **错误修复**：使用 `irqpoll` 启动参数，或在处理函数中直接 `disable_irq_nosync` 而不查原因

### H4 `__iomem` 使用错误

- **特征**：对齐错误（ARM64 `0x96000021`）、外部中止、写入值错误
- **根因**：对 ioremap 内存使用 `memcpy`/`memset`/直接解引用指针或结构体
- **正确修复**：`readl`/`writel`（及 `_relaxed` 变体）、`memcpy_fromio`/`memcpy_toio`/`memset_io`；用 sparse（`make C=1`）检查 `__iomem` 地址空间

### H5 寄存器写顺序与 posted write

- **特征**：写完使能寄存器后立刻关时钟或进入低功耗，偶发异常；设备没有按预期复位
- **根因**：写操作在互连中被缓冲（posted），尚未到达设备时就执行了后续动作
- **正确修复**：关键写操作后回读同一设备的寄存器（`readl`）确保写入完成，再关时钟、断电或延时等待硬件
- **错误修复**：用 `wmb()`/`mb()` 代替回读（屏障只保证顺序，不保证写操作已到达设备）

### H6 suspend/resume 未正确保存与恢复

- **特征**：resume 后设备不工作、中断不来、首次访问时外部中止；系统休眠流程中卡住（hung task 栈中有 `dpm_*`）
- **正确修复**：suspend 中停止 DMA 和中断、保存寄存器；resume 中先恢复时钟、电源、复位，再恢复寄存器，最后使能中断；用 `regcache_cache_only()` + `regcache_sync()`（regmap）；依赖其他设备时使用 device link 或 `suspend_late`/`resume_early` 阶段

---

## X：执行上下文

### X1 原子上下文中睡眠

- **特征**：`sleeping function called from invalid context`、`scheduling while atomic`
- **正确修复**：参考 lockdep.md 第 5.6 节。最常见的是硬中断或自旋锁内访问 I2C/SPI（regmap），改为 threaded IRQ 或把总线访问移到锁外

### X2 中断处理函数返回值与共享中断

- **特征**：`irq N: nobody cared`；共享中断线上其他设备不工作
- **正确修复**：`IRQF_SHARED` 时，处理函数必须先判断中断是否来自本设备，不是则返回 `IRQ_NONE`；是则处理并返回 `IRQ_HANDLED`；需要唤醒线程时返回 `IRQ_WAKE_THREAD`；共享中断的 `dev_id` 必须唯一且非 NULL
- **错误修复**：始终返回 `IRQ_HANDLED`

### X3 中断上半部做得太多

- **特征**：延迟抖动、RCU stall、其他中断响应变慢；处理函数中有 `mdelay`、大量数据拷贝、长循环
- **正确修复**：上半部只读状态、清中断、记录数据；其余工作放到 threaded IRQ 或 workqueue

---

## B：构建与版本

### B1 模块与内核不匹配

- **特征**：`disagrees about version of symbol`、`Unknown symbol`、`Invalid module format`；更隐蔽的是**强制加载或 vermagic 相同但 .config 不同**，结构体布局不一致导致随机崩溃
- **验证**：`modinfo foo.ko` 的 vermagic；对比编译模块用的 `.config` 与 `Module.symvers` 是否来自运行中的内核
- **正确修复**：用与运行内核完全相同的源码、配置和 `Module.symvers` 重新编译模块
- **错误修复**：`insmod -f`、关闭 `CONFIG_MODVERSIONS`

### B2 编译选项与 CPU 不匹配

- **特征**：`undefined instruction`、ESR EC=0x07（内核使用了 FP/SIMD）、用户态 SIGILL
- **根因**：`-march`/`-mcpu` 高于实际 CPU；内核代码中使用浮点而没有 `kernel_neon_begin()/end()`；用户态软/硬浮点 ABI 不匹配
- **正确修复**：编译选项与目标 CPU 一致；内核中避免浮点，确需 NEON 时成对调用 begin/end

---

## W：常见 WARNING 速查

很多 WARNING 本身就是根因的直接线索：

| WARNING 内容 | 含义 | 对应模式 |
|---|---|---|
| `Trying to free already-free IRQ N` | 重复 free_irq | L2、L6 |
| `Unbalanced enable for IRQ N` | `enable_irq` 多于 `disable_irq` | 计数不配对 |
| `unbalanced disables for <supply>` | regulator disable 多于 enable | L6 |
| `clk_core_disable ... already disabled` / `already unprepared` | 时钟 disable 多于 enable | L6 |
| `sysfs: cannot create duplicate filename` | 重复创建（常见于 probe 重试未清理） | L6 |
| `remove_proc_entry: removing non-empty directory` / `name not found` | procfs 清理顺序错误或重复删除 | L6、L8 |
| `kobject: '...' is not initialized, yet kobject_put() is being called` | 错误路径对未初始化的 kobject 调用 put | L6 |
| `Device '...' does not have a release() function` | 自行注册的 device 缺少 release | L4 |
| `WARNING ... dma_free_attrs` / `dma-api: ... freed with wrong size` | DMA 释放参数不一致 | M5 |
| `WARNING ... at kernel/workqueue.c ... __queue_work` | 向已销毁的 workqueue 排队 | L3 |
| `WARNING ... refcount_t` | 引用计数错误 | C7 |
| `do not call blocking ops when !TASK_RUNNING` | 设置 TASK_UNINTERRUPTIBLE 后又调用了可能睡眠的函数 | 等待循环写法错误，应使用 `wait_event*` |

## 反模式：看似修复，实则掩盖

| 掩盖做法 | 为什么错 | 应该怎么做 |
|---|---|---|
| 加 NULL 判断 | 崩溃变成静默错误，悬空指针也不是 NULL | 修复初始化/释放顺序或加锁、引用计数 |
| 释放后置 NULL | 其他 CPU 上的副本仍然悬空 | 让访问者先停止 |
| 加 `msleep`/`mdelay` | 只是改变时序概率 | 正确的同步原语 |
| `GFP_KERNEL` 全改 `GFP_ATOMIC` | 增加失败概率且不处理失败 | 把分配移出原子上下文 |
| `_nested` / `lockdep_off` | 让检测器闭嘴 | 确定并遵守锁顺序 |
| 关闭检测器或调大超时 | 问题仍在 | 找到卡住的根因 |
| 让时钟/电源常开 | 掩盖 PM 设计缺陷 | 正确的 runtime PM |
| 处理函数始终返回 `IRQ_HANDLED` | 掩盖中断来源或风暴 | 判断并清除中断源 |
| `insmod -f` | 结构体布局不一致 | 用匹配的配置重新编译 |
