# 题库：编码（coding）

> 编码题给候选人看代码片段，要求找 bug / 写片段 / 论证。题面中的代码即候选人可见材料。

## CD1 位操作与寄存器（L1，初级）

**题面**：把寄存器 REG_CTRL 的 bit[7:4] 字段设为 0x5，其他位保持不变。写出代码（可用内核宏）。

| 级 | 追问 | 期望方向 |
|---|---|---|
| L1 | 读改写三步？ | readl → 清字段 → 置值 → writel |
| L2 | 用 GENMASK/FIELD_PREP 怎么写？ | `val = (val & ~GENMASK(7,4)) | FIELD_PREP(GENMASK(7,4), 0x5)` |
| L3 | 并发读改写安全吗？`__iomem` 能用 memcpy 吗？ | 需锁保护读改写；只能用 readl/writel 族 |

**答案要点**：FIELD_GET/FIELD_PREP 配对；魔法数字用宏；volatile 不用于共享数据。
**评分**：1=手写掩码正确；2=内核宏正确；3=并发与访问约束；4=讨论位域宏的可读性规范与 sparse 注解。
**危险信号**：`*(volatile u32 *)addr = ...` 直接解引用。

## CD2 错误路径找 bug（L2，中级必考）

**题面**：找出以下 probe 片段的所有问题：

```c
priv->clk = devm_clk_get(dev, NULL);
if (!priv->clk)
	return -ENOMEM;
ret = clk_prepare_enable(priv->clk);
if (ret)
	return ret;
priv->irq = platform_get_irq(pdev, 0);
if (priv->irq < 0)
	return priv->irq;
ret = devm_request_irq(dev, priv->irq, foo_irq, 0, "foo", priv);
if (ret)
	goto err_irq;
return 0;
err_irq:
	free_irq(priv->irq, priv);
	return ret;
```

| 级 | 追问 | 期望方向 |
|---|---|---|
| L1 | clk 检查错在哪？ | ERR_PTR 用 IS_ERR；NULL 检查不命中 |
| L2 | 还有哪些？ | clk enable 泄漏（失败路径无 disable）；err_irq 释放未成功注册的 irq；defer 被打印/改写风险 |
| L3 | 全部 devm 化怎么改？ | clk 用 devm_clk_get_enabled 或 action；irq 已 devm 不需手动 free；标签多余 |

**答案要点**：IS_ERR/PTR_ERR；dev_err_probe；每条错误路径只释放已获取资源；devm 一致性。
**评分**：1=找出 1 处；2=找出 ≥3 处；3=给出正确重构；4=逐路径论证+检查清单习惯。
**危险信号**："err_irq 标签放着保险"。

## CD3 原子上下文找 bug（L2，中级）

**题面**：找出以下代码的问题并重构：

```c
static irqreturn_t foo_irq(int irq, void *data)
{
	struct foo_priv *priv = data;
	u32 val;

	mutex_lock(&priv->lock);
	priv->buf = kmalloc(128, GFP_KERNEL);
	regmap_read(priv->regmap, REG_DATA, &val);	/* I2C regmap */
	mutex_unlock(&priv->lock);
	return IRQ_HANDLED;
}
```

| 级 | 追问 | 期望方向 |
|---|---|---|
| L1 | 几处会睡眠？ | mutex、GFP_KERNEL、I2C regmap |
| L2 | 怎么重构？ | 线程化中断：硬中断清源返回 WAKE_THREAD，线程里做这些 |
| L3 | ONESHOT 与共享中断？ | 电平中断必须 ONESHOT；共享时硬中断判断 IRQ_NONE |

**答案要点**：执行模型错误不是换 API 能修；线程化中断完整写法。
**评分**：1=找出一处；2=三处全中；3=重构正确；4=讨论锁降级（线程化后 mutex 合法）与优先级。
**危险信号**："mutex 换 spinlock 就行"（I2C 仍睡眠）。

## CD4 生命周期审查（L3，高级）

**题面**：审查以下设计并论证安全性：misc 设备的 priv 用 devm_kzalloc 分配；fops.open 保存 priv 指针；remove 中 misc_deregister 后 devm 自动释放 priv。用户态持有 fd 时 unbind，会发生什么？给出修复。

| 级 | 追问 | 期望方向 |
|---|---|---|
| L1 | 时序问题在哪？ | fd 仍可用，priv 已释放→UAF |
| L2 | .owner 能防吗？ | 只防 rmmod 不防 unbind |
| L3 | 修复方案？ | 非 devm + device release 引用计数；dead 同锁；阻塞者唤醒 |

**答案要点**：完整生命周期设计；misc 框架无驱动可控的 release 回调，需改用 cdev + 内嵌 device（或等效延迟释放方案）；裸 kref 的在途 open 竞态（加分点）。
**评分**：1=看出 UAF；2=owner 局限；3=引用计数+dead 方案；4=在途 open/mmap/阻塞 read 全覆盖。
**危险信号**："misc_deregister 会等 fd 关闭"。