# 驱动模型、probe/remove 与 devm

## 1. 驱动模型速览

| 对象 | 作用 | 驱动中的体现 |
|---|---|---|
| bus | 负责匹配 device 与 driver，并调用 probe/remove | platform、i2c、spi、usb、pci、auxiliary |
| device | 硬件实例，来自 DT、ACPI、总线枚举或代码创建 | `struct platform_device`、`struct i2c_client` |
| driver | 一类硬件的处理逻辑 | `struct platform_driver`、`struct i2c_driver` |
| class | 按功能对设备分组，提供统一的用户态接口 | `/sys/class/<name>/`，子系统通常已替你创建 |

### 1.1 匹配顺序（platform 总线）

1. `driver_override`（sysfs 写入，调试用）
2. `of_match_table`（DT 的 `compatible`）
3. ACPI 匹配表
4. `id_table`
5. 驱动名与设备名完全相同

I2C/SPI 走 DT 时同样优先使用 `of_match_table`；但 **`MODULE_DEVICE_TABLE(i2c/spi, ...)` 仍然建议保留**，用于非 DT 实例化和模块自动加载别名。SPI 设备在 DT 匹配时，若缺少 `spi_device_id` 表，内核会打印 `SPI driver xxx has no spi_device_id for ...` 警告。

### 1.2 模块自动加载

- `MODULE_DEVICE_TABLE(of, ...)` 生成 `of:N*T*Cvendor,foo` 别名，udev/mdev 根据设备的 `modalias` 加载模块
- 驱动编译成模块却不自动加载时：检查 `cat /sys/bus/platform/devices/<dev>/modalias` 与 `modinfo foo.ko | grep alias` 是否匹配，以及 `modules.alias` 是否通过 `depmod` 更新

## 2. probe 的运行环境

| 事实 | 影响 |
|---|---|
| probe 运行在进程上下文，可以睡眠 | 可以使用 `GFP_KERNEL`、mutex、`msleep`、I2C/SPI |
| 调用 probe 时已持有 `device_lock(dev)` | probe 中不要同步等待"其他设备的 probe 完成"，也不要对自己触发解绑 |
| probe 可能在 initcall 中同步执行，也可能异步执行（`PROBE_PREFER_ASYNCHRONOUS`、模块加载） | 不要假设 probe 的先后顺序；依赖关系通过资源获取和 `-EPROBE_DEFER` 表达 |
| probe 返回错误后，**devm 资源会被立即释放** | 失败路径只需处理非 devm 资源 |
| 同一个驱动可能有多个实例 | 所有状态放进 priv，**禁止使用全局变量保存设备状态** |
| probe 期间资源对外可见的那一刻起，别人就可能调用你 | 中断、子系统注册、用户态接口放在最后 |

### 2.1 probe 返回值

| 返回值 | 含义 | 处理 |
|---|---|---|
| 0 | 成功 | — |
| `-EPROBE_DEFER` | 依赖的资源暂时不可用 | 驱动核心会在其他驱动 probe 成功后重试；**不要打印错误日志**，使用 `dev_err_probe()` |
| `-ENODEV` / `-ENXIO` | 设备不存在或不是本驱动支持的型号 | 驱动核心不会打印错误 |
| 其他负值 | 失败 | 驱动核心打印 `probe of xxx failed with error N` |

### 2.2 dev_err_probe()

```c
return dev_err_probe(dev, PTR_ERR(priv->clk), "failed to get clock\n");
```

- 返回传入的错误码，可以直接 `return`
- 错误码为 `-EPROBE_DEFER` 时不打印错误，而是把原因记录到 `/sys/kernel/debug/devices_deferred`，便于排查"设备为什么一直不出来"
- 只在 probe 路径（以及 probe 调用的函数）中使用

## 3. deferred probe 与依赖

### 3.1 产生 -EPROBE_DEFER 的常见接口

`devm_clk_get`、`devm_regulator_get`（供应者节点存在但驱动未就绪时）、`devm_gpiod_get`、`devm_reset_control_get*`、`devm_phy_get`、`devm_pinctrl_get`、`of_irq_get`/`platform_get_irq`（中断控制器未就绪）、`devm_nvmem_cell_get`、`devm_iio_channel_get` 等。

**原则：把这些接口的错误码原样返回**。把 `-EPROBE_DEFER` 改成 `-ENODEV` 会让设备永远不再重试。

### 3.2 fw_devlink

5.13 起默认 `fw_devlink=on`：内核根据 DT 中的 phandle 引用（`clocks`、`*-supply`、`*-gpios`、`interrupts`、`power-domains` 等）自动建立供应者 → 消费者的 device link，供应者 probe 成功前不会调用消费者的 probe。

| 现象 | 原因 | 处理 |
|---|---|---|
| 设备一直不 probe，也没有 defer 日志 | 被 fw_devlink 挡住，供应者节点没有驱动（或 `status = "disabled"`） | 查看 `/sys/kernel/debug/devices_deferred` 和 `dmesg | grep -i "devlink\|supplier"`；修正 DT 或使能供应者驱动 |
| 循环依赖 | 两个节点互相引用 | 内核会尝试打破；仍有问题时修正 DT 结构 |
| 调试 | `fw_devlink=permissive` 只用于确认问题，不能作为最终方案 | — |

### 3.3 手动 device link

DT 无法表达、但存在运行时依赖（例如供应者必须在消费者之后挂起）时：

```c
link = device_link_add(dev, supplier_dev,
		       DL_FLAG_AUTOREMOVE_CONSUMER | DL_FLAG_PM_RUNTIME);
if (!link)
	return dev_err_probe(dev, -EINVAL, "failed to link supplier\n");
```

| 标志 | 作用 |
|---|---|
| `DL_FLAG_AUTOREMOVE_CONSUMER` | 消费者解绑时自动删除 link |
| `DL_FLAG_PM_RUNTIME` | 消费者 runtime resume 时先 resume 供应者 |
| `DL_FLAG_RPM_ACTIVE` | 创建时让供应者保持 active（与 `PM_RUNTIME` 同用） |
| `DL_FLAG_STATELESS` | 只用于 PM 顺序，不影响 probe 顺序；需要自己 `device_link_del` |

系统休眠的顺序也遵循 device link：消费者先挂起、后恢复。

## 4. devm（设备资源管理）

### 4.1 释放时机与顺序

- devm 资源在以下时刻释放：**probe 失败返回后**；**`remove()` 返回之后**（解绑、rmmod、设备删除）
- 释放顺序为**获取顺序的逆序**（LIFO）
- 因此：**probe 中的获取顺序 = 释放顺序的倒序**。先获取的资源后释放，被依赖的资源应先获取

```
probe 获取顺序:  priv → regmap → regulator(+下电动作) → irq → 子系统注册
释放顺序:        子系统注销 → free_irq → 下电 → regmap → priv
```

### 4.2 devm 与手动资源混用的规则

`remove()` 在所有 devm 资源释放**之前**运行。所以：

| 场景 | 是否安全 | 说明 |
|---|---|---|
| 全部 devm，获取顺序正确 | ✅ | 推荐 |
| devm 中断 + remove 中手动释放中断要用的资源 | ❌ | remove 返回到 devm 释放中断之间，中断仍可触发 |
| devm 子系统注册 + remove 中手动断电 | ❌ | remove 时子系统仍注册着，用户态可以继续访问已断电的硬件 |
| 手动注册 + remove 中手动注销，其余 devm | ✅（如果手动注册放在 probe 最后，注销放在 remove 最前） | 手动部分整体位于"最外层" |
| 需要在两个 devm 资源之间插入清理 | 用 `devm_add_action_or_reset()` | 见 4.3 |

**判断规则**：一个资源被释放时，所有可能使用它的执行体（中断、work、timer、用户态接口、子系统回调）必须已经停止。

### 4.3 devm_add_action_or_reset()

把任意清理函数登记为 devm 资源：

```c
static void foo_cancel_work(void *data)
{
	cancel_work_sync(data);
}

INIT_WORK(&priv->work, foo_work_fn);
ret = devm_add_action_or_reset(dev, foo_cancel_work, &priv->work);
if (ret)
	return ret;		/* 失败时已立即调用 foo_cancel_work，不需要再处理 */

ret = devm_request_irq(dev, irq, foo_irq, 0, dev_name(dev), priv);
/* 释放: free_irq → cancel_work_sync，中断不会在 cancel 之后重新排队 */
```

- 应该使用 `_or_reset` 版本；`devm_add_action()` 失败时不会执行清理，容易泄漏
- 清理函数的参数是 `void *`，可以传 priv 或成员指针

### 4.4 常用 devm 接口

| 资源 | devm 接口 | 引入版本（约） |
|---|---|---|
| 内存 | `devm_kzalloc`、`devm_kcalloc`、`devm_kmemdup`、`devm_kasprintf`、`devm_kstrdup` | 早期 |
| MMIO | `devm_platform_ioremap_resource`（5.1）、`devm_platform_get_and_ioremap_resource`（5.7）、`devm_ioremap_resource` | 见左 |
| 时钟 | `devm_clk_get`、`devm_clk_get_optional`、`devm_clk_bulk_get`；**获取并使能** `devm_clk_get_enabled`/`devm_clk_get_optional_enabled` | 6.3 |
| 复位 | `devm_reset_control_get_exclusive`/`_shared`/`_optional_*`；`devm_reset_control_get_*_deasserted` | 6.12 |
| 电源 | `devm_regulator_get`/`_optional`/`devm_regulator_bulk_get`；**获取并使能** `devm_regulator_get_enable`（6.1）、`devm_regulator_bulk_get_enable`（6.1） | 见左 |
| GPIO | `devm_gpiod_get`、`devm_gpiod_get_optional`、`devm_gpiod_get_array` | 早期 |
| 中断 | `devm_request_irq`、`devm_request_threaded_irq`、`devm_request_any_context_irq` | 早期 |
| regmap | `devm_regmap_init_i2c`/`_spi`/`_mmio`、`devm_regmap_field_alloc` | 早期 |
| runtime PM | `devm_pm_runtime_enable` | 5.15 |
| 锁 | `devm_mutex_init` | 6.10 |
| work | `devm_work_autocancel`、`devm_delayed_work_autocancel` | 5.15 / 5.13 |
| 子设备 | `devm_of_platform_populate`、`devm_mfd_add_devices` | 早期 |
| 各子系统 | `devm_iio_device_register`、`devm_hwmon_device_register_with_info`、`devm_input_allocate_device`、`devm_gpiochip_add_data`、`devm_regulator_register`、`devm_watchdog_register_device`、`devm_rtc_register_device` 等 | — |

版本不满足时的替代写法见 `kernel-api-compat.md`。

### 4.5 devm 的禁区

| 错误用法 | 后果 | 正确做法 |
|---|---|---|
| 在 `open()`/`ioctl()` 中 devm 分配 | 每次调用都分配，直到设备解绑才释放（泄漏） | 普通 `kzalloc`，在 `release()` 中释放 |
| fops 访问的对象用 devm 分配 | 用户态持有 fd 时解绑 → UAF | device 引用计数（release 释放），见 `userspace-interfaces.md` |
| 在 A 设备上 devm 管理 B 设备的资源 | 生命周期错位 | 资源挂在真正使用它的 device 上 |
| `kfree()` devm 内存 | double free | `devm_kfree()`，或不释放 |
| 运行时反复 `devm_request_irq`/`devm_free_irq` | 能用但容易出错 | 运行时动态申请的资源用非 devm 接口 |
| 在 probe 之外（例如 work 中）调用 devm 接口 | 若设备已在解绑过程中，资源可能永远不释放或释放顺序混乱 | devm 只在 probe 中使用 |

## 5. remove / unbind

### 5.1 解绑的触发方式

- `rmmod`/`modprobe -r`
- `echo <dev> > /sys/bus/platform/drivers/foo/unbind`
- 父设备或总线被删除（USB 拔出、MFD 父设备解绑、DT overlay 移除）
- probe 失败

**任何驱动都必须能安全解绑**。确实无法支持解绑的驱动（例如核心时钟控制器）设置 `.suppress_bind_attrs = true` 禁止 sysfs 解绑，并且不要编译成可卸载的模块。

### 5.2 remove 回调的签名

| 内核版本 | platform 驱动 |
|---|---|
| ≤ 6.10 | `int (*remove)(struct platform_device *)`，返回值被忽略 |
| 6.3 ~ 6.12 | 过渡接口 `void (*remove_new)(struct platform_device *)` |
| ≥ 6.11 | `void (*remove)(struct platform_device *)` |

I2C 从 6.1 起 `remove` 返回 `void`；SPI 从 6.0 起返回 `void`。全部用 devm 时不需要 remove。

### 5.3 手动 remove 的标准顺序

```
1. 注销子系统 / 删除用户态接口      —— 停止新的外部请求
2. 在硬件上屏蔽中断
3. free_irq / disable_irq           —— 等待正在执行的处理函数结束
4. 同步停止 timer / work / kthread / DMA
5. 硬件断电：复位 → 关时钟 → 关电源
6. 释放内存
```

### 5.4 shutdown

`.shutdown` 在重启、关机、kexec 时调用，此时**不会调用 remove**。需要在 shutdown 中停止 DMA 并屏蔽中断，否则 kexec 进入新内核后旧设备可能继续写内存。shutdown 中不要释放资源，也不要等待可能不会完成的操作。

## 6. 子设备与多功能设备

| 需求 | 方案 |
|---|---|
| DT 子节点需要成为 platform 设备 | `devm_of_platform_populate(dev)`（父节点 compatible 为 `simple-bus` 时内核会自动创建） |
| 一颗芯片包含多个功能（PMIC：regulator + rtc + gpio） | MFD：父驱动建立 regmap，用 `devm_mfd_add_devices()` 创建子设备；子驱动通过 `dev_get_regmap(dev->parent, NULL)` 获取 regmap |
| 驱动内部拆分功能模块，但不需要 DT 节点 | auxiliary bus（5.11+）：`auxiliary_device_init/add` + `auxiliary_driver` |
| 动态创建 I2C 设备（无 DT） | `i2c_new_client_device()` / `devm_i2c_new_dummy_device()`（同一芯片的第二个 I2C 地址） |

子驱动依赖父设备的资源（regmap、中断域）时，父设备解绑会先解绑所有子设备。

## 7. sysfs 属性的创建时机

| 方式 | 时机 | 推荐度 |
|---|---|---|
| `driver.dev_groups` | probe 成功后由驱动核心创建，解绑前删除 | ✅ 推荐（5.4+） |
| 子系统提供的 groups（如 `hwmon` 的 `extra_groups`、IIO 属性） | 随子系统注册 | ✅ |
| 在 probe 中 `sysfs_create_group()` / `device_add_groups()` | uevent 发出之后才创建，用户态可能看不到 | ⚠️ 需要手动删除，且有竞态 |
| `device_create_file()` 散建 | 同上 | ❌ |

## 8. 检查清单

- [ ] 依赖资源的错误码原样返回，`-EPROBE_DEFER` 不被改写
- [ ] probe 中获取顺序与释放依赖一致；devm 与手动资源混用时手动部分位于最外层
- [ ] 中断/子系统/用户态接口位于 probe 最后
- [ ] fops 引用的对象不用 devm
- [ ] 解绑/绑定循环 100 次无告警（KASAN、kmemleak、lockdep）
- [ ] 需要时实现 shutdown 停止 DMA
- [ ] 无全局设备状态，多实例可用