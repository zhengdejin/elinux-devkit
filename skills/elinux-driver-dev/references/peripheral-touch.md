# Touch（触摸屏）驱动开发参考

> 本文件由 elinux-driver-dev skill 按需读取。寄存器地址/时序均为占位值，必须按 datasheet 修改。
> 适用：I2C 电容触摸屏（Goodix GT9xx、FocalTech、ILITEK、Synaptics、Hynitron 等）。电阻屏只是采样方式不同，input 子系统侧完全一致。

## 1. 架构与切入点

触摸屏归属 **input 子系统**。主线 `drivers/input/touchscreen/` 已覆盖主流芯片，**优先复用主线驱动 + DT 匹配**，只有原厂私有协议或需要特殊手势时才自写。

| 要做的事 | 代码位置 | API |
|---|---|---|
| 注册 input 设备 | `probe` | `devm_input_allocate_device` + `input_register_device` |
| 解析 `touchscreen-*` 属性 | `probe` | `touchscreen_parse_properties` |
| 多点触控槽位（Type-B） | `probe` | `input_mt_init_slots` |
| 上报坐标 | 线程化 IRQ | `input_mt_slot` → `input_mt_report_slot_state` → `input_mt_sync_frame` |
| 复位 / 中断脚 | `probe` / PM | `gpiod_set_value_cansleep`、`gpiod_to_irq` |
| 固件升级 | 可选 | `request_firmware` + 厂商协议 |

## 2. 设备树

```dts
&i2c2 {
    touchscreen@14 {
        compatible = "goodix,gt911";
        reg = <0x14>;
        interrupt-parent = <&gpio1>;
        interrupts = <14 IRQ_TYPE_EDGE_FALLING>;
        irq-gpios = <&gpio1 14 GPIO_ACTIVE_HIGH>;
        reset-gpios = <&gpio1 15 GPIO_ACTIVE_LOW>;
        touchscreen-size-x = <800>;
        touchscreen-size-y = <480>;
        /* 按结构装配方向选配，不要凭感觉写 */
        touchscreen-inverted-x;
        touchscreen-swapped-x-y;
    };
};
```

- `touchscreen-size-x/y` **必须写**，填触摸屏有效区（AA）尺寸，不是显示分辨率。
- `irq-gpios` 与 `interrupts` 指向同一引脚：前者供驱动读 INT 电平 / 做复位时序，后者注册中断。
- 翻转 / 交换属性由 `touchscreen_parse_properties()` 统一解析；自写驱动也必须调用它，不要自己算坐标变换。

## 3. 驱动骨架

```c
static irqreturn_t gt911_irq_thread(int irq, void *dev_id)
{
    struct gt911_data *dd = dev_id;
    u8 buf[GT911_CONTACT_SIZE * (GT911_MAX_CONTACTS + 1)];
    int ret, i, touches;

    ret = regmap_raw_read(dd->regmap, GT911_READ_COOR_ADDR, buf, sizeof(buf));
    if (ret) {
        dev_err(dd->dev, "read coord failed: %d\n", ret);
        return IRQ_HANDLED;
    }

    touches = buf[0] & 0x0f;
    if (touches > GT911_MAX_CONTACTS)
        touches = GT911_MAX_CONTACTS;

    for (i = 0; i < touches; i++) {
        u8 *p = &buf[GT911_CONTACT_SIZE * (i + 1)];
        int x = (p[1] | (p[2] << 8)) & 0x0fff;
        int y = (p[3] | (p[4] << 8)) & 0x0fff;
        int slot = p[0] & 0x0f;

        input_mt_slot(dd->input, slot);
        input_mt_report_slot_state(dd->input, MT_TOOL_FINGER, true);
        input_report_abs(dd->input, ABS_MT_POSITION_X, x);
        input_report_abs(dd->input, ABS_MT_POSITION_Y, y);
    }
    input_mt_sync_frame(dd->input);
    input_sync(dd->input);
    return IRQ_HANDLED;
}

static int gt911_probe(struct i2c_client *client)
{
    struct gt911_data *dd;
    struct input_dev *input;
    int ret;

    dd = devm_kzalloc(&client->dev, sizeof(*dd), GFP_KERNEL);
    if (!dd)
        return -ENOMEM;

    dd->dev = &client->dev;
    dd->reset = devm_gpiod_get_optional(&client->dev, "reset", GPIOD_OUT_HIGH);
    if (IS_ERR(dd->reset))
        return dev_err_probe(&client->dev, PTR_ERR(dd->reset), "no reset gpio\n");

    input = devm_input_allocate_device(&client->dev);
    if (!input)
        return -ENOMEM;

    dd->input = input;
    input->name = "Goodix GT911";
    input->id.bustype = BUS_I2C;

    /* 先解析属性，再按解析结果设轴范围——顺序不能反 */
    touchscreen_parse_properties(&client->dev, true, &dd->prop);
    input_set_capability(input, EV_ABS, ABS_MT_POSITION_X);
    input_set_capability(input, EV_ABS, ABS_MT_POSITION_Y);
    input_set_abs_params(input, ABS_MT_POSITION_X, 0, dd->prop.max_x, 0, 0);
    input_set_abs_params(input, ABS_MT_POSITION_Y, 0, dd->prop.max_y, 0, 0);

    ret = input_mt_init_slots(input, GT911_MAX_CONTACTS,
                              INPUT_MT_DIRECT | INPUT_MT_DROP_UNUSED);
    if (ret)
        return ret;

    ret = devm_request_threaded_irq(&client->dev, client->irq, NULL,
                                    gt911_irq_thread,
                                    IRQF_ONESHOT | IRQF_TRIGGER_FALLING,
                                    "gt911", dd);
    if (ret)
        return dev_err_probe(&client->dev, ret, "request irq failed\n");

    return input_register_device(input);
}
```

**关键点：**
- I2C 读坐标必须在**线程化中断**里做（可睡眠），不能放在 hardirq。
- Type-B 协议：先 `input_mt_slot()` 选槽，再报该槽状态；每帧结束 `input_mt_sync_frame()`，否则抬起事件会丢。
- 主线 Goodix 驱动已含配置校验与固件升级，直接用，不要再造一份。

## 4. 常见坑

| 症状 | 原因 | 解决 |
|---|---|---|
| 完全没有中断 | INT 极性反（高有效 vs 低有效）；或复位后未等芯片就绪就读 | 示波器量 INT 脚；`/proc/interrupts` 看计数是否随触摸增加 |
| 点击位置转了 90° | 漏写 `touchscreen-swapped-x-y` | `evtest` 看原始坐标，按装配方向补属性 |
| 坐标边缘截断 / 到不了边 | `touchscreen-size-x/y` 填的是显示分辨率而非 AA 区 | 按触摸屏规格书改 |
| 双击识别成单击 | EDGE 触发下两次触摸挨得太近，中断被合并 | 改 `IRQ_TYPE_LEVEL_LOW`，读完坐标后显式清中断 |
| 有鬼点 / 抬起后仍有点 | 读失败时直接 return，没有上报 release | 读失败也要走 `input_mt_sync_frame()` 让内核释放所有槽 |
| 偶发 I2C NACK | 复位到首次访问间隔不足 | 复位释放后 `fsleep()` ≥ datasheet 要求（典型 50ms）再读 |
| suspend 后触摸失效 | suspend 时关了电，resume 只开电没复位 / 重发配置 | resume 路径重走复位 + 配置下发 |
| 与 PMIC 引脚冲突 | INT/reset 复用了 PMIC 的 OTP 脚 | 硬件评审；软件用 `gpioinfo` 确认引脚未被占用 |

## 5. 调试命令

```bash
i2cdetect -y 2                                 # 地址是否出现
cat /proc/interrupts | grep -i gt911           # 中断计数是否随触摸增长
evtest /dev/input/eventX                       # 实时打印原始事件
libinput list-devices / libinput debug-events  # 桌面环境侧坐标是否正确
dmesg | grep -i -E "touch|gt911"
```

## 6. 评审 checklist（touch 专项）

- [ ] `touchscreen-size-x/y`、`swapped`/`inverted` 与结构装配方向一致
- [ ] 线程化 IRQ + `IRQF_ONESHOT`；I2C 不在 hardirq 访问
- [ ] Type-B slot 协议完整：按下 / 移动 / 抬起都报，帧尾 `input_mt_sync_frame`
- [ ] 复位时序满足 datasheet；INT 极性与 DT 一致
- [ ] suspend/resume 成对处理中断与电源，resume 重发配置
- [ ] 固件升级有版本比对与失败回滚
