# 车载 A2B（Automotive Audio Bus）驱动开发参考

> 本文件由 elinux-driver-dev skill 按需读取。寄存器 / 节点地址均为占位值，必须按 ADI 文档修改。
> 适用：Analog Devices A2B 总线——主节点 AD242x/AD2425（AD2428/AD2429/AD2426）在车机侧，从节点分布在功放、座椅麦克风、HUD、RNC（路噪消除）等位置。

## 1. 架构与切入点

A2B 用**一根非屏蔽双绞线**承载音频 + 控制 + 供电（可选），菊花链最多 10 个节点，总线速率最高 50 Mbps，主节点提供 SYNC（帧同步）。

```
SoC（车机）──I2S/TDM──► A2B master（AD242x）═══ UTP ═══► slave1 ═══► slave2 ═══► ...
                              │ I2C 控制                             │ I2C over A2B（透传到 SoC）
                              │                                      └─ 本地 codec / 麦克风阵列 / 功放
                         Linux A2B 驱动
```

| 要做的事 | 代码位置 | API |
|---|---|---|
| 主节点注册 | ADI out-of-tree 驱动（`linux-a2b`，analogdevicesinc） | `a2b_bus` + `a2b_node` |
| 发现从节点 | 驱动 probe / 用户态 `a2bmsg` | `A2B_IOC_DISCOVER` |
| 节点配置下发 | SigmaStudio 生成的 bus 配置（`.c`/`.bin`） | firmware 加载或编译进驱动 |
| 音频通路 | ASoC component（DAI） | `snd_soc_dai_driver`（TDM） |
| 从节点 I2C 访问 | A2B 虚拟 I2C 适配器 | `i2c_transfer` → A2B 透传 |
| 中断 / 故障 | `INTB` 线 | IRQ + `A2B_IOC_GET_...` |

**原则：** A2B **不是** Linux 主线子系统，必须使用 ADI 官方 out-of-tree 驱动或厂商 BSP 集成版。音频参数（采样率、slot 数、downstream/upstream 带宽）由 **SigmaStudio 工程决定**，驱动只是执行者——调音/改拓扑改 SigmaStudio 工程，不要在 Linux 侧硬编码。

## 2. 设备树（ADI 驱动约定）

```dts
&a2b0 {
    status = "okay";
    compatible = "adi,a2b-master";              /* 具体 compatible 以所用驱动版本为准 */
    reg = <0x68>;                                /* 主节点 I2C 地址 */
    interrupt-parent = <&gpio3>;
    interrupts = <5 IRQ_TYPE_EDGE_FALLING>;      /* INTB */
    reset-gpios = <&gpio3 6 GPIO_ACTIVE_LOW>;
    vdd-supply = <&a2b_3v3>;

    /* 从节点描述：地址、发现超时、供电方式 */
    a2b-slave@0 {
        reg = <0>;                                /* 节点序号 */
        vendor = <0x0283>;                        /* ADI vendor id */
        product = <0x0276>;                       /* AD2428 等 */
        #address-cells = <1>;
        #size-cells = <0>;
        /* 从节点本地 codec（如麦克风阵列、功放）挂在这个虚拟 I2C 总线上 */
        codec@4c {
            compatible = "adi,adau7002";
            reg = <0x4c>;
        };
    };
};
```

- 具体 `compatible` / 属性名**随驱动版本变化**，以 ADI 发布的 `linux-a2b` 文档为准。
- 从节点的 I2C 子设备在发现后出现在虚拟 I2C 适配器上（`i2c-N`），不是主节点的物理 I2C。
- 节点**供电方式**（总线供电 vs 本地供电）决定总线电流预算，DT 必须如实反映。

## 3. 软件流程

```
probe
 ├─ 请求 INTB IRQ / reset / regulator
 ├─ 初始化主节点寄存器（clock、SYNC、I2S/TDM 格式）
 ├─ 加载 bus 配置（firmware / SigmaStudio .c）
 └─ 发现（discover）：逐节点 reset → 读 ID → 分配地址 → 下发配置
      └─ 每个节点：设置 A2B 控制寄存器、I2C 透传使能、IRQ 使能
            └─ 注册 ASoC DAI（TDM N slot）
```

## 4. 常见坑

| 症状 | 原因 | 解决 |
|---|---|---|
| 发现不到从节点 | 线缆断 / 极性反 / 终端匹配缺失；从节点未供电 | 先量 UTP 通断与终端电阻；`a2bmsg discover` 看超时位置 |
| 某个节点随机掉 | 总线供电预算不够（功放类节点电流大） | 节点改本地供电；或减节点 |
| 音频有周期性爆音 | SYNC 抖动；BCLK 与采样率不匹配 | 示波器量 SYNC；核对 SigmaStudio 工程采样率 |
| 所有麦克风无声 | TDM slot 映射错；从节点 codec 未配置 | 用 SigmaStudio 确认 slot；检查虚拟 I2C 上的 codec 是否 probe |
| 主节点 IRQ 风暴 | 中断没清（`INTB` 需要读 `INTTYPE` 清） | 中断处理读清寄存器 |
| suspend 后 A2B 失效 | 主节点断电，resume 没重新 discover | resume 重走 probe 流程 |
| 多 master 同步问题 | 各 master 的 SYNC 源不一致 | 用同一 SYNC 源或硬件同步 |
| 改采样率后不通 | 配置与 SigmaStudio 工程不一致 | 重新导出工程配置，不要手改寄存器 |
| 音频延迟大 | downstream/upstream 带宽不够，slot 太多 | 减 slot / 降采样率；RNC 场景考虑专用通路 |

## 5. 调试命令

```bash
i2cdetect -y <a2b-virtual-bus>             # 虚拟总线看从节点 codec
a2bmsg discover / a2bmsg dump               # ADI 工具：发现 / 寄存器 dump
cat /proc/asound/cardX/pcm0p/sub0/hw_params
dmesg | grep -i a2b
cat /sys/kernel/debug/a2b/...               # 视驱动
```

硬件辅助：示波器量 SYNC、BCLK、UTP 上的差分信号；红外热像看总线供电节点功耗。

## 6. 评审 checklist（A2B 专项）

- [ ] 节点拓扑与 SigmaStudio 工程一致（节点数、地址、供电方式）
- [ ] 总线供电电流预算满足全部从节点
- [ ] SYNC 源唯一且稳定
- [ ] 中断处理清 `INTTYPE`，避免 IRQ 风暴
- [ ] resume 重走 discover 流程
- [ ] 虚拟 I2C 上的从节点 codec 有 DT 描述
- [ ] 采样率 / slot 数与车机侧 I2S 配置一致
