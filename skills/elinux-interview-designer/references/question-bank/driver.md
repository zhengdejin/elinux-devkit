# 题库：驱动开发（driver）

## DR1 驱动骨架与匹配（L1，初级必考）

**题面**：DTS 里有一个 `compatible = "vendor,foo101"` 的 I2C 设备节点。写一个最简驱动让它 probe 起来，需要哪些部件？内核怎么把它们关联起来？

| 级 | 追问 | 期望方向 |
|---|---|---|
| L1 | of_match_table、i2c_driver、probe 各做什么？ | 匹配表→总线匹配→调用 probe |
| L2 | MODULE_DEVICE_TABLE 有什么用？不写会怎样？ | 模块自动加载别名；DT 匹配仍可 probe 但 udev 不自动加载 |
| L3 | 为什么还要 spi_device_id/i2c_device_id 表？ | 非 DT 实例化、SPI 无 id 表告警 |

**答案要点**：compatible 匹配优先；probe 进程上下文可睡眠；id 表与 of 表并存的理由。
**评分**：1=能列部件；2=讲清匹配流程；3=自动加载机制 + 能解释 id 表存在理由（L3 部分）；4=讨论匹配优先级与多实例。
**危险信号**："probe 在中断上下文执行"。

## DR2 devm 释放顺序（L2，中级必考）

**题面**：probe 中依次：devm_kzalloc(priv) → devm_regulator_get + enable → devm_request_irq → 子系统注册（devm）。remove 回调里需要做什么？如果 regulator 是手动 enable 的，remove 中应该在什么时机 disable？说明理由。

| 级 | 追问 | 期望方向 |
|---|---|---|
| L1 | devm 资源什么时候释放？什么顺序？ | probe 失败/remove 返回后；LIFO |
| L2 | 手动 disable regulator 时 devm 中断还活着吗？ | remove 先于 devm 释放；中断仍可触发并访问已断电硬件 |
| L3 | 怎么改才正确？ | 全 devm + action 插入正确位置；或手动部分整体最外层 |

**答案要点**：全 devm 时 remove 可为空；混用陷阱在于 remove 与 devm 释放的时间差；devm_add_action_or_reset 的位置决定顺序。
**评分**：1=知道 LIFO；2=识别混用危险；3=给出正确改法；4=画出获取/释放顺序图并论证每条错误路径。
**危险信号**："devm 分配的中断在 remove 开头就释放了"。

## DR3 子系统选型（L2，中级）

**题面**：一颗 I2C 温度传感器，要给用户态提供温度读数，还要在超温时通知温控框架。三种方案：hwmon、IIO、自建 misc 字符设备。选哪个，为什么？

| 级 | 追问 | 期望方向 |
|---|---|---|
| L1 | 各子系统提供什么？ | hwmon 温度监控+thermal 联动；IIO 通用模拟量；misc 裸接口 |
| L2 | 参与温控需要什么？ | hwmon 注册 thermal zone 联动；用户态工具链（sensors） |
| L3 | 用户坚持自建字符设备的代价？ | 失去工具链/主线不接受；生命周期自己管；说明后照做 |

**答案要点**：温度监控+温控 → hwmon（+thermal）；纯采集/缓冲触发 → IIO；选型理由写进设计说明。
**评分**：1=知道子系统名；2=选型正确有理由；3=thermal 联动 + 能说出自建字符设备代价（L3 部分）；4=讨论 ABI 稳定性与主线接受度。
**危险信号**："字符设备最灵活所以默认选它"。

## DR4 设备解绑与 fd 生命周期（L3，高级必考）

**题面**：用户态打开你的字符设备后一直持有 fd。此时执行 `echo <dev> > unbind`。你的驱动如何保证不崩溃？remove 之后用户态再 ioctl 会怎样？

| 级 | 追问 | 期望方向 |
|---|---|---|
| L1 | .owner = THIS_MODULE 能防住 unbind 吗？ | 只防 rmmod，不防 sysfs unbind |
| L2 | fops 访问的 priv 能用 devm 分配吗？ | 不能；解绑即释放→UAF；引用计数管理 |
| L3 | 完整方案？dead 标志为什么必须和硬件访问同一把锁？ | device release 释放；cdev_device_del；判断-使用竞态 |

**答案要点**：内嵌 device + release 释放（裸 kref 有在途 open 竞态）；dead 标志同锁；阻塞 read/poll 要唤醒；mmap 另计引用。
**评分**：1=知道 owner 作用；2=识别 devm UAF；3=给出引用计数+dead 方案；4=指出在途 open 竞态、mmap 生命周期、唤醒阻塞者。
**危险信号**："ioctl 里加 if (!priv) return 就安全了"。