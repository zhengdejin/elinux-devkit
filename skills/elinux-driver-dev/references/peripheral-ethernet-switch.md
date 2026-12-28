# 以太网 Switch 驱动开发参考

> 本文件由 elinux-driver-dev skill 按需读取。寄存器 / 时序均为占位值，必须按 switch datasheet 修改。
> 适用：带 CPU 口的交换芯片——Microchip KSZ8863/KSZ9897/LAN937x、Marvell MV88E6xxx（6390/6341/6176）、Realtek RTL8367/RTL8365MB、MediaTek MT7530/MT7531、Broadcom B53、Qualcomm QCA8337/N、TI CPSW3g、MaxLinear MxL86252 / MxL86100。

## 1. 架构与切入点

Linux 交换机用 **DSA（Distributed Switch Architecture）**：

```
用户态（bridge / ip / tc）
     │  netlink / switchdev
  DSA core（net/dsa/）──► tag 驱动（tag_ksz / tag_dsa / tag_brcm / tag_mt7530 …）
     │                         │
  switch 驱动（drivers/net/dsa/<vendor>/）──► 管理接口：MDIO / SPI / I2C / PCIe
     │
  CPU port（接 SoC 的 MAC） ◄──► user ports（lan1..lanN）
```

| 要做的事 | 代码位置 | API |
|---|---|---|
| 注册 switch | `drivers/net/dsa/<vendor>/` | `dsa_register_switch` + `dsa_switch_ops` |
| 每端口 netdev | DSA core | `dsa_port` / `device_node` 遍历 |
| 管理（VLAN / 镜像 / QoS） | `dsa_switch_ops` | `.port_vlan_add`、`.port_mdb_add`、`.port_fdb_add` |
| 标签协议 | `net/dsa/tag_<vendor>.c` | `dsa_device_ops`（`rcv` / `xmit`） |
| 桥接 / VLAN | 用户态 | `ip link add type bridge`、`bridge vlan` |
| PTP（1588） | 部分 switch | `.port_hwtstamp_get/set` |

**原则：** DSA 让每个物理口成为独立 netdev（`lan1`），CPU 口作为 upstream port，bridge 决定转发。软件转发（bridge + tc）能覆盖绝大多数场景；硬件 offload 看驱动支持。

## 2. 设备树（SPI 接口 KSZ9897 为例）

```dts
&spi2 {
    switch@0 {
        compatible = "microchip,ksz9897";
        reg = <0>;
        spi-max-frequency = <30000000>;
        reset-gpios = <&gpio 10 GPIO_ACTIVE_LOW>;
        vdd-supply = <&vdd_3v3>;
        vddio-supply = <&vddio_1v8>;

        ethernet-ports {
            #address-cells = <1>;
            #size-cells = <0>;

            port@0 { reg = <0>; label = "lan1"; };   /* 内部 PHY 口 */
            port@1 { reg = <1>; label = "lan2"; };
            port@2 { reg = <2>; label = "lan3"; };
            port@3 { reg = <3>; label = "lan4"; };

            /* 外接 PHY 的口 */
            port@4 {
                reg = <4>;
                label = "wan";
                phy-mode = "rgmii-id";
                phy-handle = <&phy_wan>;
            };

            /* CPU 口：接 SoC 的 MAC，内部通路 */
            port@5 {
                reg = <5>;
                label = "cpu";
                ethernet = <&gmac0>;
                phy-mode = "internal";
                fixed-link {
                    speed = <1000>;
                    full-duplex;
                };
            };
        };
    };
};
```

- `label = "cpu"` 是 DSA 识别 upstream port 的约定，**不能省**。
- `ethernet = <&gmac0>` 把 CPU 口绑到 MAC 驱动；MAC 节点用 `phy-mode = "internal"` 或留空，不再挂外部 PHY。
- MDIO 管理的 switch（MT7530、MV88E6xxx、QCA8337）挂在 MAC 的 `mdio` 节点下，用 `compatible = "mediatek,mt7531"` 等。
- 内部 PHY 口不写 `phy-handle`，驱动通过内部 MDIO 总线自动连接。

## 3. 用户态配置

```bash
ip link add name br0 type bridge
ip link set lan1 master br0
ip link set lan2 master br0
ip link set br0 up
ip link set lan1 up && ip link set lan2 up

# VLAN（需 switchdev offload）
bridge vlan add dev lan1 vid 10 pvid untagged
bridge vlan add dev lan2 vid 10
ip link add link br0 name vlan10 type vlan id 10
```

## 4. 常见坑

| 症状 | 原因 | 解决 |
|---|---|---|
| `lan*` 口不出现 | DSA 驱动未注册；`label = "cpu"` 缺失；`ethernet` phandle 指错 | `dmesg | grep dsa`；核对 DT |
| 口 up 但 ping 不通 | tag 驱动不匹配（`tag_ksz` vs `tag_ksz8`）；MAC 的 `rx-vlan-offload` 开着 | `ip -d link show` 看 tag；`ethtool -K eth0 rx-vlan-offload off` |
| 口间转发不通 | bridge 没建；或 `bridge vlan filtering` 与硬件 offload 不一致 | `bridge link`、`bridge vlan show` |
| 链路频繁 flap | 内部 PHY 的 auto-neg / EEE 设置不当 | `ethtool -s lan1 autoneg off speed 100 duplex full`；关 EEE |
| MDIO 接口的 switch 读不到 | switch 的 MDIO 地址（常见 0 / 4 / 10 / 0x1x）与 DT 不符 | 用 `mdio-tool` 扫总线 |
| SPI 接口 switch 不稳定 | SPI 时钟过高；CS 建立时间不足 | 降 `spi-max-frequency`；调 `spi-cpha/cpol` |
| 大流量下丢包 | CPU 口 fixed-link 速率与 MAC 不匹配；或 DSA tag 开销未预算 | 核对 `fixed-link`；`ethtool -S` 看 drop 计数 |
| PTP 不工作 | switch 不支持 / `.port_hwtstamp_*` 未实现 | `ethtool -T lan1` 看 capability |
| suspend 后交换机失效 | switch 断电，resume 没重新初始化 | resume 重走 reset + 寄存器表 |

## 5. 调试命令

```bash
ip -d link show                              # 看 dsa slave / tag
bridge link                                  # 端口在 bridge 中的状态
bridge vlan show                             # VLAN 表
ethtool lan1                                 # link 状态
ethtool -S eth0                              # CPU 口统计
dmesg | grep -i -E "dsa|ksz|mt7530|mv88e"
cat /sys/kernel/debug/dsa/                   # 视驱动
```

## 6. 评审 checklist（Switch 专项）

- [ ] `label = "cpu"` + `ethernet = <&mac>` + `fixed-link` 三件齐全
- [ ] tag 驱动与 switch 系列匹配
- [ ] 内部 PHY 口与外接 PHY 口的 `phy-handle`/`phy-mode` 正确
- [ ] 管理接口（SPI/MDIO/I2C）时序与地址正确
- [ ] bridge / VLAN 需求在驱动 `.port_vlan_*` 支持范围内
- [ ] resume 重走 switch 初始化
- [ ] 大流量场景预算 DSA tag 开销与 CPU 口速率
