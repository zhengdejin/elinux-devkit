# 错误路径与资源管理模式库（审查用）

> 审查方法：对每个错误返回点，从该点**倒推**到函数入口，列出"已成功获取的资源集合"，逐一核对是否释放、是否误释放未获取的资源。devm 资源在 probe 失败/remove 返回后自动释放，不在手动核对范围，但**混用**是重点（第 3 节）。

## 1. 标准 goto 回滚

```c
ret = foo_enable_clk(priv);
if (ret)
	goto err_disable_rpm;
ret = foo_request_irq(priv);
if (ret)
	goto err_disable_clk;
ret = foo_register_subsys(priv);
if (ret)
	goto err_free_irq;
return 0;

err_free_irq:
	free_irq(priv->irq, priv);
err_disable_clk:
	clk_disable_unprepare(priv->clk);
err_disable_rpm:
	pm_runtime_disable(dev);
	return ret;
```

| 规则 | 违反时的级别 |
|---|---|
| 标签按"释放什么"命名（`err_disable_clk:`），不用 `err1:` | Minor |
| 回滚顺序 = 获取逆序 | Major/Critical |
| 每个获取点失败后跳到**它之前**的最后一个标签（不释放自己） | Major |
| 错误码原样返回，不统一改 `-EINVAL` | Major |
| probe 路径用 `dev_err_probe()` 返回 | Minor（吞 defer 时升 Major） |

**审查识别**：数获取点与标签数是否对应；重点看**中间插入新获取**的 diff——新失败点是否跳对了标签。

## 2. ERR_PTR / NULL / 负错误码混淆

| 接口类型 | 例子 | 正确检查 |
|---|---|---|
| 返回 ERR_PTR | `clk_get`、`regulator_get`、`reset_control_get`、`devm_ioremap_resource` | `IS_ERR(p)` → `PTR_ERR(p)` |
| 返回 NULL | `kmalloc`、`ioremap`/`devm_ioremap`、`of_find_node_by_name`、`devm_kzalloc` | `if (!p)` → `-ENOMEM` 等 |
| 返回负错误码 | `platform_get_irq`、`regmap_read`、`i2c_transfer`（返回负值或消息数） | `if (ret < 0)` |

```c
/* 错误：clk_get 失败返回 ERR_PTR，NULL 检查永远不命中 */
priv->clk = devm_clk_get(dev, NULL);
if (!priv->clk)
	return -ENOMEM;

/* 正确 */
priv->clk = devm_clk_get(dev, NULL);
if (IS_ERR(priv->clk))
	return dev_err_probe(dev, PTR_ERR(priv->clk), "failed to get clk\n");
```

**审查识别**：对每个资源获取调用确认其返回值约定（不确定时查头文件注释）；`IS_ERR_OR_NULL` 通常是"不知道约定"的信号，要求作者明确。可选资源用 `_optional` 接口（返回 NULL 表示不存在），不要自己把 `-ENOENT` 转 NULL 时吞掉 `-EPROBE_DEFER`。

## 3. devm 与手动资源混用

核心事实：**remove() 先运行，devm 资源在 remove 返回后才按 LIFO 释放**。

| 混用形态 | 判定 |
|---|---|
| 全 devm，获取顺序正确 | ✅ |
| devm 中断 + remove 中手动释放中断要用的资源 | ❌ Critical：remove 返回到 devm free_irq 之间中断仍可触发 |
| devm 子系统注册 + remove 中手动断电 | ❌ Critical：断电后用户态仍可经子系统访问硬件 |
| 手动注册放 probe 最后 + 手动注销放 remove 最前，其余 devm | ✅ 手动部分整体在最外层 |
| 两个 devm 资源之间需要自定义清理 | 用 `devm_add_action_or_reset()` 插在正确位置 |

```c
/* devm action 的位置决定释放顺序 */
INIT_WORK(&priv->work, foo_work_fn);
ret = devm_add_action_or_reset(dev, foo_cancel_work, &priv->work);
if (ret)
	return ret;
ret = devm_request_irq(dev, irq, foo_irq, 0, dev_name(dev), priv);
/* 释放顺序：free_irq → cancel_work_sync（中断不会在 cancel 后重排） */
```

**审查识别**：列出 remove 中每个手动操作，问"此刻还有哪些 devm 资源活着、它们的回调会不会用到我刚释放/关闭的东西"。完整规则见 elinux-driver-dev `driver-model-and-devm.md` 4.2。

## 4. -EPROBE_DEFER 被吞

```c
/* 错误：defer 被改成 ENODEV，设备永远不再重试 */
priv->clk = devm_clk_get(dev, NULL);
if (IS_ERR(priv->clk))
	return -ENODEV;

/* 错误：defer 时打印错误日志（日志风暴 + 误导） */
if (IS_ERR(priv->clk)) {
	dev_err(dev, "no clock\n");
	return PTR_ERR(priv->clk);
}

/* 正确 */
return dev_err_probe(dev, PTR_ERR(priv->clk), "failed to get clk\n");
```

**审查识别**：所有资源获取的错误分支，错误码是否原样传播；`dev_err_probe` 之外的 probe 错误打印是否排除了 defer。依赖接口清单见 `driver-model-and-devm.md` 3.1。

## 5. double free 与误释放

| 形态 | 触发 |
|---|---|
| 手动 kfree 后又走 devm 释放 | devm 内存被 kfree |
| 错误路径释放了**尚未获取**的资源 | 获取失败后 goto 跳到释放该资源的标签 |
| 释放后置空缺失，后续路径再释放 | remove 与 error 路径共用清理函数时 |
| `kfree(ERR_PTR)` | 错误检查用了 NULL 判断（第 2 节）后继续走释放 |

**审查识别**：对每个 kfree/free_irq/clk_disable 等，确认执行到该点时资源一定已成功获取；清理函数被多处调用时核对幂等性（释放后置 NULL/标志）。

## 6. 成功路径泄漏

| 资源 | 释放接口 | 常见漏点 |
|---|---|---|
| `of_parse_phandle`/`of_find_node_*` 返回的 node | `of_node_put()` | 成功分支提前 return |
| `request_firmware` | `release_firmware()` | 解析失败的分支 |
| `alloc_page`/`kmalloc` 临时缓冲 | `__free_page`/`kfree` | 只在错误路径释放，成功路径忘 |
| `get_device`/`kref_get`/`pm_runtime_get` | 对应 put | 成功路径的引用未放下 |
| `of_node` 遍历 `for_each_child_of_node` | 循环 break 时 `of_node_put(child)` | break 路径 |

**审查识别**：diff 中每个"获取"调用，追踪**所有**出口（含成功 return）是否配对释放。

## 7. runtime PM 错误路径

```c
ret = pm_runtime_resume_and_get(dev);
if (ret)
	return ret;		/* 失败时引用未增加，不需要 put */

ret = foo_do_xfer(priv);
pm_runtime_mark_last_busy(dev);
pm_runtime_put_autosuspend(dev);	/* 成功失败都要 put */
return ret;
```

| 错误 | 后果 |
|---|---|
| `pm_runtime_get_sync` 失败后不 put | 旧接口失败也增加引用 → 引用泄漏（改用 resume_and_get） |
| 错误分支漏 put | 设备永远 active，功耗问题 |
| 寄存器访问路径无 PM 引用 | 访问已断电设备 → 总线 hang/oops |

**审查识别**：每个 `pm_runtime_*get*` 与 put 配对；每条硬件访问路径确认处于引用保护内。详见 elinux-driver-dev `power-management.md`。

## 8. 注册后失败的回滚

probe 中**注册类操作之后**还有可能失败的步骤时，注册本身必须回滚：

```c
ret = devm_iio_device_register(dev, indio_dev);
if (ret)
	return ret;
ret = foo_extra_setup(priv);	/* 注册后还能失败？ */
if (ret)
	return ret;		/* devm 会注销，但用户态已可能访问到半初始化设备 */
```

**正确做法**：注册永远是最后一步（SKILL 原则）；注册后的失败步骤要么移到注册前，要么该设备设计为"注册即完全就绪"。审查中看到"注册后还有 goto 错误路径"即 Major 起步。

## 9. "错误修复"识别（W1 修复审查专用）

对照 elinux-bug-analysis `bug-pattern-library.md` 的"错误修复"列，常见：

| 补丁中出现 | 实质 |
|---|---|
| 中断处理函数加 `if (!ptr) return IRQ_HANDLED` | 掩盖初始化顺序问题 |
| 竞态处加 `msleep(10)` | 掩盖竞态，换个时序就复发 |
| 报错处加 `if (ret == -X) ret = 0` | 吞错误 |
| 关 lockdep/KASAN 的配置改动 | 消除告警而非修复 |
| `clk_ignore_unused`、`insmod -f` | 绕过问题 |

命中即 Major 以上，结论中引用 bug-pattern-library 对应条目，要求按"正确修复"重做。