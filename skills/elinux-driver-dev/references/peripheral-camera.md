# Camera（MIPI CSI 摄像头）驱动开发参考

> 本文件由 elinux-driver-dev skill 按需读取。时序数值均为占位值，必须按 datasheet 修改。
> 适用：V4L2 subdev 架构、sensor + host（ISP/CSI receiver）两段式驱动。

## 1. 架构与切入点

```
userspace(V4L2) ──► video node (host driver, e.g. dw-mipi-csi2 / rkcif / sun6i-csi)
                          │ media controller graph
                   ┌──────┴──────┐
                sensor subdev   其他 subdev（ focuser / EEPROM / MIPI 加解串器）
```

| 要做的事 | 代码位置 | 内核 API |
|---|---|---|
| sensor 寄存器配置 | `drivers/media/i2c/<vendor>/<sensor>.c` | regmap SCL/SDA over i2c |
| 分辨率/帧率切换 | sensor driver 的 `set_fmt` + `link_freq` | v4l2_ctrl `link_freq`、`pixel_rate` |
| 上下电 | sensor driver `s_power` + runtime PM | `v4l2_ctrl` `power`，或 runtime PM |
| 数据通路 | host driver + DT `port` 节点 | media controller + `v4l2_fwnode_endpoint_parse` |
| 用户态取流 | V4L2 `VIDIOC_*` | `v4l2-ctl`、`media-ctl` |

**sensor 驱动最小要点：** `probe` 中 `v4l2_i2c_subdev_init` → `pm_runtime_set_active` → `v4l2_ctrl_handler_init` → 注册 link_freq / pixel_rate / exposure / gain 等 ctrl → `v4l2_async_register_subdev`。exposure 与 frame_length 必须互相约束（V4L2_CTRL_FLAG_...）。

## 2. 设备树

```dts
&i2c3 {
    sensor@36 {                           /* 7bit 地址，按实际 */
        compatible = "sony,imx219";        /* 主线已支持的 sensor 尽量用主线驱动 */
        reg = <0x36>;
        clocks = <&clk_cam_24m>;          /* MCLK 由 SoC 提供时 */
        clock-names = "xclk";
        vddio-supply = <&ldo4>;           /* 顺序：vddio → avdd → dvdd，按 datasheet */
        avdd-supply = <&ldo5>;
        dvdd-supply = <&ldo6>;
        reset-gpios = <&gpio1 10 GPIO_ACTIVE_LOW>;
        powerdown-gpios = <&gpio1 11 GPIO_ACTIVE_LOW>;
        port {
            sensor_out: endpoint {
                remote-endpoint = <&csi_in>;
                link-frequencies = /bits/ 64 <456000000>;
                data-lanes = <1 2>;       /* lane 映射必须与硬件一致 */
                clock-lanes = <0>;
                clock-noncontinuous;
            };
        };
    };
};
```

**要点：**
- `link-frequencies` 单位 Hz，64 位必须 `/bits/ 64`。像素时钟 `pixel_rate = link_freq × 2 × lanes / bits_per_pixel`（MIPI CSI-2 每周期每 lane 1 bit，DDR 所以 ×2）。
- `data-lanes` 是**逻辑 lane 编号**列表，lane 极性/物理映射由 sensor 驱动和 hardware 决定。
- `clock-noncontinuous`：sensor 进入低功耗时 D-PHY clock lane 进入 LP-11；**host 侧若不支持非连续时钟，取流会断**。

## 3. 寄存器表与模式切换

sensor 驱动通常有一组 `struct <sensor>_mode`：

```c
static const struct imx219_mode supported_modes[] = {
    {
        .width = 1920, .height = 1080,
        .max_fps = 30,
        .code = MEDIA_BUS_FMT_SRGGB10_1X10,
        .regs = mode_1920x1080_30fps_regs,   /* 地址/值对数组 */
        .link_freq_idx = 0,
        .vts_def = 0x0470,                   /* 帧长，用于 exposure 上限 */
    },
    /* TODO(DEVICE-SPECIFIC): 补齐其他模式 */
};

static const struct imx219_reg mode_1920x1080_regs[] = {
    {0x0100, 0x00},   /* standby */
    {0x0112, 0x0A},   /* 10-bit raw */
    /* ... 按 datasheet */
    {IMX219_REG_TERM, 0},
};
```

**切换模式的顺序：** 停流（`0x0100=0`）→ 写模式表 → 写 exposure/gain → 等待 ≥ 1 帧 → 开流（`0x0100=1`）。开流后 1 帧内读回的曝光值可能是旧值，**不要用第 1 帧判断曝光是否生效**。

## 4. 常见坑

| 症状 | 原因 | 解决 |
|---|---|---|
| probe 成功但 `media-ctl -p` 看不到 sensor | async subdev 没被 host 的 notifier 匹配；DT `port`/`endpoint` 缺失或 `remote-endpoint` 指错 | `media-ctl -p` 看拓扑；检查 endpoint 节点 |
| 取流 timeout / `select()` 永远超时 | data-lane 数量、polarity 与 sensor 不一致；或 sensor 没有 XCLK | 示波器量 MCLK；`v4l2-ctl --get-subdev-fmt` 核对；先把 lane 数降到 1 排除 |
| 画面撕裂 / 绿色偏色 / 花屏 | bpp 与 `MEDIA_BUS_FMT` 不一致；或 MIPI 时序不满足 `setup/hold` | 先用 sensor 自带 test pattern（寄存器开）排除 ISP 侧问题 |
| 第一帧偏暗 / 曝光异常 | 开流后曝光寄存器写入晚于帧开始 | 开流后等 2-3 帧再采集；或使用 sensor 的 group hold |
| 帧率不对 / 比预期慢 | `vts` 太大（帧长）或 link_freq 不匹配 | 按 datasheet 公式核对 `vts × htstim = fps` |
| suspend 后恢复黑屏 | runtime PM 关闭后寄存器全部丢失，resume 没有重新下发寄存器表 | runtime PM resume 回调中重发全部寄存器表（或 `__v4l2_ctrl_hw_update`）|
| 间歇性 CRC 错误 / 偶发坏帧 | 高速差分走线过长、连接器接触不良、D-PHY 没按 100Ω 巬异分阻抗 | 硬件：缩短走线、检查差分阻抗；软件：先降 fps 排除 |
| `-EPROBE_DEFER` 循环 | regulator / clk / GPIO provider 未就绪 | 正常现象，等 provider 就位即可；持续 defer 查 provider |
| I2C 写入偶发 NACK | sensor 未上电 / 正在复位中；MCLK 未提供 | 保证上电→复位→I2C 的时序间隔；I2C 读 ID 验证链路 |

## 5. 调试命令

```bash
media-ctl -p -d /dev/media0                 # 拓扑
v4l2-ctl -d /dev/video0 --get-fmt-video     # 当前格式
v4l2-ctl -d /dev/video0 --stream-mmap --stream-count=30 --stream-to=/tmp/t.yuv
v4l2-ctl -d /dev/v4l-subdevX --get-subdev-fmt pad=0
v4l2-ctl --list-ctrls -d /dev/v4l-subdevX   # exposure / gain / link_freq
```

## 6. 评审 checklist（camera 专项）

- [ ] `link_freq` / `pixel_rate` / `vts` 与模式表一致，fps 计算正确
- [ ] 上下电顺序与 datasheet 一致；reset 脉宽满足；MCLK 在 I2C 访问前稳定
- [ ] runtime PM resume 后寄存器全部重发
- [ ] 异步注册的 `struct v4l2_async_subdev` 与 DT 匓配
- [ ] `set_fmt` 改分辨率时重写 vts 并把 exposure 上限联动
- [ ] `s_stream` 停流时先关 sensor 流再关 ISP/host，避免残帧
