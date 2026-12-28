# 以太网 PHY（100 / 1000 / 10000 Mbps）驱动开发参考

> 本文件由 elinux-driver-dev skill 按需读取。寄存器 / 延时均为占位值，必须按 PHY datasheet 修改。
> 适用：MDIO 管理的独立 PHY——Realtek RTL8211F/RTL8218B、Micrel KSZ9131/KSZ9031、Marvell 88E1512/88E1510、TI DP83867/DP83822、Motorcomm YT8531/YT8512、Aquantia AQR107/AQR113C（10G）、Broadcom BCM54210、NXP TJA11xx（车载 100M）。

## 1. 架构与切入点

```
应用（socket）──► 协议栈 ──► MAC 驱动（dwmac/stmmac、fec、macb、sun8i-emac、meson-dwmac）
                                   │ phylink（SGMII / 1000Base-X / 2500Base-X / 10GBase-R / USXGMII）
                                   │ phylib（drivers/net/phy/）
                                MDIO 总线 ──► PHY 芯片
```

| 要做的事 | 代码位置 | API |
|---|---|---|
| 注册 PHY 驱动 | `drivers/net/phy/<phy>.c` | `phy_driver` + `module_phy_driver` |
| 读/写 PHY 寄存器 | `phylib` | `phy_read/phy_write`、`phy_modify` |
| RGMII 延时配置 | PHY 驱动 `config_init` | `phy_modify_mmd` / 芯片专有寄存器 |
| 中断（link change） | `phy_driver` `.config_intr` / `.handle_interrupt` | `phy_interrupt` |
| 10G / SerDes | phylink + `phy_driver` | `phylink_pcs`、`.pcs_config` |
| EEE | `phy_driver` `.get_eee` / `.set_eee` | `ethtool --set-eee` |

**原则：** PHY 是**被 MDIO 管理的设备**，Linux 侧只需：正确的 `phy-mode`、正确的 RGMII 延时分配、正确的中断。多数“PHY 问题”其实是延时和 DT 配置问题，不是驱动问题。

## 2. 设备树

```dts
&gmac {
    status = "okay";
    phy-mode = "rgmii-id";                    /* 延时由 PHY 加；见下表 */
    phy-handle = <&phy0>;
    phy-supply = <&vdd_phy_3v3>;
    snps,reset-gpio = <&gpio 10 GPIO_ACTIVE_LOW>;
    snps,reset-delays-us = <0 10000 100000>;

    mdio {
        #address-cells = <1>;
        #size-cells = <0>;
        phy0: ethernet-phy@0 {
            reg = <0>;
            compatible = "ethernet-phy-ieee802.3-c22";
            interrupt-parent = <&gpio1>;
            interrupts = <7 IRQ_TYPE_LEVEL_LOW>;     /* LINK中断 */
            /* 厂商专有：TI/Micrel 用 tx-/rx-internal-delay-ps；Realtek 用 rtl8211f,rgmii-delay 等 */
            ti,rx-internal-delay-ps = <2100>;
            ti,tx-internal-delay-ps = <200>;
            eee-broken-1000t;
            eee-broken-100tx;
        };
    };
};
```

**`phy-mode` 延时分配（最重要的一张表）：**

| phy-mode | TX 延时加在 | RX 延时加在 |
|---|---|---|
| `rgmii` | MAC | MAC |
| `rgmii-id` | PHY | PHY |
| `rgmii-txid` | PHY | MAC |
| `rgmii-rxid` | MAC | PHY |

双方都加或都不加 → 链路 up 但丢包/不通。先用 `rgmii-id`，不通再换。

**10G / SerDes：** `phy-mode = "10gbase-r"` / `"2500base-x"` / `"usxgmii"`，MAC 侧需要 phylink PCS 支持；SFP 光口用 `managed = "in-band-status"`。

## 3. PHY 驱动要点

```c
static int rtl8211f_config_init(struct phy_device *phydev)
{
    int ret;

    /* RGMII 延时：芯片专有寄存器，按 datasheet 占位 */
    ret = phy_modify_mmd(phydev, MDIO_MMD_VEND2, RTL8211F_RGMII_DELAY,
                         RTL8211F_TX_DELAY_MASK | RTL8211F_RX_DELAY_MASK,
                         RTL8211F_TX_DELAY(2) | RTL8211F_RX_DELAY(2));
    if (ret)
        return ret;

    /* 中断使能：link 变化触发 INTn */
    return phy_write_mmd(phydev, MDIO_MMD_VEND2, RTL8211F_INER, RTL8211F_INER_LINK);
}

static irqreturn_t rtl8211f_handle_interrupt(struct phy_device *phydev)
{
    int irq_status;

    irq_status = phy_read(phydev, RTL8211F_INSR);
    if (irq_status < 0) {
        phy_error(phydev);
        return IRQ_NONE;
    }

    if (irq_status & RTL8211F_INSR_LINK)
        phy_trigger_machine(phydev);

    return IRQ_HANDLED;
}
```

## 4. 常见坑

| 症状 | 原因 | 解决 |
|---|---|---|
| `mdio read fail` / PHY 扫不到 | PHY 地址错；复位未释放；MDC/MDIO 无上拉；`phy-supply` 未开 | `mdio-tool` / `phytool` 直接读 ID 寄存器（0x02/0x03） |
| link up 但 ping 不通 | **RGMII 延时分配错**（最常见）；或 MAC/PHY 时钟极性反 | 换 `phy-mode` 四种组合逐一试；示波器量 TXC/RXC |
| 1000M 不通但 100M 正常 | TX 延时不匹配（1000M 对延时更敏感）；或 pair swap | `ethtool -s eth0 speed 100` 先降速；再调 `tx-internal-delay-ps` |
| 10G link 起不来 | SerDes refclk 缺失；lane 极性反；USXGMII 参数不匹配 | 先降到 1G 排除；核对 PHY 固件版本与 lane 映射 |
| 偶发丢包 / 吞吐低 | EEE 协商导致的链路抖动；或 RGMII 时钟抖动 | DT 加 `eee-broken-*`；`ethtool --set-eee` 关闭 |
| 中断风暴 | `.handle_interrupt` 没清中断位 | 读 INSR 清除；或改为 polling（`phy_connect` 不传 IRQ） |
| PHY 休眠后链路丢失 | suspend 时 `phy_suspend`，resume 没 `phy_resume` | MAC 驱动 PM 成对调用 |
| WOL 不生效 | PHY 不支持 WoL，或 `wake-on-lan` 未开 | `ethtool -s eth0 wol g`；PHY 驱动实现 `.set_wol` |
| 车载 PHY（TJA11xx）无 link | 配置了 SLEEP 脚但未拉高；或 100M only | 拉高 SLEEP/EN 脚；`phy-mode = "rmii"`/`mii` 正确 |

## 5. 调试命令

```bash
ethtool eth0                               # link / speed / duplex
ethtool -d eth0                            # 寄存器 dump（驱动支持时）
ethtool -s eth0 speed 100 duplex full autoneg off   # 强制降速
mii-tool eth0 / mii-diag                   # 老工具
phytool / mdio-tool read eth0 0 0x02       # PHY ID
cat /sys/class/net/eth0/phydev/            # phylib 节点（新内核）
dmesg | grep -i -E "phy|mdio|stmmac|gmac"
```

## 6. 评审 checklist（PHY 专项）

- [ ] `phy-mode` 与硬件延时分配一致（四选一）
- [ ] PHY 地址 / 复位 / 电源 / 中断脚与原理图一致
- [ ] `eee-broken-*` 按现场网络环境决定是否关闭
- [ ] 10G 场景 SerDes 时钟 / lane 映射已核对
- [ ] 中断处理有清中断位
- [ ] suspend/resume / WoL 成对处理
- [ ] PHY 驱动 `.config_init` 写的延时与 DT 属性不重复叠加
