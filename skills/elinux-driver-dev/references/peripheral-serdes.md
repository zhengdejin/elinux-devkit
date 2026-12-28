# 加解串器（SerDes）驱动开发参考

> 本文件由 elinux-driver-dev skill 按需读取。寄存器地址、链路参数均为占位值，必须按 datasheet 修改。
> 适用：FPD-Link III/IV（TI DS90UB9xx）、GMSL1/GMSL2/GMSL3（ADI/Maxim MAX9296/MAX96724 等）、MIPI CSI-2 / LVDS / eDP 加解串。典型场景：车载摄像头、车载显示屏、工业相机长距离传输。

## 1. 架构与切入点

```
[sensor] ──MIPI/LVDS──► [serializer] ══ coax / STP ══► [deserializer] ──MIPI/LVDS──► [SoC CSI/DSI host]
                                                      │
                                          I2C 透传 / GPIO / INT / 背向控制通道
```

| 要做的事 | 代码位置 | API |
|---|---|---|
| 链路锁定检测 | deserializer driver | `regmap_read_poll_timeout` 或 lock IRQ |
| 远端 I2C 透传（alias 映射） | deserializer + `i2c-atr` | `i2c_atr_new` / `i2c-atr` DT 子节点 |
| GPIO / INT 透传 | deserializer gpio controller | `gpio_chip` + `regmap` |
| 视频通路 | media controller bridge/subdev | `v4l2_subdev` + `media_entity` |
| 控制/配置通道 | serializer driver | regmap over I2C |

**原则：** SerDes 是**传输管道**，不是终端设备。驱动把它建模成 media controller 中的 bridge，让 SoC 把远端 sensor 当本地 I2C 设备访问。

## 2. 设备树

主线（5.18+）在 `drivers/media/i2c/` 下已有 `ds90ub9x0`（TI）与 `max9296` 系列（ADI/Maxim），用 `i2c-atr` 子系统做地址映射：

```dts
&i2c0 {
    deserializer@30 {
        compatible = "ti,ds90ub960";
        reg = <0x30>;
        reset-gpios = <&gpio3 10 GPIO_ACTIVE_LOW>;
        clocks = <&clk_25m>, <&clk_25m>;
        clock-names = "refclk0", "refclk1";

        ports {
            #address-cells = <1>;
            #size-cells = <0>;
            port@0 { reg = <0>; ub960_in0: endpoint { remote-endpoint = <&sensor_out>; }; };
            port@2 { reg = <2>; ub960_out:  endpoint { remote-endpoint = <&csi_in>;   }; };
        };

        i2c-atr {
            #address-cells = <1>;
            #size-cells = <0>;
            i2c@0 {                       /* 每条 link 一个虚拟 I2C 适配器 */
                reg = <0>;
                #address-cells = <1>;
                #size-cells = <0>;
                sensor@36 {                /* 远端 sensor 的本地地址 */
                    compatible = "sony,imx219";
                    reg = <0x36>;
                    port { endpoint { remote-endpoint = <&serializer_out>; }; };
                };
            };
        };
    };
};
```

- `i2c-atr` 会自动把远端地址重映射到本地空闲地址，老内核（< 6.3）没有 `i2c-atr`，要靠厂商驱动手写 alias 表。
- 车载项目**多数仍依赖原厂 BSP 的 SerDes 驱动**（GMSL 尤甚），主线覆盖不全；主线驱动能满足就不要引入 vendor 树。
- 同一条 coax 同时供电（PoC）时，供电由独立 PD 控制，驱动里不要假设上电即链路可用。

## 3. 驱动要点

```c
/* 链路锁定：poll 锁定位，超时按 datasheet（典型 100ms） */
static int ub960_wait_lock(struct ub960_data *priv, unsigned int link)
{
    unsigned int val;

    return regmap_read_poll_timeout(priv->regmap, UB960_REG_FPD3_STS, val,
                                    val & UB960_STS_LOCK(link),
                                    1000, 100 * 1000);
}

/* 老内核无 i2c-atr 时手动配置 alias：远端 0x2d → 本地 0x5a */
static int ub960_set_alias(struct ub960_data *priv, unsigned int link,
                           u8 remote, u8 alias)
{
    /* deserializer 侧 alias 寄存器 + serializer 侧 SLAVE_ID/ALIAS 寄存器都要写 */
    return regmap_write(priv->regmap, UB960_REG_SLAVE_ALIAS(link),
                        (remote << 8) | alias);
}
```

**关键概念：**
- **alias 映射**：远端设备地址必须重映射到本地总线空闲地址；deserializer 和 serializer 两侧都要配，缺一侧就透传失败。
- **Back-channel**：反向控制通道，速率 2.5–50 Mbps；I2C 透传走的就是它。
- **GPIO / INT 透传**：远端中断经控制通道传回，由 deserializer 的 gpio controller 暴露给 SoC；sensor 的 IRQ 实际走的是这条路径。
- **虚拟通道（VC）**：GMSL2 / FPD-IV 一条链路可承载多路视频，CSI-2 用 VC 区分，DT 里必须正确对应。

## 4. 常见坑

| 症状 | 原因 | 解决 |
|---|---|---|
| 链路一直不锁定 | 远端未上电（PoC 电流不足）、refclk 未提供、coax 未接好 | 先量 coax 供电与 25MHz refclk；再查 `dmesg` 锁定超时 |
| 锁定了但 CSI 无数据 | lane 映射 / VC 号不匹配；serializer 视频格式未配 | 逐级排查：先 serializer test pattern，再 deserializer 直通 |
| 访问远端 sensor I2C 超时 | alias 只配了一侧；serializer 的 I2C passthrough 未开 | 两侧都配 alias；用 `i2cdetect` 在虚拟适配器上扫 |
| 偶发链路断开重连 | 线缆过长 / 阻抗不匹配 / PoC 压降 | 硬件：换线、加中继；软件：降低链路速率 |
| 热插拔无感知 | 没处理 lock IRQ，只在 probe 时查一次 | 注册 lock 中断，中断里重新探测远端 |
| 多摄像头串干扰 | 两路 coax 串扰；或 VC 配置冲突 | 硬件屏蔽；软件逐路独立 VC |
| suspend 后链路失效 | deserializer 断电后未重新初始化 | resume 重走 reset + 寄存器表 + 锁定检测 |
| 帧率 / 分辨率与直连 sensor 不一致 | SerDes 内部有 crop / 像素格式转换，没有关掉 | 核对 serializer 的 video mode 寄存器 |

## 5. 调试命令

```bash
i2cdetect -y <atr-bus>                   # 虚拟适配器上能否看到远端 sensor
media-ctl -p -d /dev/media0              # SerDes 是否出现在拓扑里
dmesg | grep -i -E "ub960|max9296|gmsl|fpd"
cat /sys/kernel/debug/regmap/<deser>/registers   # 寄存器 dump
```

硬件辅助：示波器 / 逻辑分析仪量 coax 上的差分信号、SYNC、refclk；PoC 电流表。

## 6. 评审 checklist（SerDes 专项）

- [ ] 链路锁定有超时与重试，不是死等
- [ ] alias 映射两侧都配；`i2c-atr` 与手写 alias 不混用
- [ ] lock IRQ 有处理，支持热插拔
- [ ] VC / lane 映射与 DT 一致
- [ ] resume 重走完整初始化 + 锁定
- [ ] 内部 crop / 格式转换显式配置，不依赖默认值
- [ ] 多路链路的电源与 refclk 预算独立核算
