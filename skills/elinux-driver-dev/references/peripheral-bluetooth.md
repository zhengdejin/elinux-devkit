# 蓝牙（Bluetooth）驱动开发参考

> 本文件由 elinux-driver-dev skill 按需读取。寄存器 / 时序均为占位值，必须按模块 datasheet 修改。
> 适用：UART（H4 / H5 / BCSP / Intel）、USB、SDIO 接口的 BT 控制器（Broadcom BCM43xx、Realtek RTL8723/8761/8822、NXP iw416 BT、TI CC2564、Nordic nRF52、Actions / AIC 等）。

## 1. 架构与切入点

```
bluez（bluetoothd / bluetoothctl / obexd）
        │ HCI sockets
   Bluetooth core（net/bluetooth/）──► HCI 驱动（hci_ldisc / hci_h4 / hci_h5 / hci_bcm / hci_rtl / hci_intel / btusb）
        │                                   │
        │                               串口 / USB / SDIO
        └──► RFKILL（rfkill）──► 电源 / 复位 GPIO
```

| 要做的事 | 代码位置 | API |
|---|---|---|
| 挂载串口蓝牙 | DT + 用户态 | `serial` 节点下 `bluetooth` 子节点；`hciattach` / `btattach`（内核有 `hci_bcm`/`hci_rtl` 时自动） |
| 固件 / patchram | 驱动 probe | `request_firmware`（Broadcom `.hcd`、Realtek `.fw` + `.cfg`） |
| 波特率切换 | 驱动 | `tty->termios` + `hci_uart_set_baudrate` / `btbcm` |
| 流控 | 驱动 | CTS / RTS（`flow-control`） |
| 唤醒 | 驱动 / PM | `host-wake` GPIO → `hci_uart` LPM |
| 电源 / RFKILL | DT + rfkill | `rfkill list`、`btwilink` 风格的 `bt-en` GPIO |

**原则：** 优先使用内核自带 `hci_bcm` / `hci_rtl` / `hci_intel`，它们处理好了固件加载、波特率切换、LPM；只有在厂商私有协议（如 AIC、Actions 的特殊下载）才用 vendor 树。

## 2. 设备树（UART 接口）

```dts
&uart2 {
    status = "okay";
    pinctrl-names = "default";
    pinctrl-0 = <&uart2_pins>;             /* 含 TX/RX/CTS/RTS */
    bluetooth {
        compatible = "brcm,bcm43438-bt";   /* Realtek: "realtek,rtl8723bs-bt" */
        max-speed = <1500000>;             /* 初始波特率；驱动协商后切到 3M/4M */
        vbat-supply = <&ldo3>;
        vddio-supply = <&ldo4>;
        reset-gpios = <&gpio0 13 GPIO_ACTIVE_LOW>;
        host-wake-gpios = <&gpio1 21 GPIO_ACTIVE_HIGH>;
        device-wake-gpios = <&gpio1 22 GPIO_ACTIVE_HIGH>;
        clocks = <&clk_32k>;
        clock-names = "lpo";               /* 32kHz 休眠时钟，低功耗必需 */
        /* Broadcom 可选：brcm,bcm43438-bd-address = [..]; */
    };
};
```

- **32kHz LPO 时钟**：没有它 BT 进不了低功耗休眠，也会导致唤醒失败。
- `max-speed` 是**初始**波特率；驱动会在 patchram 后协商更高波特率（Broadcom 用 `HCI_VSC`、Realtek 用 `HCI_RESET` 后设置）。
- BD_ADDR：许多模块没有 efuse，需要 `local-bd-address`（旧）或厂商命令写入。

## 3. 驱动流程（以 hci_bcm 为例）

```
probe
 ├─ 取 GPIO / regulator / clock
 ├─ gpiod_set_value(reset, 0) + fsleep(...)
 ├─ hci_uart 注册（HCI_UART_BCM 协议）
 └─ setup 回调
      ├─ btbcm_set_baudrate(1.5M)          └─ 下载 patchram（.hcd）→ btusb/btbcm 风格
      ├─ 读取本地 BD_ADDR（VSC）
      ├─ 切到 3M/4M
      └─ 启用 LPM（host-wake / device-wake）
```

## 4. 常见坑

| 症状 | 原因 | 解决 |
|---|---|---|
| `hciattach` 报 `Can't init device hci0` | 波特率错；固件缺失；复位脚未释放 | `dmesg` 看固件请求；示波器量复位脚；先用 115200 排除 |
| `hci0` 起来了但扫描不到设备 | RFKILL 阻塞；天线未接；校准/功率参数缺失 | `rfkill list`；`hciconfig hci0 up` |
| 配对成功但无 A2DP 音频 | bluez 缺 a2dp 插件 / PulseAudio 未集成 | 不是驱动问题：装 `bluez-alsa` / Pipeformer，检查 `/etc/bluetooth/audio.conf` |
| 通话 SCO 噪声 / 无声 | SCO 走 HCI 还是 PCM 配置不一致 | 驱动 DT 配 PCM 路由，或改走 `HCI` 透明 SCO |
| 频繁断连 / 数据丢 | CTS/RTS 未接或未开流控；高波特率下 FIFO 溢出 | DT 确认 4 线；`flow-control` 打开 |
| 休眠后唤醒失败 | 缺 32k LPO；`host-wake` 极性反 | 补 LPO 时钟；核对 GPIO 极性 |
| MAC 地址为空 / 全 0 | 模块无 efuse | DT 用 `local-bd-address` 或由用户态 `btmgmt` 写入 |
| 系统启动偶发 BT 不存在 | UART 驱动 probe 顺序晚于 BT | 把 BT 节点放在 serial 节点下（`bluetooth` 子节点），让 serdev 接管 |
| 双模（WiFi+BT 共存）性能差 | 共存（coex）参数未配置 | 厂商 coex 表；2.4G WiFi 与 BT 分时 |

## 5. 调试命令

```bash
hciconfig -a                              # 本地设备
bluetoothctl show / scan on / pair XX:XX
rfkill list                               # 软/硬阻塞
btmon                                     # HCI 报文实时抓
btattach -B /dev/ttyS2 -P bcm -S 1500000  # 手动挂载（驱动无自动 probe 时）
dmesg | grep -i -E "bluetooth|hci|bcm|rtl"
cat /sys/kernel/debug/bluetooth/          # 视内核版本
```

## 6. 评审 checklist（BT 专项）

- [ ] 串口 4 线（含 CTS/RTS）且流控打开
- [ ] 32k LPO 时钟存在且频率准确
- [ ] 固件 / patchram 按模块型号与板名匹配
- [ ] 复位时序与 datasheet 一致
- [ ] BD_ADDR 来源明确
- [ ] suspend/resume 与 LPM（host-wake / device-wake）成对处理
- [ ] RFKILL 与电源 GPIO 建模一致
