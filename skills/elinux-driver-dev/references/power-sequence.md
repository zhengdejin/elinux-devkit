# 外设供电、复位、使能控制参考

> 本文件由 embedded-linux-driver-dev skill 按需读取。所有时序数值均为占位值，必须按 datasheet 修改。
> API 是否可用，以目标内核头文件为准。内核 < 5.9 时，把 `dev_err_probe` 改为 `dev_err` 加 `return`；内核 < 5.8 时，把 `fsleep` 改为 `usleep_range` 或 `msleep`。
> GPIO 属性命名遵循 SKILL.md 中的"团队约定 1"（`oem,<名称>-gpio`）。

## 1. 标准模板（多路电源 + reset + enable）

```c
#include <linux/delay.h>
#include <linux/gpio/consumer.h>
#include <linux/regulator/consumer.h>

/*
 * TODO(DEVICE-SPECIFIC): 按 datasheet 确认电源路数、名称及上电顺序。
 * 数组顺序即上电顺序。
 */
static const char * const xxx_supply_names[] = {
	"vddio",
	"vdd",
};

#define XXX_NUM_SUPPLIES	ARRAY_SIZE(xxx_supply_names)

struct xxx_data {
	struct device *dev;
	struct regmap *regmap;
	struct regulator_bulk_data supplies[XXX_NUM_SUPPLIES];
	struct gpio_desc *reset_gpio;
	struct gpio_desc *enable_gpio;
};

static int xxx_power_on(struct xxx_data *data)
{
	int i, ret;

	/*
	 * 逐路使能，保证顺序（regulator_bulk_enable 不保证顺序）。
	 * 如果 datasheet 无顺序要求，可改用 regulator_bulk_enable()。
	 */
	for (i = 0; i < XXX_NUM_SUPPLIES; i++) {
		ret = regulator_enable(data->supplies[i].consumer);
		if (ret) {
			dev_err(data->dev, "failed to enable %s: %d\n",
				data->supplies[i].supply, ret);
			goto err_disable;
		}
		/* TODO(DEVICE-SPECIFIC): 各路电源之间的间隔（datasheet 上电时序图） */
		fsleep(1000);
	}

	/* TODO(DEVICE-SPECIFIC): 电源稳定后到 EN 有效的时间 */
	gpiod_set_value_cansleep(data->enable_gpio, 1);
	fsleep(1000);

	/* reset 在获取时已为有效状态（GPIOD_OUT_HIGH），这里保证最小复位脉宽后释放 */
	/* TODO(DEVICE-SPECIFIC): 最小复位脉宽 tRESET */
	fsleep(1000);
	gpiod_set_value_cansleep(data->reset_gpio, 0);

	/* TODO(DEVICE-SPECIFIC): 复位释放后到可以通信的启动时间 tBOOT */
	fsleep(10000);

	return 0;

err_disable:
	gpiod_set_value_cansleep(data->enable_gpio, 0);
	while (--i >= 0)
		regulator_disable(data->supplies[i].consumer);
	return ret;
}

static void xxx_power_off(struct xxx_data *data)
{
	int i;

	gpiod_set_value_cansleep(data->reset_gpio, 1);
	gpiod_set_value_cansleep(data->enable_gpio, 0);

	/* 逆序下电 */
	for (i = XXX_NUM_SUPPLIES - 1; i >= 0; i--)
		regulator_disable(data->supplies[i].consumer);
}

static void xxx_power_off_action(void *arg)
{
	xxx_power_off(arg);
}

/* probe 中的资源获取与上电部分 */
static int xxx_setup_power(struct xxx_data *data)
{
	struct device *dev = data->dev;
	int i, ret;

	for (i = 0; i < XXX_NUM_SUPPLIES; i++)
		data->supplies[i].supply = xxx_supply_names[i];

	ret = devm_regulator_bulk_get(dev, XXX_NUM_SUPPLIES, data->supplies);
	if (ret)
		return dev_err_probe(dev, ret, "failed to get supplies\n");

	/* DT: oem,rst-gpio。获取时即进入复位 */
	data->reset_gpio = devm_gpiod_get_optional(dev, "oem,rst", GPIOD_OUT_HIGH);
	if (IS_ERR(data->reset_gpio))
		return dev_err_probe(dev, PTR_ERR(data->reset_gpio),
				     "failed to get oem,rst gpio\n");

	/* DT: oem,en-gpio */
	data->enable_gpio = devm_gpiod_get_optional(dev, "oem,en", GPIOD_OUT_LOW);
	if (IS_ERR(data->enable_gpio))
		return dev_err_probe(dev, PTR_ERR(data->enable_gpio),
				     "failed to get oem,en gpio\n");

	ret = xxx_power_on(data);
	if (ret)
		return ret;

	/* 此后 probe 任意步骤失败或 remove 时，都会自动下电 */
	return devm_add_action_or_reset(dev, xxx_power_off_action, data);
}
```

## 2. 简化场景（单路或无顺序要求的电源，内核 ≥ 6.1）

只在电源**不需要**在 PM 回调中开关时使用：

```c
ret = devm_regulator_bulk_get_enable(dev, ARRAY_SIZE(names), names);
if (ret)
	return dev_err_probe(dev, ret, "failed to enable supplies\n");
```

## 3. 断电型休眠

```c
static int xxx_suspend(struct device *dev)
{
	struct xxx_data *data = dev_get_drvdata(dev);

	if (device_may_wakeup(dev))
		return enable_irq_wake(data->irq);   /* 唤醒源：不断电 */

	regcache_cache_only(data->regmap, true);
	xxx_power_off(data);
	return 0;
}

static int xxx_resume(struct device *dev)
{
	struct xxx_data *data = dev_get_drvdata(dev);
	int ret;

	if (device_may_wakeup(dev))
		return disable_irq_wake(data->irq);

	ret = xxx_power_on(data);
	if (ret)
		return ret;

	regcache_cache_only(data->regmap, false);
	regcache_mark_dirty(data->regmap);
	return regcache_sync(data->regmap);
}

/* 内核 >= 5.17；更早的版本使用 SIMPLE_DEV_PM_OPS，并给回调加 __maybe_unused */
static DEFINE_SIMPLE_DEV_PM_OPS(xxx_pm_ops, xxx_suspend, xxx_resume);
/* driver.pm = pm_sleep_ptr(&xxx_pm_ops) */
```

注意：
- 如果 `xxx_power_on` 在 resume 中失败，regulator 已经在内部回滚。但 devm 托管的 `power_off_action` 在 remove 时仍会执行一次 disable，可能导致计数不平衡。对可靠性要求高的驱动，应增加 `powered` 状态标志，在 `power_off` 中判断。
- 使用 regcache 时，regmap_config 中必须配置 `cache_type`，并正确设置 volatile 寄存器。

## 4. 特殊场景速查

| 场景 | 处理方式 |
|------|---------|
| GPIO 来自 I2C/SPI 扩展芯片 | 必须使用 `*_cansleep`；扩展芯片未就绪时 probe 会收到 `-EPROBE_DEFER`，用 `dev_err_probe` 返回即可 |
| 多个器件共用一根 reset | 优先使用 reset controller 框架（内核 ≥ 6.8 支持 reset-gpio 通用驱动，配合 `devm_reset_control_get_shared`）；旧内核可用 `GPIOD_FLAGS_BIT_NONEXCLUSIVE`，但需由用户确认谁负责时序，并加注释说明风险。使用 reset-gpio 通用驱动时，需要标准的 `reset-gpios` 属性，与团队约定冲突。此场景须询问用户，确定是否作为团队约定的例外。 |
| bootloader 已初始化的器件（显示屏、背光） | 使用 `GPIOD_ASIS`，probe 中不要重新复位，避免闪屏；加注释说明 |
| 只有物理电平说明，用户不确定极性 | 在 dts 中加 TODO，提示按原理图确认；驱动代码保持逻辑电平写法不变 |
| 要求复位为脉冲（拉低再拉高） | 获取时用 `GPIOD_OUT_LOW`（不在复位状态），上电后执行 `set 1 → 延时 tRESET → set 0` |
| powerdown / standby 引脚 | 语义为"有效即掉电"，按 reset 的方式处理：获取时置为有效，上电时序中释放 |
| 外设需要外部时钟（如 32k、MCLK） | `devm_clk_get_optional` 加 `clk_prepare_enable`，纳入 power_on/power_off，并在 datasheet 要求的位置使能 |
| 电源 GPIO 与其他器件共用 | 禁止在驱动中直接控制，应在 DT 中建模为 regulator-fixed，由 regulator 引用计数管理 |

## 5. 常见错误

- ❌ `gpiod_set_value(reset, 0)` 想表示"拉低进入复位"：这是把物理电平和逻辑电平混淆了。
- ❌ 在 DT 中写 `GPIO_ACTIVE_LOW`，代码里又手动取反：结果相当于取反两次。
- ❌ 先申请 GPIO（默认输入或高阻），再调用 `gpiod_direction_output`：中间会出现毛刺，应在获取时直接指定初始状态。
- ❌ probe 失败路径上没有下电：器件保持供电，下次 probe 时状态异常。
- ❌ 在 remove 中手动调用 power_off，同时又注册了 devm action：会重复 disable。
- ❌ 中断上半部或持有 spinlock 时调用 `gpiod_set_value_cansleep`。