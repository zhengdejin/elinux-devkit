# WiFi 驱动开发参考

> 本文件由 elinux-driver-dev skill 按需读取。时序数值均为占位值，必须按模块 datasheet 修改。
> 适用：SDIO / USB / PCIe 接口的 WiFi 模块（Realtek RTL8723/8189/8822、Broadcom BCM43455/4356、NXP iw416/88w8997、TI WL18xx、MediaTek MT7661/MT7921、Qualcomm ath10k/ath11k）。

## 1. 架构与切入点

```
wpa_supplicant / hostapd / iwd
        │ nl80211
   cfg80211 ──► mac80211（SoftMAC）──► 驱动（PCIe / USB / SDIO）
        │                                │
        └──► FullMAC 驱动（brcmfmac / iw416 / wlcore）──► 固件在模块内运行
```

| 要做的事 | 代码位置 | API |
|---|---|---|
| 注册 wiphy | 驱动 probe | `wiphy_new` + `wiphy_register` |
| 扫描 / 连接 / 断开 | mac80211 ops | `ieee80211_ops`（`.scan`、`.auth`、`.assoc`） |
| FullMAC 命令 | vendor driver | cfg80211 ops（`.scan`、`.connect`） |
| 固件加载 | probe | `request_firmware` → `/lib/firmware/<drv>/` |
| 省电 / WOWLAN | PM 回调 | `ieee80211_set_wakeup`、`.set_wakeup` |
| 射频校准 / nvram | firmware 文件 | `nvram.txt`、`clm_blob`、`.txt` 校准 |

**原则：** 优先用**主线驱动**（`brcmfmac`、`rtl8xxxu`、`mt76`、`ath10k`、`iw416` 的 `mvm`），只有主线不覆盖的模块（如 Realtek 私有 SDIO）才用 vendor 树。

## 2. 设备树（SDIO 为例）

```dts
&mmc1 {                                        /* SDIO 控制器 */
    status = "okay";
    bus-width = <4>;
    cap-sd-highspeed;
    cap-power-off-card;
    non-removable;
    keep-power-in-suspend;                     /* suspend 时保持供电，唤醒快 */
    mmc-pwrseq = <&wifi_pwrseq>;
    vmmc-supply = <&ldo4>;
    vqmmc-supply = <&ldo5>;

    wifi@1 {
        compatible = "brcm,bcm43455-firmware"; /* brcmfmac；Realtek 用 "realtek,rtl8723ds" 等 */
        reg = <1>;
        interrupt-parent = <&gpio1>;
        interrupts = <20 IRQ_TYPE_LEVEL_LOW>;
        interrupt-names = "host-wake";
        /* NXP iw416 的 OOB 中断 */
        /* irq-gpios / wakeup-source 视驱动而定 */
    };
};

wifi_pwrseq: wifi-pwrseq {
    compatible = "mmc-pwrseq-simple";
    reset-gpios = <&gpio0 12 GPIO_ACTIVE_LOW>;
    post-power-on-delay-ms = <20>;             /* 上电到复位释放 */
    power-off-delay-us = <10000>;
};
```

- `keep-power-in-suspend` + `wakeup-source` 是 WoWLAN（休眠唤醒）的前提。
- OOB 中断（`host-wake`）比 SDIO in-band 中断省电且延迟低，但需要多一根 GPIO。
- 校准数据（`nvram.txt` / `.clm_blob`）与模块的 RF 板有关，**换板必须换校准文件**。

## 3. 固件加载与 regulatory

```bash
/lib/firmware/brcm/brcmfmac43455-sdio.bin       # 固件
/lib/firmware/brcm/brcmfmac43455-sdio.XXX.txt   # nvram / 校准（按板名）
/lib/firmware/regulatory.db                     # 法规数据库（wireless-regdb）
```

- `regulatory.db` 缺失 → 所有 5GHz 信道禁用，只能连 2.4G。
- 国家码：`iw reg set CN`；DT 可写 `country-code`（部分驱动支持）。
- 天线数量、TX power 表来自 nvram / 校准文件，软件不要硬编码。

## 4. 常见坑

| 症状 | 原因 | 解决 |
|---|---|---|
| 模块枚举失败 / `mmc1: error -110` | pwrseq 没起作用；`post-power-on-delay-ms` 太短；vqmmc 电压不对 | 示波器量 WL_REG_ON；按 datasheet 加大延时 |
| 固件加载失败 | 路径 / 文件名不对；缺 nvram | `dmesg` 看请求的固件名；板名对应的 `.txt` 必须存在 |
| 能扫描到但连不上 5G | 国家码未设 / `regulatory.db` 缺失；或信道 DFS 禁用 | `iw reg get`；安装 wireless-regdb |
| 连接后吞吐极低 | SDIO 时钟低（`max-frequency`）；电源_save 激进；聚合未开 | `iw dev wlan0 get power_save`；调 `max-frequency`；`ethtool -k` |
| 休眠后断网 / 唤醒慢 | 没 `keep-power-in-suspend`，或 WoWLAN 没配 | DT 加属性；`iw phy0 wowlan show` 核对 |
| AP 模式 beacon 不发 | 驱动不支持 AP；或 DFS 信道未通过 | `iw list` 看 "Supported interface modes" |
| 随机断流 | 芯片过热降频；电源纹波大 | 测温度与 VDD 纹波；降 TX power 试 |
| MAC 地址全 0 / 重复 | 校准文件无 MAC；多板共用同一 nvram | 从 efuse 读 MAC；或在 DT 用 `local-mac-address` |
| 热重启后 WiFi 消失 | 模块未断电复位，固件状态残留 | 用 `mmc-pwrseq` 的 `power-off-delay-us` 保证彻底断电 |

## 5. 调试命令

```bash
iw dev                                   # 接口 / 站点状态
iw dev wlan0 scan | head                 # 扫描
iw reg get                               # 法规域
iw phy0 info                             # 能力 / 频段 / 信道
wpa_supplicant -dd -i wlan0 -c /etc/wpa.conf   # 详细握手日志
cat /sys/kernel/debug/ieee80211/phy0/    # 驱动调试节点（视驱动）
dmesg | grep -i -E "brcmfmac|rtl8|r8|iw416"
```

## 6. 评审 checklist（WiFi 专项）

- [ ] pwrseq 时序与模块 datasheet 一致，复位释放前电源已稳定
- [ ] `keep-power-in-suspend` + `wakeup-source` 与产品休眠策略匹配
- [ ] 固件 + 校准文件按板名匹配，路径与驱动一致
- [ ] 国家码 / `regulatory.db` 已部署
- [ ] MAC 地址来源明确（efuse / DT / 用户态）
- [ ] OOB 中断极性与 DT 一致
- [ ] 热重启时模块彻底断电复位
