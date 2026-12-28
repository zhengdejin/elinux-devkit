# TI AM62Ax (K3 架构) 平台规范与查阅指南

适用：AM62A3 / AM62A7 / AM62A3-Q1。别名：`ti-am62ax`、`am62ax`、`am62a`、`am62a7`、`am62a3`。

## 1. 芯片文档库路径与章节导航地图

本芯片所有官方手册存放于 `$CHIP_DOCS_ROOT/ti-am62ax/`（`CHIP_DOCS_ROOT` 取 `.embedded-kit.yaml` 的 `chip_docs.root`，默认 `~/chip-docs`）。
**重要指令**：需要查询具体寄存器偏移、CTRL_MMR 位域、Bootmode 引脚编码或电气时序时，**严禁猜测，也严禁在主会话直接读取大型 PDF**；必须委派 `elinux-devkit:datasheet-lookup` 子代理，并将以下文件路径与章节线索传给子代理精准检索：

- **TRM 技术参考手册 (`SPRUJ16D`)**: `<根>/ti-am62ax/am62ax_trm_spruj16d.pdf`
  - **Ch 2: Memory Map**: 全局物理地址空间（区分 `MAIN`、`MCU`、`WKUP` 域基址） -> Pages 32-54
  - **Ch 5: Initialization (BootROM)**: `BOOTMODE[15:0]` 引脚启动介质编码表、主备启动（Primary/Backup Boot）配置 -> Pages 528-587
  - **Ch 6: Power, Reset, and Clock Management (PRCM / PSC / PLL)**: 时钟拓扑与电源域说明 -> Pages 588-701
  - **Ch 7: Device Configuration (`CTRL_MMR` / `PADCONFIG`)**: Pinmux 寄存器结构、音频/以太网内部时钟路由开关（如 `AUDIO_REFCLK`、`CPSW` RGMII/RMII 模式选择） -> Pages 702-949
  - **Ch 10 & 11: Interconnect & DMA (`DMASS` / `BCDMA` / `PKTDMA` / `INTA`)**: DMA 通道映射与中断路由（Interrupt Router / Ring Accelerator） -> Pages 980-1260
  - **Ch 12: Peripherals**: 外设控制器寄存器（`McASP` 音频、`I2C`、`MCSPI`、`UART`、`MMCSD`、`CPSW3G` 以太网、`CSI_RX_IF`） -> Pages 1261-2210
  - *注：TI 部分超长寄存器详细位表若独立存放在随附的 `am62ax_registers/` 补充包中，优先让子代理在该目录下检索。*
- **Datasheet 数据手册 (`SPRSP77`)**: `<根>/ti-am62ax/am62a7_datasheet_sprsp77.pdf`
  - 引脚球号（Ball Number）、Pad 复用表（Mux Mode 0~7）、Pinmux 寄存器物理偏移量（直接对应 DTS 宏参数！）、IO 电平与上下电时序。
- **Silicon Errata 芯片勘误表 (`SPRZ544C`)**: `<根>/ti-am62ax/am62ax_errata_sprz544c.pdf`
  - 遇到诡异硬件异常（如 USB/MMC/CPSW/I2C 偶发锁死）时，必须优先让子代理核查此文档。
- **TISCI 设备与时钟 ID 表**:
  - AM62Ax 的时钟 ID (`CLK_ID`) 和设备电源域 ID (`DEV_ID`) 由 TIFS/DM 固件定义，**不要去 TRM 搜 Linux 时钟号**！请优先检索本地 `<根>/ti-am62ax/tisci_am62ax/` 文档或内核源码 `Documentation/devicetree/bindings/arm/ti/` 及固件目录。

*(提示：首次放入本地最新修订版 PDF 后，可用 `pdfgrep` 将上述高频章节的精确起止页码补充在此处，进一步提速检索。)*

---

## 2. TI Processor SDK 代码与 DTS 潜规则

### 2.1 三大硬件域隔离（MAIN / MCU / WKUP）—— 铁律！
AM62Ax 内部严格划分为 `MAIN` 域、`MCU` 域和 `WKUP`（唤醒）域，对应的 Pinmux 控制器**物理完全独立**！
- **Pinmux 宏不可混用**（定义于 `arch/arm64/boot/dts/ti/k3-pinctrl.h`）：
  - `MAIN` 域引脚：**必须**放在 `&main_pmx0` 节点下，且**必须**使用 `AM62AX_IOPAD(pa_offset, val, muxmode)` 宏。
  - `MCU` / `WKUP` 域引脚：**必须**放在 `&mcu_pmx0` 节点下，且**必须**使用 `AM62AX_MCU_IOPAD(pa_offset, val, muxmode)` 宏。
  - **注意方向位**：TI 的 Pinmux 即使配置为输出引脚（如 I2C SCL、SPI CLK、MDIO 或需要回读电平的 GPIO），通常也必须开启接收缓冲使能 **`PIN_INPUT`**（或 `PIN_INPUT_PULLUP`），否则控制器无法采样总线状态会导致通信死锁！

### 2.2 TISCI 系统固件托管机制（Clocks / Power / RM）
Linux (A53) **无权直接操作**底层 PLL/PSC 和安全防火墙寄存器，一切资源均通过 **TISCI 协议** 向 DM R5F / TIFS 申请：
- DTS 时钟写法：`clocks = <&k3_clks <DEV_ID> <CLK_ID>>;`
- DTS 电源域写法：`power-domains = <&k3_pds <DEV_ID> TI_SCI_PD_EXCLUSIVE>;`（若多核共享外设需改为 `TI_SCI_PD_SHARED`）。
- 若驱动调用 `clk_set_rate()` 返回 `-EINVAL` 或 `-EACCES`，说明 TISCI 默认未允许动态改频（需在 DTS 中加 `assigned-clock-parents` 或检查 TISCI clock flags）。

### 2.3 K3 多阶段异构启动链
启动顺序严格为：
1. **`tiboot3.bin`**: 由 ROM 加载，跑在 **R5F** 上（包含 R5 SPL + TIFS 安全固件 + Boardcfg 资源配置表）。*注：注意区分 GP（通用未加密）与 HS-FS / HS-SE 芯片所需的镜像后缀！*
2. **`tispl.bin`**: FIT 镜像，包含 **ATF (`bl31`) + OP-TEE (`bl32`) + DM R5F 固件 + A53 SPL**。
3. **`u-boot.img`**: A53 U-Boot Proper -> 最终引导 Linux `Image` + `k3-am62a7-*.dtb`。
- **注意**：U-Boot 拥有独立的 R5 DTS（`k3-am62a7-r5-*.dts`），修改 DDR 型号/容量、早期启动介质（OSPI/eMMC/SD）或 PMIC 时，**必须同步修改 R5 SPL 的 DTS**！

### 2.4 关键原厂驱动路径速查
- 设备树目录: `arch/arm64/boot/dts/ti/k3-am62a*`
- 音频 McASP 驱动: `sound/soc/ti/davinci-mcasp.c`
- K3 DMA 引擎 (BCDMA/PKTDMA): `drivers/dma/ti/k3-udma.c`
- 以太网 CPSW3G: `drivers/net/ethernet/ti/am65-cpsw-nuss.c`
- 摄像头 CSI2RX + VPAC: `drivers/media/platform/ti/j721e-csi2rx/`

---

## 3. 历史踩坑与架构陷阱备忘 (Gotchas)

1. **GPIO 中断 / DMA 申请失败 (`-EBUSY` / `-ENODEV` -> TISCI RM 资源分区坑)**:
   - AM62Ax 的 GPIO Bank 中断路由器（GPIOMUX_INTRTR）和 DMA Ring/Channel 在 `tiboot3.bin` 打包的 **Boardcfg (`rm-cfg.yaml`)** 中被静态划分给了不同核心（A53 Linux、MCU R5、DM R5、C7x DSP）。
   - 如果 Linux 下某个 GPIO 能正常读写电平，但 `request_irq` 报错失败，99% 是该 GPIO Bank 的中断路由资源在 `rm-cfg` 中未分配给 A53 Host ID（`A53_2`）！
2. **异构多核内存保留区 (`reserved-memory`) 冲突**:
   - AM62Ax 运行着 DM R5F、MCU R5F 以及 C7x+MMA AI 加速核（EdgeAI / `ti-vision-apps`），DTS 中有大量精确对齐的 `reserved-memory`（IPC Vring + Firmware Carveout + EdgeAI DMA-BUF Heaps）。
   - **严禁随意移动或删除** DM R5 和 C7x 的 Carveout 物理地址！若板卡将公版 4GB DDR 裁剪为 1GB/2GB，必须同步修改 **Linux DTS `reserved-memory`** 与 **R5/C7x 固件侧的 Linker Memory Map**，否则开机必触发防火墙异常或 Kernel Panic。
3. **McASP 音频调试必查项**:
   - DTS 中的 `serial-dir = < ... >` 数组元素个数**必须等于**该 McASP 实例硬件拥有的 Serializer 总数（未使用的通道填 `0`，TX 填 `1`，RX 填 `2`），少填或错位会导致数据发到错误引脚。
   - 若使用 SoC 输出主时钟（MCLK）给外部 Codec，一般优先使用独立的 `AUDIO_REFCLK0/1` 引脚（需检查 `CTRL_MMR` 时钟源路由），或者正确配置 McASP 的 `AHCLKX` 分频。
4. **外设被其他异构核占用冲突**:
   - 在 Linux DTS 中使能某个 UART/I2C/CAN/CSI 节点前，必须确认它没有被 MCU R5、DM R5 固件或 EdgeAI RTOS 占用，否则 TISCI 会在 probe 阶段拒绝上电（报 `ti_sci_pm_domains: Failed to request device`）。
