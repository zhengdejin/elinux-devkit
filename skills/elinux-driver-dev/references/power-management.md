# 电源管理：runtime PM、系统休眠、唤醒源、电源域

## 1. 两套机制

| 机制 | 触发 | 粒度 | 目的 |
|---|---|---|---|
| runtime PM | 设备空闲（引用计数为 0）时 | 单个设备 | 运行中省电 |
| 系统休眠（suspend-to-RAM / s2idle） | `echo mem > /sys/power/state` 等 | 全系统 | 待机 |

两者共用"断电/上电"代码：把断电和上电逻辑写进 runtime PM 回调，系统休眠用 `pm_runtime_force_suspend/resume` 复用（模板 [32] 的做法）。

## 2. runtime PM

### 2.1 核心概念

- **usage_count**：使用者引用计数。>0 时设备保持 active
- **状态**：`active`、`suspended`、`resuming`、`suspending`（`/sys/devices/.../power/runtime_status`）
- 回调运行在**进程上下文，可以睡眠**（除非设置了 `pm_runtime_irq_safe()`）
- 父设备在任何子设备 active 时保持 active（除非父设备 `ignore_children`）

### 2.2 接口

| 接口 | 作用 | 注意 |
|---|---|---|
| `pm_runtime_resume_and_get(dev)`（5.10+） | 引用 +1 并同步唤醒 | **失败时自动回退引用计数**，推荐 |
| `pm_runtime_get_sync(dev)` | 引用 +1 并同步唤醒 | 失败时**引用计数仍然 +1**，必须调用 `pm_runtime_put_noidle()` 回退，常被遗漏 |
| `pm_runtime_get(dev)` | 引用 +1，异步唤醒 | 返回时设备不一定已上电 |
| `pm_runtime_get_noresume(dev)` | 只加引用 | — |
| `pm_runtime_get_if_active(dev)` | 设备 active 时加引用并返回 1，否则返回 0 | 中断处理函数中判断设备是否上电；**6.9 前的签名为 `(dev, bool ign_usage_count)`** |
| `pm_runtime_get_if_in_use(dev)` | active 且已有引用时加引用 | — |
| `pm_runtime_put(dev)` | 引用 -1，为 0 时异步 idle | — |
| `pm_runtime_put_sync(dev)` | 引用 -1，为 0 时同步 idle/suspend | 原子上下文不可用 |
| `pm_runtime_put_autosuspend(dev)` | 引用 -1，延时后挂起 | 之前调用 `pm_runtime_mark_last_busy()` |
| `pm_runtime_put_noidle(dev)` | 只减引用 | 用于回退 |
| `pm_runtime_mark_last_busy(dev)` | 刷新 autosuspend 计时 | — |
| `pm_runtime_set_active(dev)` / `pm_runtime_set_suspended(dev)` | 在**未使能** runtime PM 时声明当前状态 | 必须在 enable 之前 |
| `pm_runtime_enable(dev)` / `devm_pm_runtime_enable(dev)`（5.15+） | 使能 | devm 版本在解绑时 disable 并关闭 autosuspend |
| `pm_runtime_set_autosuspend_delay(dev, ms)` / `pm_runtime_use_autosuspend(dev)` | autosuspend 设置 | — |
| `pm_runtime_suspended(dev)` / `pm_runtime_active(dev)` / `pm_runtime_status_suspended(dev)` | 查询 | 只用于调试和清理路径，不要用于同步决策 |

### 2.3 进程上下文访问硬件的标准写法

```c
ret = pm_runtime_resume_and_get(dev);
if (ret)
	return ret;

/* 访问硬件 */

pm_runtime_mark_last_busy(dev);
pm_runtime_put_autosuspend(dev);
```

**每一条访问寄存器的路径都要这样包裹**：sysfs、ioctl、debugfs、子系统回调（IIO `read_raw`、hwmon `read`、gpio `get/set`……）。

### 2.4 probe 中的初始化（两种可行方式）

**方式 A：probe 中手动上电，然后告诉 runtime PM（模板 [32] 采用）**

```c
foo_power_on(priv);
pm_runtime_set_active(dev);
/* 登记 devm 断电动作，注册中断…… */
pm_runtime_set_autosuspend_delay(dev, 1000);
pm_runtime_use_autosuspend(dev);
devm_pm_runtime_enable(dev);
pm_runtime_mark_last_busy(dev);
/* probe 返回后驱动核心发起 idle，延时后挂起 */
```

**方式 B：先使能 runtime PM，再通过 get 上电**

```c
devm_pm_runtime_enable(dev);
ret = pm_runtime_resume_and_get(dev);     /* 调用 runtime_resume 回调上电 */
if (ret)
	return ret;
/* 初始化…… */
pm_runtime_put_autosuspend(dev);
```

方式 B 在 `CONFIG_PM=n` 时不会调用回调，设备**不会上电**。需要支持 `CONFIG_PM=n` 的驱动使用方式 A。

### 2.5 CONFIG_PM=n 的行为

- `pm_runtime_*` 变为空函数，`pm_runtime_resume_and_get()` 返回 0
- runtime PM 回调永远不会被调用 → 设备保持 probe 中的上电状态
- 因此 **probe 必须自己完成上电**，解绑时必须自己断电（模板中 `foo_disable` 检查状态后断电）
- 回调函数和 pm_ops 用 `pm_ptr()` 引用，避免未使用警告；旧代码用 `__maybe_unused`

### 2.6 中断与 runtime PM

| 方案 | 做法 | 适用 |
|---|---|---|
| 挂起时禁用中断（模板 [32]） | runtime suspend 中 `disable_irq()` 后断电，resume 中初始化后 `enable_irq()` | 设备挂起时不需要产生中断 |
| 中断中判断状态 | `if (pm_runtime_get_if_active(dev) <= 0) return IRQ_NONE;` … `pm_runtime_put(dev)` | 共享中断线 |
| 中断唤醒设备 | 硬中断中 `pm_runtime_get()`（异步）并把工作交给 resume 后的路径；或线程函数中 `pm_runtime_resume_and_get()` | 设备挂起时也会产生中断（如 wake-on-event） |

**禁止**：在线程化中断中 `pm_runtime_resume_and_get()`，同时在 runtime suspend 中 `disable_irq()` —— suspend 回调等待线程结束，线程等待 suspend 结束，死锁（模板 [32] 注释中的情况）。

### 2.7 irq_safe

`pm_runtime_irq_safe(dev)` 让回调在原子上下文中执行，允许在硬中断中同步 get/put。代价：**父设备将永远保持 active**，且回调中不能睡眠（不能用 `clk_prepare`、regulator、I2C）。一般不推荐。

## 3. 系统休眠

### 3.1 阶段与顺序

休眠：`prepare` → `suspend` → `suspend_late` → `suspend_noirq` → 平台进入低功耗
唤醒：`resume_noirq` → `resume_early` → `resume` → `complete`

- 同一阶段内，**子设备先于父设备挂起、后于父设备恢复**；device link 的消费者先于供应者挂起
- `suspend_noirq` 阶段设备中断已被禁用（除唤醒中断）
- 需要在其他设备之后挂起或之前恢复（例如总线控制器、I2C 适配器），使用 `_late/_early` 或 `_noirq` 阶段

### 3.2 pm_ops 定义宏

| 宏 | 版本 | 含义 |
|---|---|---|
| `DEFINE_SIMPLE_DEV_PM_OPS(name, suspend, resume)` | 5.17+ | 只有系统休眠回调 |
| `DEFINE_RUNTIME_DEV_PM_OPS(name, rt_suspend, rt_resume, idle)` | 5.17+ | runtime 回调 + 系统休眠使用 `pm_runtime_force_suspend/resume` |
| `_DEFINE_DEV_PM_OPS(...)` / 手写 `struct dev_pm_ops` + `SYSTEM_SLEEP_PM_OPS()`/`RUNTIME_PM_OPS()` | 5.17+ | 自定义组合 |
| `SIMPLE_DEV_PM_OPS` / `SET_SYSTEM_SLEEP_PM_OPS` / `SET_RUNTIME_PM_OPS` | 旧版本 | 回调需加 `__maybe_unused` |

引用时：`.pm = pm_ptr(&foo_pm_ops)`（含 runtime 回调）或 `pm_sleep_ptr(&foo_pm_ops)`（只有系统休眠回调）。

### 3.3 pm_runtime_force_suspend/resume

- `force_suspend`：若设备 active，调用 runtime suspend 回调并禁用 runtime PM
- `force_resume`：**只有在休眠前设备是 active 且有使用者时才恢复**；否则保持挂起，等下一次 get 时再上电
- 适用于"断电即可，恢复时重新初始化"的设备

### 3.4 自定义系统休眠回调的要点

| suspend 中 | resume 中 |
|---|---|
| 停止新请求（设置标志 / 停止队列） | 恢复时钟、电源、释放复位 |
| 停止 DMA，等待传输完成 | 恢复寄存器（`regcache_sync`） |
| 屏蔽硬件中断，`disable_irq()` 或依赖 noirq 阶段 | 重新使能中断 |
| 取消或刷新 work/timer | 重新启动周期任务 |
| 保存寄存器（或 `regcache_cache_only(map, true)`） | 恢复请求处理 |
| 断电 | — |

- suspend 返回错误会**中止整个系统休眠**，只在确实无法休眠时返回错误
- resume 中出错只能打印，系统会继续唤醒
- 不要在 suspend/resume 中等待用户态

## 4. 唤醒源

### 4.1 DT 与 probe

```dts
foo@48 {
	...
	interrupts = <5 IRQ_TYPE_LEVEL_LOW>;
	wakeup-source;
};
```

```c
/* probe 中 */
device_init_wakeup(dev, device_property_read_bool(dev, "wakeup-source"));
```

`device_init_wakeup(dev, true)` 声明设备有唤醒能力并默认使能；用户可通过 `/sys/devices/.../power/wakeup` 开关。解绑时调用 `device_init_wakeup(dev, false)`，或用 `devm_device_init_wakeup()`（6.x 较新版本提供）。

### 4.2 suspend/resume 中

```c
static int foo_suspend(struct device *dev)
{
	struct foo_priv *priv = dev_get_drvdata(dev);

	if (device_may_wakeup(dev))
		return enable_irq_wake(priv->irq);	/* 保持供电与中断 */

	/* 否则正常断电 */
	return pm_runtime_force_suspend(dev);
}

static int foo_resume(struct device *dev)
{
	struct foo_priv *priv = dev_get_drvdata(dev);

	if (device_may_wakeup(dev))
		return disable_irq_wake(priv->irq);

	return pm_runtime_force_resume(dev);
}
```

- 作为唤醒源时，设备及其中断路径（GPIO 控制器、电源域）必须保持供电
- 另一种方式：`dev_pm_set_wake_irq(dev, irq)`（唤醒中断由 PM 核心自动管理）；有单独唤醒脚时用 `dev_pm_set_dedicated_wake_irq()`
- 唤醒事件需要阻止"正在进入休眠"的竞态时，在处理函数中调用 `pm_wakeup_event(dev, 0)` / `pm_stay_awake()`

## 5. 电源域（genpd）

- DT 中 `power-domains = <&power PD_FOO>;` 只有一个电源域时，驱动核心在 probe 前自动 attach，**电源域的开关随设备的 runtime PM 状态变化**。所以驱动正确使用 runtime PM 即可
- 多个电源域时不会自动 attach：使用 `dev_pm_domain_attach_by_name()` 获得虚拟设备，再用 device link 关联；6.9+ 可用 `dev_pm_domain_attach_list()`
- 驱动没有使能 runtime PM 时，电源域会在 probe 后保持开启（启动后 `pd_ignore_unused` 未设置时，未使用的电源域在 late_initcall 被关闭）
- 调试：`/sys/kernel/debug/pm_genpd/pm_genpd_summary`

## 6. 调试

| 方法 | 用途 |
|---|---|
| `cat /sys/devices/.../power/runtime_status`、`runtime_usage`、`runtime_active_time`、`runtime_suspended_time` | runtime PM 状态与引用计数（`runtime_usage` 需 `CONFIG_PM_ADVANCED_DEBUG`） |
| `echo on > /sys/devices/.../power/control` | 禁止 runtime 挂起（排查是否 PM 引起） |
| `echo 1 > /sys/power/pm_debug_messages` | 打印休眠流程 |
| 启动参数 `no_console_suspend` | 休眠过程中保持串口输出 |
| `echo devices > /sys/power/pm_test; echo mem > /sys/power/state` | 只走到设备挂起阶段就返回，逐级排查（`freezer`/`devices`/`platform`/`processors`/`core`） |
| `initcall_debug` + `echo 1 > /sys/power/pm_print_times` | 每个设备 suspend/resume 耗时 |
| `cat /sys/kernel/debug/suspend_stats` | 失败次数与最后失败的设备 |
| `cat /sys/kernel/debug/wakeup_sources` | 唤醒源统计；查找阻止休眠的 wakelock |
| `CONFIG_DPM_WATCHDOG` | 某设备回调卡住时 panic 并打印栈 |
| `rtcwake -m mem -s 5` | 定时唤醒的休眠循环测试 |

## 7. 常见错误

| 错误 | 后果 | 修正 |
|---|---|---|
| `pm_runtime_get_sync()` 失败后没有 `put_noidle` | 引用计数泄漏，设备永远不挂起 | 改用 `pm_runtime_resume_and_get()` |
| 某条访问路径没有 get/put | 设备挂起后访问 → SError / 外部中止 | 所有访问入口都包裹 |
| get/put 不配对（错误路径提前 return） | 计数泄漏或下溢（`Runtime PM usage count underflow!`） | 用 goto 统一出口 |
| `set_active` 放在 `pm_runtime_enable` 之后 | 返回 `-EAGAIN`，状态不一致 | 先 set_active 再 enable |
| 线程化中断中同步 resume + suspend 中 `disable_irq` | 死锁 | 见 2.6 |
| suspend 中关电但中断仍使能 | resume 前中断到来访问断电硬件 | suspend 中先屏蔽中断 |
| 唤醒源设备在 suspend 中被断电 | 无法唤醒 | `device_may_wakeup()` 时保持供电并 `enable_irq_wake` |
| resume 没有恢复寄存器 | 唤醒后功能异常 | `regcache_mark_dirty` + `regcache_sync`，或重新初始化 |
| 依赖 `CONFIG_PM=y` 才上电 | `CONFIG_PM=n` 时设备不工作 | 方式 A |
