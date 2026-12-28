# GNSS（全球导航卫星系统）驱动开发参考

> 本文件由 elinux-driver-dev skill 按需读取。寄存器 / 时序均为占位值，必须按模块 datasheet 修改。
> 适用：u-blox NEO-M8/M9/ZED-F9P、Quectel LC29H/LC86G、MediaTek MT3333/MT3331、STMicro Teseo-LIV4F、Unicore UM980/UM982、Telit SL869、和芯星通 NRTK 等接收机，接口为 UART / I2C / SPI / USB。

## 1. 架构与切入点

Linux 主线有 **GNSS 子系统**（`drivers/gnss/`，4.20+）：

```
gpsd / chrony / cgps / 用户程序
        │ /dev/gnss0（GNSS 类设备，读写 NMEA/UBX 原始数据）
   GNSS core（drivers/gnss/gnss.c）
        │
   GNSS serial（gnss-serial.c）──► tty（UART）
        │
   厂商协议驱动（gnss-ubx.c / gnss-nmea.c / gnss-sirf.c / gnss-motmdm）
        │
   PPS：pps-gpio 或 pps-ldisc ──► /dev/pps0 ──► chrony（内核级 PPS）
```

| 要做的事 | 代码位置 | API |
|---|---|---|
| 注册 GNSS 设备 | `drivers/gnss/` | `gnss_allocate_device` + `gnss_register_device` |
| 打开 / 关闭 | `gnss_operations` | `.open` / `.close` / `.write_raw` |
| PPS 输入 | `drivers/pps/clients/pps-gpio.c` | `pps_gpio_probe` |
| 时间同步 | 用户态 chrony / ntpsec | `refclock PPS` / `chrony.conf` |
| 使能 / 复位 / 天线供电 | DT | `enable-gpios`、`reset-gpios`、`antenna-supply` |

**原则：** 接收机是**流设备**，Linux 驱动很薄；主要工作量在**电源 / 使能 / PPS / 天线 / 时间同步链路**。协议解析（NMEA、UBX、RTCM）在用户态（gpsd、`ubxdump`、RTKLIB）完成，不要塞进内核。

## 2. 设备树

```dts
&uart4 {
    status = "okay";
    pinctrl-names = "default";
    pinctrl-0 = <&uart4_pins>;
    current-speed = <9600>;                 /* 模块默认波特率；F9P 默认 38400 */

    gnss {
        compatible = "u-blox,neo-m8";        /* 主线 gnss-ubx 支持；其他厂商看绑定文档 */
        vcc-supply = <&gnss_3v3>;
        v-bckp-supply = <&vrtc_1v8>;         /* 备份电源：热启动 / 星历保持 */
        reset-gpios = <&gpio 11 GPIO_ACTIVE_LOW>;
        enable-gpios = <&gpio 12 GPIO_ACTIVE_HIGH>;
        antenna-supply = <&gnss_ant_5v>;     /* 有源天线供电 */
        current-speed = <9600>;
    };
};

/* PPS：秒脉冲接 GPIO，走 pps-gpio */
pps {
    compatible = "pps-gpio";
    gpios = <&gpio 13 GPIO_ACTIVE_HIGH>;
    assert-falling-edge;                     /* 按模块 PPS 极性 */
};
```

- `v-bckp-supply`（备份域）决定**热启动速度**：没电就要冷启动（≥ 30s）。
- `antenna-supply`：有源天线必须供电，否则信号极弱甚至无 fix。
- PPS 极性（上升沿 / 下降沿有效）按模块 datasheet，错一个边沿 chrony 就拒用。

## 3. 用户态时间同步

```yaml
# /etc/chrony/chrony.conf
refclock PPS /dev/pps0 lock NMEA
refclock SHM 0 delay 0.5 refid NMEA noselect
allow 0.0.0.0/0
local stratum 10
makestep 1.0 3
```

- gpsd 把 NMEA 写到 SHM（`SHM 0`），chrony 用 PPS 做严格秒边界，两者 `lock` 配合。
- 没有 PPS 时 chrony 只能靠 NMEA 时间戳，精度 ~10ms；有 PPS 可到微秒级。

## 4. 常见坑

| 症状 | 原因 | 解决 |
|---|---|---|
| 一直搜不到星 | 天线未供电 / 未接；室内 | `cat /dev/gnss0` 看 `$GPGGA` 字段；室外测；`antenna-supply` 供电 |
| 热启动很慢 | 备份电源（`v-bckp`）没电 | 测 VBAT 脚；换电池 / 供电 |
| 读出来是乱码 | 波特率 / 协议不匹配 | 模块默认 NMEA 9600 vs 配置 38400；用厂商工具统一 |
| `chronyc sources` 不显示 PPS | PPS 极性反；gpsd 没开；`refclock` 没配 | `ppstest` 看边沿；`gpsd -n -D 5`；核对 chrony.conf |
| PPS 无边沿 | GPIO 被复用；模块没输出 PPS（需配置） | `gpioinfo` 确认引脚；用 UBX-CFG-TP 配置 PPS 周期 |
| 时间漂移大 | 只用 NMEA 没 PPS；或 chrony `lock` 配置错 | 加 PPS；`chronyc tracking` 看 offset |
| UART 高速丢数据 | 460800 以上 FIFO 溢出；没流控 | 用 115200 或开流控；改 USB / SPI 接口 |
| 多星座（GPS+北斗+GLONASS）慢 | 模块配置只开 GPS | 用厂商工具开多星座 |
| suspend 后无 fix | 模块断电，resume 没重新配置 | resume 重走 enable + 协议配置 |
| RTC 时间错导致定位慢 | 系统时间错 → 星历过期 | 先 NTP / RTC 校时，再启动 GNSS |

## 5. 调试命令

```bash
cat /dev/gnss0 | head                        # 原始 NMEA 流
cgps -s                                      # gpsd 可视化
gpspipe -w -n 10 | grep GGA                  # 解析状态 / 卫星数
ppstest / ppfind                             # PPS 边沿
chronyc sources -v                           # 时间源状态
chronyc tracking                             # 偏移 / 漂移
dmesg | grep -i -E "gnss|ubx|pps|gps"
```

硬件辅助：频谱仪 / SDR 看天线增益与干扰；示波器量 PPS 与 1PPS 抖动。

## 6. 评审 checklist（GNSS 专项）

- [ ] 天线供电（有源天线）与备份电源到位
- [ ] 波特率 / 协议与模块配置一致
- [ ] PPS 极性与 `pps-gpio` 配置一致
- [ ] gpsd + chrony 的 `lock NMEA` 配置正确
- [ ] 多星座 / RTK 需求在模块配置中开启
- [ ] resume 重走 enable + 配置
- [ ] UART 高速场景有流控或足够 FIFO
