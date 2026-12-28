# Display（MIPI DSI / LVDS / RGB 并口屏）驱动开发参考

> 本文件由 elinux-driver-dev skill 按需读取。时序数值均为占位值，必须按 panel datasheet 修改。
> 适用：DRM/KMS 框架下的 panel 驱动 + host/bridge（DSI、LVDS、RGB/DPI、eDP）；传统 fbdev 项目同样复用 panel 时序描述。

## 1. 架构与切入点

```
userspace（modetest / Wayland / Qt EGLFS）
        │
   /dev/dri/card0  ──► DRM host driver（rockchip-drm / sun4i-drm / dw-mipi-dsi / etnaviv …）
                              │
                        encoder ──► bridge（可选）──► panel driver（drivers/gpu/drm/panel/）
```

| 要做的事 | 代码位置 | API |
|---|---|---|
| 描述屏参 | panel driver 或 DT `display-timings` | `drm_display_mode` |
| 上下电 | panel `prepare` / `enable` / `disable` / `unprepare` | `drm_panel` |
| DSI 初始化序列 | panel driver | `mipi_dsi_dcs_write`、`mipi_dsi_dcs_nop` |
| 背光 | backlight 驱动 / PWM | `backlight_device`、`pwm` |
| 桥接芯片（TC358775、SN65DSI83、LT8912B） | `drivers/gpu/drm/bridge/` | `drm_bridge` |

**原则：** panel 驱动**只**管屏本身——时序、上下电、初始化命令。格式转换、时钟、物理层归 host / bridge 驱动，不要混在 panel 里。

## 2. 设备树

```dts
&dsi {
    status = "okay";

    panel@0 {
        /* 用主线 panel 驱动名或厂商 panel 驱动名 */
        compatible = "vendor,panel-model";
        reg = <0>;
        vdd-supply = <&ldo3>;
        vddio-supply = <&ldo4>;
        reset-gpios = <&gpio2 5 GPIO_ACTIVE_LOW>;
        backlight = <&backlight>;
        port {
            panel_in: endpoint {
                remote-endpoint = <&dsi_out>;
            };
        };
    };
};

&display-timings {
    /* LVDS / RGB 并口屏必须写完整 timing；DSI 屏一般走 DCS 命令，可省略 */
    timing0: timing {
        clock-frequency = <74250000>;
        hactive = <1280>; hfront-porch = <110>; hback-porch = <220>; hsync-len = <40>;
        vactive = <720>;  vfront-porch = <5>;   vback-porch = <20>;  vsync-len = <5>;
        hsync-active = <0>; vsync-active = <0>;
        de-active = <1>; pixelclk-active = <1>;
    };
};
```

- `clock-frequency` = htotal × vtotal × fps（Hz），算错会直接黑屏或出图偏移。
- `pixelclk-active` / `de-active` 极性错 → 画面偏移、颜色错位，是并口屏最常见的问题。
- DSI panel 的 `dsi,lanes`、`dsi,format` 要与 panel 规格一致；高分屏 lane 数不够就出不了图。

## 3. panel 驱动骨架

```c
static const struct drm_display_mode panel_default_mode = {
    .clock = 74250,
    .hdisplay = 1280, .hsync_start = 1390, .hsync_end = 1430, .htotal = 1650,
    .vdisplay = 720,  .vsync_start = 725,  .vsync_end = 730,  .vtotal = 735,
    .flags = DRM_MODE_FLAG_NVSYNC | DRM_MODE_FLAG_NHSYNC,
};

static int panel_prepare(struct drm_panel *panel)
{
    struct panel_simple *p = to_panel_simple(panel);
    int ret;

    ret = regulator_bulk_enable(ARRAY_SIZE(p->supplies), p->supplies);
    if (ret)
        return ret;

    /* TODO(DEVICE-SPECIFIC): 上电→复位释放→初始化命令之间的间隔 */
    fsleep(10000);
    gpiod_set_value_cansleep(p->reset, 0);
    fsleep(20000);

    if (p->dsi) {
        ret = panel_dsi_init(p->dsi);    /* exit sleep → display on */
        if (ret)
            goto err_supply;
    }
    return 0;

err_supply:
    regulator_bulk_disable(ARRAY_SIZE(p->supplies), p->supplies);
    return ret;
}

static const struct drm_panel_funcs panel_funcs = {
    .prepare   = panel_prepare,
    .enable    = panel_enable,
    .disable   = panel_disable,
    .unprepare = panel_unprepare,
};
```

**DRM 约定顺序：** `prepare`（供电 + 复位 + 初始化命令，可睡眠）→ `enable`（开显示）→ 正常显示 → `disable`（关显示）→ `unprepare`（断电）。
**背光必须在 `enable` 之后打开、`disable` 之前关闭**，否则开机闪白屏。

## 4. 常见坑

| 症状 | 原因 | 解决 |
|---|---|---|
| 黑屏无背光 | backlight 未绑定，或 PWM 极性反 | `cat /sys/class/backlight/*/brightness`；`modetest -s` 排除 panel 侧 |
| 白屏 / 花屏 | DSI 初始化命令顺序错；电源未稳定就发命令 | 逻辑分析仪抓 DSI LP 命令；补电源稳定延时 |
| 图像偏移 / 裁切 | hfp / hbp / hsa 与 panel 不符 | 按 datasheet 重算，`modetest` 逐项试 |
| 颜色反 / 偏色 | `pixelclk-active` / `de-active` 极性错；RGB vs BGR 顺序 | 改 DT 极性；panel 驱动改 DCS pixel format |
| 休眠唤醒后黑屏 | `unprepare` 断电后 resume 只解复位，没重发初始化序列 | resume 重走完整 `prepare` 流程 |
| 开机闪一下白屏 | 背光在 panel 初始化前就亮了 | 延后背光使能到 `enable` 之后；或加 `backlight-power` GPIO |
| 高分 DSI 屏不稳定 | DPHY 速率或 lane 数不足 | 降分辨率排除；提高 `dsi,lanes` 或换更高速率 panel |
| LVDS 画面闪烁 | clock 极性反；VESA / JEIDA 映射选错 | 调 `lvds-mode` 的极性与映射格式 |
| bridge 芯片（SN65DSI83）无输出 | I2C 配置在 DSI 未就绪时下发 | probe 只做检测，配置放到 `pre_enable` |

## 5. 调试命令

```bash
modetest -M rockchip                                   # 列 connector / encoder / crtc
modetest -M rockchip -s <conn>@<crtc>:1280x720@NV12     # 绕过应用直接出图
cat /sys/class/drm/card0-*/status                       # hotplug 状态
cat /sys/class/backlight/*/brightness
cat /sys/kernel/debug/dri/0/summary                     # rockchip：vop / dsi 状态
```

## 6. 评审 checklist（display 专项）

- [ ] 四个 panel 回调成对，断电严格逆序
- [ ] 背光在 `enable` 后开、`disable` 前关
- [ ] 时序与 datasheet 一致；像素时钟 = htotal × vtotal × fps
- [ ] suspend/resume 走完整 `prepare`，不只是解复位
- [ ] DSI 初始化命令有返回值检查，失败路径断电
- [ ] `drm_panel_add()` 在 probe 中调用，`drm_panel_remove()` 在 remove 中成对
- [ ] bridge 芯片配置放在 `pre_enable`，不放在 probe
