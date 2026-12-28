# 内核版本 API 差异与兼容写法

## 1. 版本策略

| 场景 | 规则 |
|---|---|
| 目标版本来源 | 以 el-project-context（`.embedded-kit.yaml` 的 `kernel.version`，须 `version_confirmed: true`）为准；无确认标记时 driver-dev 必须先提问确认，**不得静默默认 6.1 开写** |
| 主线提交 / 原厂树内 | **只写目标版本的 API**，不留 `#if LINUX_VERSION_CODE`；版本判断是 out-of-tree 专属 |
| out-of-tree 模块跨版本 | 用 `LINUX_VERSION_CODE` 条件编译，见第 8 节；支持的范围写进模块 README |
| 原厂 BSP（vendor_tree） | **版本号会说谎**：原厂经常把新 API 回移到旧版本内核，或删掉新版本的接口。`LINUX_VERSION_CODE` 判断不可靠时，改用编译期特性探测（第 8.2 节）或直接查原厂头文件 |

本文标注"（约）"的版本号是记忆值，**精确到小版本时用第 9 节的方法对源码核实**，不要直接引用进提交说明。

## 2. probe / remove 签名演变

### 2.1 platform

| 内核版本 | remove 写法 |
|---|---|
| ≤ 6.10 | `int (*remove)(struct platform_device *)`，返回值被忽略 |
| 6.3 ~ 6.12 | 过渡接口 `void (*remove_new)(struct platform_device *)` |
| ≥ 6.11 | `void (*remove)(struct platform_device *)` |

probe 签名始终是 `int (*probe)(struct platform_device *)`。全部资源用 devm 时不需要 remove。

### 2.2 I2C

| 内核版本 | probe 写法 |
|---|---|
| ≤ 6.2 | `.probe = int (*)(struct i2c_client *, const struct i2c_device_id *)` |
| 4.10 ~ 6.5 | 过渡接口 `.probe_new = int (*)(struct i2c_client *)`（推荐，DT 匹配时 id 参数本来就无用） |
| ≥ 6.3 | `.probe = int (*)(struct i2c_client *)`（单参数）；`probe_new` 于 6.6（约）移除 |

remove：≤ 6.0 返回 int；**6.1 起返回 void**。

### 2.3 SPI

probe 签名稳定：`int (*probe)(struct spi_device *)`。remove：**6.0 起返回 void**。DT 匹配时仍保留 `spi_device_id` 表，否则有警告（见 `driver-model-and-devm.md` 1.1）。

## 3. devm 便捷接口与旧版本替代

下表左列是"获取并自动使能/释放"的便捷接口；目标内核不满足时用右列替代。完整列表见 `driver-model-and-devm.md` 4.4。

| 便捷接口 | 引入 | 旧版本替代 |
|---|---|---|
| `devm_platform_ioremap_resource(pdev, 0)` | 5.1 | `devm_ioremap_resource(dev, platform_get_resource(pdev, IORESOURCE_MEM, 0))` |
| `devm_platform_get_and_ioremap_resource()` | 5.7 | 同上，需要 res 时分开写 |
| `devm_clk_get_enabled(dev, name)` | 6.3 | `devm_clk_get()` + `clk_prepare_enable()` + `devm_add_action_or_reset()` 登记 disable_unprepare |
| `devm_regulator_get_enable(dev, id)` | 6.1 | `devm_regulator_get()` + `regulator_enable()` + devm action 登记 disable |
| `devm_regulator_bulk_get_enable()` | 6.1 | `devm_regulator_bulk_get()` + `regulator_bulk_enable()` + devm action |
| `devm_pm_runtime_enable(dev)` | 5.15 | `pm_runtime_enable()` + remove 中 `pm_runtime_disable()`（注意与 devm 资源的顺序，见 power-management.md） |
| `devm_mutex_init(dev, &mutex)` | 6.10 | `mutex_init()`（mutex 本身无需销毁，随 priv 释放即可） |
| `devm_work_autocancel(dev, &work)` | 5.15 | `INIT_WORK()` + `devm_add_action_or_reset()` 登记 `cancel_work_sync` |
| `devm_delayed_work_autocancel()` | 5.13 | 同上，`cancel_delayed_work_sync` |
| `devm_reset_control_get_*_deasserted()` | 6.12 | `devm_reset_control_get_exclusive()` + `reset_control_deassert()` |
| `devm_clk_get_optional()` | 5.x | `devm_clk_get()` 后把 `-ENOENT` 转为 NULL（注意不要吞掉 `-EPROBE_DEFER`） |

**替代写法的顺序陷阱**：手动 `clk_prepare_enable` 后用 devm action 登记关闭时，action 必须登记在**所有依赖该时钟的 devm 资源获取之前**（LIFO 保证后获取的先释放）。

## 4. 定时器与下半部

| 接口 | 版本 | 说明 |
|---|---|---|
| `timer_setup(&t, fn, flags)` + `from_timer(priv, t, member)` | 4.14（约） | 替代 `init_timer` + `t.data = (unsigned long)priv` + 强转回调参数；旧写法已移除 |
| `timer_delete_sync()` / `timer_shutdown_sync()` | 6.2 | `del_timer_sync` 的改名；`shutdown` 版本保证定时器不再被重新武装，remove 路径优先用。旧名仍可用 |
| `tasklet_setup(&t, fn)` + `from_tasklet()` | 5.9 | 替代 `tasklet_init(t, fn, (unsigned long)priv)`；新代码优先 threaded IRQ 或 workqueue，tasklet 不鼓励新增使用 |
| `workqueue` 接口 | 稳定 | `INIT_WORK`/`schedule_work`/`cancel_work_sync` 跨版本一致 |

## 5. regmap 缓存

| 项 | 版本 | 说明 |
|---|---|---|
| `REGCACHE_RBTREE` | 6.5（约）移除 | 旧内核默认选择 |
| `REGCACHE_MAPLE` | 6.4 引入 | 新内核推荐；6.1 模板中写 RBTREE 并注释"6.4+ 推荐 MAPLE" |
| `REGCACHE_NONE` | 稳定 | 寄存器多数易变（状态寄存器）时不缓存 |

## 6. 用户态接口与字符串

| 接口 | 版本 | 说明 |
|---|---|---|
| `sysfs_emit(buf, ...)` | 5.10 | sysfs show 回调中替代 `sprintf`/`snprintf`，保证不越过 PAGE_SIZE；旧版本用 `scnprintf(buf, PAGE_SIZE, ...)` |
| `class_create(name)` | 6.4 | 去掉 `THIS_MODULE` 首参；旧版本 `class_create(THIS_MODULE, name)` |
| `strscpy(dst, src, size)` | 4.3 引入 | 替代 `strlcpy`（6.8 约移除）与 `strncpy`；返回负值表示截断 |
| `vm_flags_set(vma, flags)` | 6.3 | 替代直接写 `vma->vm_flags`；见 `dma-and-memory.md` |
| `kstrtoint`/`kstrtobool` 等 | 稳定 | sysfs store 解析一律用 kstrto*，不用 sscanf |

## 7. 电源管理宏

| 写法 | 版本 | 说明 |
|---|---|---|
| `SIMPLE_DEV_PM_OPS()` + `#ifdef CONFIG_PM_SLEEP` 包裹 | 旧 | 需要 ifdef，否则未使用变量警告 |
| `DEFINE_SIMPLE_DEV_PM_OPS()` + `pm_sleep_ptr()` | 5.17（约） | 无需 ifdef；`pm_ptr()` 用于 runtime PM 同理 |
| `SET_SYSTEM_SLEEP_PM_OPS` / `SET_RUNTIME_PM_OPS` | 稳定 | 手动填 `dev_pm_ops` 时用 |

```c
static DEFINE_SIMPLE_DEV_PM_OPS(foo_pm_ops, foo_suspend, foo_resume);

static struct platform_driver foo_driver = {
	.driver = {
		.name = "foo",
		.of_match_table = foo_of_match,
		.pm = pm_sleep_ptr(&foo_pm_ops),
	},
};
```

## 8. out-of-tree 兼容写法

### 8.1 LINUX_VERSION_CODE 条件编译

```c
#include <linux/version.h>

static struct i2c_driver foo_driver = {
	.driver = {
		.name = "foo",
		.of_match_table = foo_of_match,
	},
#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 3, 0)
	.probe = foo_probe,
#else
	.probe_new = foo_probe,
#endif
	.remove = foo_remove,		/* 6.1+ 返回 void；更旧版本需另行适配 */
	.id_table = foo_id,
};
```

规则：

- 每个 `#if` 分支都必须能编译（交付前对支持的每个版本各构建一次，做不到时在 README 声明实测过的版本）
- 条件编译只包**签名/接口差异**，不要包业务逻辑
- 主线风格的驱动不要带这些 `#if`；模板中的版本判断在主线提交时删除

### 8.2 原厂树的特性探测

原厂内核版本号不可信时，用编译期探测代替版本判断（conftest 思路）：

```bash
# 在模块构建脚本中：试编译一小段用到目标 API 的代码
cat > conftest.c <<'EOF'
#include <linux/clk.h>
void t(struct device *d) { devm_clk_get_enabled(d, "x"); }
EOF
if make -C "$KDIR" M="$PWD" obj-m=conftest.o >/dev/null 2>&1; then
    echo '#define HAVE_DEVM_CLK_GET_ENABLED 1' >> compat_config.h
fi
```

代码中 `#include "compat_config.h"` 后用 `#ifdef HAVE_DEVM_CLK_GET_ENABLED` 分支（compat_config.h 由构建脚本生成，注意先清空再生成）。也可以直接 `grep` 原厂内核头文件确认接口是否存在——比版本号可靠。

## 9. 如何核实一个 API 的引入版本

在内核源码树中：

```bash
# 找到引入该符号的提交
git log --oneline -S 'devm_clk_get_enabled' -- include/linux/clk.h

# 该提交最早出现在哪个正式版本
git tag --contains <commit> | grep -E '^v[0-9]+\.[0-9]+$' | sort -V | head -1

# 确认目标版本中接口的真实签名
git show v6.1:include/linux/i2c.h | grep -A3 'int (\*probe)'
```

没有源码树时：查 kernel.org 的 elixir 交叉引用（elixir.bootlin.com）按版本浏览头文件。**不要凭记忆把版本号写进提交说明或对外文档**。

## 10. 其他常见差异速查

| 项 | 说明 |
|---|---|
| `MODULE_DESCRIPTION()` | 6.8（约）起 W=1 对缺失报 warning；所有模块补齐 DESCRIPTION/LICENSE/DEVICE_TABLE |
| GPIO | 一律用 `devm_gpiod_get*` 描述符接口；`linux/gpio.h` 的编号式旧接口（`gpio_request`/`of_get_named_gpio`）已废弃，新代码禁用 |
| DT 属性读取 | `of_property_read_*` 稳定；需要同时支持 ACPI 时用 `device_property_read_*`（fwnode 层） |
| `platform_get_irq()` | 失败返回负错误码（含 `-EPROBE_DEFER`），**不要检查 0**；可选中断用 `platform_get_irq_optional()` |
| DMA mask | `dma_set_mask_and_coherent()` 一次设置；失败再尝试 32 位回退 |
| `dev_err_probe()` | 5.9（约）引入；更旧内核 probe 失败路径手动判断 `-EPROBE_DEFER` 后决定是否打印 |
| `fsleep(us)` | 5.8 引入；自动按延时长度选择 usleep_range/msleep，上下电时序优先用（见 power-sequence.md） |
| `pm_runtime_resume_and_get()` | 5.10 引入；失败时自动平衡引用计数，替代 `pm_runtime_get_sync` + 失败 `pm_runtime_put_noidle` |
| `devm_rtc_register_device()` | 5.11 引入；替代 `rtc_register_device`（devm 托管） |
| SPI `master` → `host` 命名 | 6.4 起逐步迁移；新增 `spi_alloc_host`/`devm_spi_alloc_host` 等，旧名仍可用 |
| reset-gpio 通用复位驱动 | 6.8 引入；以 reset controller 方式使用 `reset-gpios`，外设复位可考虑复用 |
| `devm_reset_control_get_optional_exclusive()` | 4.x 起推荐；替代 `devm_reset_control_get_optional()`（明确 exclusive 语义） |

## 11. 检查清单

- [ ] 输出中声明了目标内核版本与来源（配置 version_confirmed / 用户给定 / 会话确认）
- [ ] 主线交付无 `#if LINUX_VERSION_CODE`；out-of-tree 交付声明了支持版本范围
- [ ] 每个便捷 devm 接口确认目标版本存在，否则用第 3 节替代且顺序正确
- [ ] probe/remove 签名与目标版本匹配（第 2 节）
- [ ] 原厂树项目：关键接口用头文件 grep 或特性探测确认，不信任版本号
- [ ] 对外文档中的版本号已按第 9 节核实