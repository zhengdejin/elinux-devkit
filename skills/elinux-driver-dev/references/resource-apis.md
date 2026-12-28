# 资源 API：clk / reset / regulator / gpio / pinctrl / 中断 / regmap / DT 属性

每节结构：**接口表 → 是否可睡眠 → 常见错误**。DT 属性名与代码中的名称必须一致。

## 1. 时钟（clk）

### 1.1 接口

| 接口 | 可睡眠 | 说明 |
|---|---|---|
| `devm_clk_get(dev, "name")` | 是 | 对应 DT `clock-names`；不存在返回 `-ENOENT`；供应者未就绪返回 `-EPROBE_DEFER` |
| `devm_clk_get_optional(dev, "name")` | 是 | 不存在时返回 NULL；NULL 时钟传给其他 clk 接口都是空操作 |
| `devm_clk_get_enabled()` / `_optional_enabled()`（6.3+） | 是 | 获取并 prepare+enable，解绑时自动关闭；**与 runtime PM 动态开关时钟冲突，二选一** |
| `devm_clk_bulk_get(dev, n, clks)` / `devm_clk_bulk_get_all()` | 是 | 多个时钟统一处理 |
| `clk_prepare()` / `clk_unprepare()` | **是** | 可能操作 PLL、I2C 时钟芯片 |
| `clk_enable()` / `clk_disable()` | **否** | 可在原子上下文调用，前提是已 prepare |
| `clk_prepare_enable()` / `clk_disable_unprepare()` | 是 | 最常用 |
| `clk_set_rate()` / `clk_round_rate()` / `clk_get_rate()` | 是 | `set_rate` 实际得到的频率以 `get_rate` 为准 |
| `clk_set_parent()` | 是 | 尽量用 DT `assigned-clock-parents` |

### 1.2 DT

```dts
clocks = <&cru ACLK_FOO>, <&cru CLK_FOO>;
clock-names = "aclk", "core";
assigned-clocks = <&cru CLK_FOO>;            /* 由驱动核心在 probe 前设置 */
assigned-clock-rates = <200000000>;
```

### 1.3 常见错误

- enable 与 disable 不配对 → `already disabled` 警告，或时钟永远关不掉（见 elinux-bug-analysis 的 W 表）
- 先访问寄存器再开总线时钟 → SError / 外部中止
- 用 `clk_get_rate()` 结果做除法前没有检查是否为 0
- 驱动依赖 bootloader 打开的时钟而自己不 enable → 启动约 late_initcall 时被 `clk_disable_unused` 关闭

## 2. 复位（reset）

| 接口 | 说明 |
|---|---|
| `devm_reset_control_get_exclusive(dev, "name")` | 独占；可以 assert/deassert/reset |
| `devm_reset_control_get_shared(dev, "name")` | 共享（多个设备共用一个复位）；**deassert 有引用计数**，所有使用者都 assert 后才真正复位；不能使用 `reset_control_reset()`（仅支持一次性的 shared reset，有专门语义） |
| `devm_reset_control_get_optional_exclusive()` / `_optional_shared()` | 不存在返回 NULL |
| `devm_reset_control_array_get_*()` / `devm_reset_control_bulk_get_*()` | 多个复位 |
| `reset_control_assert()` / `deassert()` | 可能睡眠（取决于复位控制器） |
| `reset_control_reset()` | 产生一个复位脉冲（控制器需支持） |
| `reset_control_status()` | 查询状态（控制器需支持） |

- `name` 为 NULL 时取第一个复位（DT 中只有一个 `resets` 时可以不写 `reset-names`）
- 复位脚是 GPIO 而不是复位控制器时，用 gpiod（见第 4 节）；6.x 也可通过 `reset-gpio` 驱动统一为 reset 接口，但不是所有版本都支持
- 复位时序（assert 持续时间、deassert 后等待时间）以芯片手册为准，标注出处

## 3. 电源（regulator）

### 3.1 接口

| 接口 | 说明 |
|---|---|
| `devm_regulator_get(dev, "vdd")` | 对应 DT `vdd-supply`；**DT 中没有该属性时返回 dummy regulator** 并打印 `supply vdd not found, using dummy regulator`，操作 dummy 全部成功 |
| `devm_regulator_get_optional(dev, "vref")` | 不存在时返回 `-ENODEV`，用于"有则使用外部参考、无则使用内部"这类真正可选的电源 |
| `devm_regulator_bulk_get(dev, n, supplies)` | 多路电源，配合 `regulator_bulk_enable()` |
| `devm_regulator_get_enable(dev, "vdd")`（6.1+） | 获取并使能，解绑时关闭；不返回句柄，无法动态开关 |
| `regulator_enable()` / `regulator_disable()` | 有引用计数，必须配对；可能睡眠 |
| `regulator_set_voltage(reg, min_uV, max_uV)` | 设置范围而不是精确值 |
| `regulator_get_voltage()` | 用于参考电压类计算；dummy 或固定电源可能返回错误 |
| `regulator_is_enabled()` | 硬件状态，不代表本驱动持有引用 |

### 3.2 选择 `_get` 还是 `_get_optional`

| 情况 | 使用 |
|---|---|
| 芯片必须有这路电源（只是板上可能常开、DT 没写） | `devm_regulator_get` |
| 电源可以不存在，驱动行为会因此改变 | `devm_regulator_get_optional`，并单独处理 `-ENODEV` |

### 3.3 多路电源上电顺序

`regulator_bulk_enable()` 并行使能，**不保证顺序**。手册要求顺序与间隔时（例如 AVDD → DVDD → IOVDD，间隔 ≥1ms），逐个 enable 并延时，失败时逆序 disable。

### 3.4 常见错误

- 只 enable 不 disable：解绑后电源无法关闭；或在 suspend 中关闭、resume 中没有重新开启
- 电源由多个设备共享时直接 `regulator_force_disable()`
- 板上实际常开的电源，DT 中没有标 `regulator-always-on`，又没有消费者驱动 enable → 启动约 30 秒后被关闭

## 4. GPIO（gpiod）

### 4.1 接口

| 接口 | 说明 |
|---|---|
| `devm_gpiod_get(dev, "reset", flags)` | 对应 DT `reset-gpios`（`con_id` 不带 `-gpios` 后缀） |
| `devm_gpiod_get_optional(dev, "enable", flags)` | 不存在时返回 NULL；NULL 传给 `gpiod_set_value*` 是空操作 |
| `devm_gpiod_get_index(dev, "led", i, flags)` | 同一属性中的第 i 个 |
| `devm_gpiod_get_array()` | 多个 GPIO 一次设置 |
| `gpiod_set_value(desc, v)` | **不可睡眠的 GPIO 控制器**（SoC 内部）可用于原子上下文 |
| `gpiod_set_value_cansleep(desc, v)` | 可睡眠；I2C/SPI GPIO 扩展芯片必须用它 |
| `gpiod_get_value*()` | 同上 |
| `gpiod_direction_input/output()` | 运行时切换方向 |
| `gpiod_to_irq(desc)` | GPIO 作为中断时；**更推荐在 DT 中直接写 `interrupts`** |
| `gpiod_set_raw_value*()` | 忽略极性，几乎不需要 |

### 4.2 flags（获取时的初始状态）

| flag | 含义 |
|---|---|
| `GPIOD_ASIS` | 不改变方向和电平 |
| `GPIOD_IN` | 输入 |
| `GPIOD_OUT_LOW` | 输出，**逻辑**低（非有效） |
| `GPIOD_OUT_HIGH` | 输出，**逻辑**高（有效） |
| `GPIOD_OUT_HIGH_OPEN_DRAIN` 等 | 开漏输出 |

### 4.3 逻辑电平与极性

- `gpiod_set_value(desc, 1)` 表示**有效**，物理电平由 DT 中的 `GPIO_ACTIVE_LOW/HIGH` 决定
- 低电平复位的芯片：DT 写 `reset-gpios = <&gpio1 6 GPIO_ACTIVE_LOW>`，驱动中 `1` = 进入复位，`0` = 释放复位
- **驱动里不要再手动反转**，否则板级改为高有效时驱动就错了

### 4.4 常见错误

- 使用旧的整数 GPIO 接口（`gpio_request`、`of_get_named_gpio`）——新代码禁止
- I2C GPIO 扩展芯片上调用 `gpiod_set_value()` → `WARN_ON(desc->gdev->chip->can_sleep)` 警告
- 获取时用 `GPIOD_ASIS`，之后直接 `gpiod_set_value` 而没设置方向
- 同一 GPIO 被两个驱动获取 → `-EBUSY`（共享复位脚可用 `GPIOD_FLAGS_BIT_NONEXCLUSIVE`，但要自己处理协调）

## 5. pinctrl

- 驱动核心在 probe 前**自动**应用 `default` 状态（若定义了 `init` 状态，则先应用 `init`，probe 成功后切到 `default`）
- 一般驱动不需要调用 pinctrl 接口
- 需要在休眠时切换引脚状态（例如防漏电）：

```dts
pinctrl-names = "default", "sleep";
pinctrl-0 = <&foo_pins>;
pinctrl-1 = <&foo_pins_sleep>;
```

```c
/* suspend 末尾 */
pinctrl_pm_select_sleep_state(dev);
/* resume 开头 */
pinctrl_pm_select_default_state(dev);
```

- 还有 `idle` 状态（`pinctrl_pm_select_idle_state`），用于 runtime suspend
- 需要运行时切换自定义状态（例如 I2C 总线恢复切成 GPIO）：`devm_pinctrl_get()` + `pinctrl_lookup_state()` + `pinctrl_select_state()`
- 引脚复用冲突时 pinctrl 驱动会打印 `pin xxx already requested by yyy`，说明 DT 中两个节点使用了同一引脚

## 6. 中断

### 6.1 获取中断号

| 接口 | 说明 |
|---|---|
| `platform_get_irq(pdev, i)` | 返回 >0 的中断号或负错误码（**不会返回 0**），失败时自身已打印错误 |
| `platform_get_irq_optional()` | 不存在时返回 `-ENXIO` 且不打印 |
| `platform_get_irq_byname(pdev, "tx")` | 对应 DT `interrupt-names` |
| `client->irq`（I2C）/ `spi->irq` | 总线已解析，0 或负数表示没有中断 |
| `fwnode_irq_get()` / `of_irq_get()` | 子节点等场景，可能返回 `-EPROBE_DEFER` |

### 6.2 注册接口与 flags

| 接口 | 用途 |
|---|---|
| `devm_request_irq(dev, irq, handler, flags, name, dev_id)` | 硬中断处理函数（原子上下文） |
| `devm_request_threaded_irq(dev, irq, hardirq, thread_fn, flags, name, dev_id)` | `hardirq` 为 NULL 时只有线程函数，需 `IRQF_ONESHOT` |
| `devm_request_any_context_irq()` | 父中断控制器本身可睡眠（嵌套线程化）时自动选择 |

| flag | 含义 |
|---|---|
| `IRQF_ONESHOT` | 线程函数执行完之前保持中断屏蔽；**电平触发 + 线程化中断必须使用** |
| `IRQF_SHARED` | 共享中断线；处理函数必须能判断是否本设备，`dev_id` 唯一且非 NULL |
| `IRQF_NO_AUTOEN`（5.12+） | 注册后不自动使能，稍后 `enable_irq()`；替代旧的 `irq_set_status_flags(irq, IRQ_NOAUTOEN)` |
| `IRQF_NO_SUSPEND` | 系统休眠期间不禁用（极少需要，唤醒应使用 `enable_irq_wake`） |
| `IRQF_TRIGGER_*` | **不要写**：触发类型由 DT 的 `interrupts` 决定；只在没有固件描述时才写 |

### 6.3 处理函数返回值

| 返回值 | 含义 |
|---|---|
| `IRQ_NONE` | 不是本设备的中断（或无法处理） |
| `IRQ_HANDLED` | 已处理 |
| `IRQ_WAKE_THREAD` | 硬中断部分请求唤醒线程函数 |

### 6.4 运行时控制

| 接口 | 可睡眠 | 说明 |
|---|---|---|
| `disable_irq(irq)` | **是** | 屏蔽并**等待正在执行的处理函数（包括线程）结束**；不能在该中断的处理函数中调用 |
| `disable_irq_nosync(irq)` | 否 | 只屏蔽不等待 |
| `enable_irq(irq)` | 否 | 与 disable 计数配对 |
| `synchronize_irq(irq)` | 是 | 等待正在执行的处理函数结束 |
| `enable_irq_wake()` / `disable_irq_wake()` | — | 唤醒源设置，见 `power-management.md` |

### 6.5 GPIO 扩展芯片作为中断控制器

I2C GPIO 扩展芯片的父中断是线程化的，子中断需用 `handle_nested_irq()` 分发，子设备驱动只能用线程化处理函数（或 `request_any_context_irq`）。优先使用 `regmap-irq` 框架或 gpiolib 的 `gpio_irq_chip`，不要自己实现。

## 7. regmap

### 7.1 regmap_config 关键字段

| 字段 | 说明 |
|---|---|
| `reg_bits` / `val_bits` / `reg_stride` | 地址位宽、数据位宽、地址步进（MMIO 32 位寄存器 `reg_stride = 4`） |
| `max_register` | 最大地址；debugfs 和缓存依赖它 |
| `readable_reg` / `writeable_reg` / `volatile_reg` / `precious_reg` | 回调；或用 `rd_table`/`wr_table`/`volatile_table`/`precious_table` |
| `cache_type` | `REGCACHE_NONE`、`REGCACHE_RBTREE`、`REGCACHE_FLAT`、`REGCACHE_MAPLE`（6.4+，推荐） |
| `reg_defaults` / `num_reg_defaults` | 复位默认值，可减少初始化时的读操作；必须与手册一致 |
| `use_single_read` / `use_single_write` | 芯片不支持地址自动递增时 |
| `fast_io` | 使用 spinlock 代替 mutex（MMIO regmap 自动设置） |
| `use_raw_spinlock` | PREEMPT_RT 下在硬中断中访问 MMIO regmap |
| `disable_locking` | 驱动自己保证互斥时 |
| `read_flag_mask` / `write_flag_mask` | SPI 读写标志位 |
| `val_format_endian` | 寄存器值的字节序 |

### 7.2 常用接口

| 接口 | 说明 |
|---|---|
| `regmap_read` / `regmap_write` | 单寄存器 |
| `regmap_update_bits(map, reg, mask, val)` | 读改写，在 regmap 锁内完成，**不同寄存器之间不原子** |
| `regmap_set_bits` / `regmap_clear_bits`（5.10+） | 简写 |
| `regmap_bulk_read/write(map, reg, buf, count)` | count 是**寄存器个数**，不是字节数 |
| `regmap_raw_read/write` | 原始字节流 |
| `regmap_field_*`（`devm_regmap_field_alloc` + `REG_FIELD(reg, lsb, msb)`） | 位域访问，避免手写掩码 |
| `regmap_read_poll_timeout(map, reg, val, cond, sleep_us, timeout_us)` | 轮询，`_atomic` 变体用于原子上下文（仅限 fast_io regmap） |
| `regcache_cache_only(map, true)` | 断电后只写缓存不访问硬件 |
| `regcache_mark_dirty()` + `regcache_sync()` | 上电后把缓存写回硬件 |

### 7.3 易失与读清除

- **会被硬件改变的寄存器必须标为 volatile**（状态、数据、中断状态、自清零控制位），否则读到的是缓存的旧值
- **读操作有副作用的寄存器标为 precious**（读清除的中断状态、FIFO 数据），防止 debugfs 读取或缓存同步时误清除
- 软复位后硬件寄存器恢复默认值：`regcache_mark_dirty()` 后 `regcache_sync()`，或 `regcache_drop_region()` 丢弃缓存

### 7.4 上下文

- I2C/SPI regmap 内部使用 mutex，并会睡眠，**不能在硬中断或自旋锁中调用**
- MMIO regmap（`devm_regmap_init_mmio`）使用 spinlock，可以在硬中断中调用；若同时需要时钟，用 `devm_regmap_init_mmio_clk()`，regmap 会在每次访问时开关时钟

## 8. DT 属性读取

| 接口 | 说明 |
|---|---|
| `device_property_read_u32(dev, "foo,gain", &v)` | 统一 fwnode 接口（DT/ACPI/软件节点），**推荐** |
| `device_property_read_u32_array()` / `_string()` / `_bool()` | 同上 |
| `device_property_match_string()` | 字符串枚举属性 → 索引 |
| `device_get_match_data(dev)` | 取 `of_device_id.data`，用于区分芯片变体 |
| `device_for_each_child_node(dev, child)` | 遍历子节点；中途退出要 `fwnode_handle_put(child)`；6.x 有 `_scoped` 版本 |
| `of_property_read_*` | 仅 DT；已有代码可保留 |

规则：

- **读取后校验范围**，非法值返回 `-EINVAL` 并打印
- 可选属性不存在时（返回 `-EINVAL`）使用默认值，默认值写在 binding 中
- 厂商自定义属性带前缀（`vendor,xxx`），带单位的属性使用标准后缀（`-microvolt`、`-ohms`、`-us`、`-hz`）
- 芯片变体用 `of_device_id.data` 指向 `const struct foo_chip_info`，不要根据 compatible 字符串做 `strcmp`

```c
struct foo_chip_info {
	unsigned int id;
	unsigned int num_channels;
};

static const struct foo_chip_info foo100_info = { .id = 0x5a, .num_channels = 2 };
static const struct foo_chip_info foo200_info = { .id = 0x5b, .num_channels = 4 };

static const struct of_device_id foo_of_match[] = {
	{ .compatible = "vendor,foo100", .data = &foo100_info },
	{ .compatible = "vendor,foo200", .data = &foo200_info },
	{ }
};

/* probe 中 */
priv->info = device_get_match_data(dev);
if (!priv->info)
	return -ENODEV;
```

I2C 驱动在同时支持 `i2c_device_id` 时，6.x 可用 `i2c_get_match_data(client)`（6.5+）同时覆盖 DT 与 id_table。
