# TI J722S (TDA4VEN / AM67A) 平台规范与查阅指南

适用：TDA4VEN / TDA4AEN / AM67A。别名：`ti-j722s`、`j722s`、`tda4ven`、`tda4aen`、`am67a`。

## 1. 芯片文档库路径与章节导航地图

本芯片所有官方手册存放于 `$CHIP_DOCS_ROOT/ti-j722s/`（`CHIP_DOCS_ROOT` 取 `.embedded-kit.yaml` 的 `chip_docs.root`，默认 `~/chip-docs`）。
**重要指令**：查询具体寄存器偏移、CTRL_MMR 位域、SerDes PHY 配置或电气时序时，**严禁猜测，也严禁在主会话直接读取大型 PDF**；必须委派 `elinux-devkit:datasheet-lookup` 子代理，并将以下路径与章节线索传给子代理检索：

- **TRM 技术参考手册 (`SPRUJB3D`)**: `<根>/ti-j722s/j722s_trm_sprujb3d.pdf`
  - **Ch 2: Memory Map**: 全局地址映射（严格区分 `MAIN`、`MCU`、`WKUP` 域） -> Pages 39-65
  - **Ch 5: Initialization (BootROM)**: `BOOTMODE` 启动引脚编码表 -> Pages 352-412
  - **Ch 6 & 7: PRCM & Device Configuration (`CTRL_MMR` / `PADCONFIG`)**: 时钟路由、Pinmux 寄存器、PCIe/USB SerDes Lane 复用配置 -> Pages 413-788
  - **Ch 10 & 11: DMASS (`BCDMA` / `PKTDMA`) & Interrupts (`INTA` / `INTRTR`)**: DMA 通道与中断路由器 -> Pages 818-1142
  - **Ch 12: Peripherals & Multimedia**: `CSI_RX_IF` (4路 4-lane MIPI CSI-2)、`DSS` 显示子系统、`PCIe`、`CPSW3G`、`MCAN`、`McASP` -> Pages 1143-2461
- **Datasheet 数据手册 (`SPRSP92` / `SPRSPA2`)**: `<根>/ti-j722s/tda4ven_j722s_datasheet.pdf`
  - 引脚球号、Mux Mode (0~7)、Pinmux 物理偏移地址（对应 DTS 宏首参数）、电源序列。
- **Silicon Errata 芯片勘误表 (`SPRZ575A`)**: `<根>/ti-j722s/j722s_errata_sprz575a.pdf`
- **寄存器表 (`J722S_Registers_Public_20260826_1.xlsx`)**: `<根>/ti-j722s/`（超长寄存器位表，优先于 PDF 检索）
- **TISCI 资源 ID 文档**: `<根>/ti-j722s/tisci_j722s/`（查询 `DEV_ID`、`CLK_ID` 与 RM 资源分区表，勿在 TRM 中盲搜 Linux 时钟 ID）。

---

## 2. TI SDK 代码与 DTS 潜规则

### 2.1 Pinmux 域隔离铁律（MAIN vs MCU/WKUP）
宏定义位于 `arch/arm64/boot/dts/ti/k3-pinctrl.h`：
- `MAIN` 域引脚：必须挂载于 `&main_pmx0`，使用 **`J722S_IOPAD(pa_offset, val, muxmode)`**。
- `MCU / WKUP` 域引脚：必须挂载于 `&mcu_pmx0`，使用 **`J722S_MCU_IOPAD(pa_offset, val, muxmode)`**。
- **双向/采样引脚必开 `PIN_INPUT`**：I2C (SCL/SDA)、MDIO、SPI CLK、MMC CMD/CLK 等引脚必须带 `PIN_INPUT` / `PIN_INPUT_PULLUP`，否则接收缓冲关闭会导致总线死锁。

### 2.2 启动链与异构固件架构
- **启动流**: `tiboot3.bin` (WKUP R5 SPL + TIFS) -> `tispl.bin` (ATF + OP-TEE + DM R5F + A53 SPL) -> `u-boot.img` -> Linux `Image` + `k3-j722s-*.dtb` (+ `.dtbo` Overlays)。
- **异构核拓扑**: 4x A53 + WKUP R5F (运行 DM) + MCU R5F (`mcu1_0`) + MAIN R5F (`mcu2_0`) + 2x C75x DSP (`c7x_0`, `c7x_1`)。

### 2.3 关键原厂源码路径
- DTS 目录: `arch/arm64/boot/dts/ti/k3-j722s*`（注意底层部分基础节点复用了 `k3-am62p` 头文件/dtsi 结构）
- CSI2RX 摄像头子系统: `drivers/media/platform/ti/j721e-csi2rx/` + `drivers/media/platform/cadence/cdns-csi2rx.c`
- SerDes PHY (`WIZ` / `Torrent` / `Sierra`): `drivers/phy/ti/phy-j721e-wiz.c`

---

## 3. 历史踩坑与 ADAS 专属陷阱备忘 (Gotchas)

1. **头号大坑：Linux 与 RTOS (`vision_apps`) 的外设控制权争夺！**
   - 在 TI ADAS / EdgeAI SDK 中，SD 卡启动分区的 `uEnv.txt` 默认会加载 **`k3-j722s-vision-apps.dtbo`**！
   - 一旦加载了 `vision_apps` overlay，**DSS 显示控制器、部分 CSI2RX 摄像头通道及对应的解串器 I2C 总线** 会在 Linux DTS 中被设为 `status = "disabled"`，转交由 **MAIN R5F (`mcu2_0`) 上的 FreeRTOS (OpenVX)** 接管！
   - 排查准则：当发现 Linux 下无 `/dev/dri/card*`、无 `/dev/video*` 或 I2C 报被占用时，**第一时间检查 `uEnv.txt` 中的 `name_overlays`** 确认外设归属权在 A53 Linux 还是 R5F RTOS！
2. **多路摄像头解串器 (FPD-Link UB960 / GMSL MAX96712) 虚拟通道拓扑**:
   - J722S 的 `ti-csi2rx` 支持基于 Media Controller 的多路 Virtual Channel (VC0~VC3) 拆分。仅 probe 成功不会出图，必须在用户空间通过 `media-ctl -p` 核对并建立 `Sensor -> Ser -> Deser -> cdns_csi2rx -> ti_csi2rx` 的完整 pad link 与格式匹配。
3. **异构核 `reserved-memory` 与固件 Resource Table 强耦合**:
   - `mcu2_0`、`c7x_0`、`c7x_1` 在 DTS 中拥有严格对齐的 `dma-memory` (IPC Vring + Firmware Carveout) 和 `vision-apps` 共享堆内存。修改 DDR 容量或移动内存段时，**必须同步重编 RTOS/DSP 侧的 `system_memory_map.html` / Linker 脚本**，否则 `remoteproc` 加载必崩溃。
4. **TISCI RM 中断与 DMA 分区限制**:
   - 若 Linux 申请 GPIO 中断或 DMA 失败（`-EBUSY` / `-ENODEV`），检查 `tiboot3.bin` 打包的 `rm-cfg` 是否将该 Bank 分配给了 `MAIN_0_R5` 而非 `A53`。
