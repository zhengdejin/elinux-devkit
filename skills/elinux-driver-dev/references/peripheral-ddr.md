# DDR 驱动开发参考

> 本文件由 elinux-driver-dev skill 按需读取。时序 / 频率 / 驱动强度均为占位值，必须按 DDR datasheet 与 SoC BSP 修改。
> 适用：DDR3/DDR3L/DDR4/LPDDR4/LPDDR4X/LPDDR5 的板级bring-up 与稳定性调试，以及 Linux 侧的 devfreq / EDAC / 内存布局。

## 1. 架构与切入点

**DDR 没有传统意义上的 Linux 设备驱动**——初始化（_training_）发生在 BootROM / SPL / U-Boot / TF-A 阶段，Linux 看到的只是"一块可用内存"。Linux 侧的工作是：

| 要做的事 | 代码位置 | API / 节点 |
|---|---|---|
| DDR 初始化与 training | SPL / U-Boot（Rockchip `ddrbin`、NXP `ddr_init`、TI `k3-ddrss`、Allwinner `mctl`） | 厂商专有，**不在 Linux 里** |
| 内存大小与布局 | DT `memory@0`、`reserved-memory` | `/proc/iomem`、`/proc/meminfo` |
| ECC 错误检测 | `drivers/edac/`（synopsys、altera 等 DDR 控制器） | `edac-utils`、`/sys/devices/system/edac/` |
| 动态调频（DVFS） | `drivers/devfreq/`（如 Rockchip `rk3399-dmc`、`rockchip,dfi`） | `/sys/class/devfreq/dmc/` |
| 休眠自刷新 | SoC PM 驱动 | `mem` suspend 路径 |
| 压力与完整性测试 | 用户态 | `memtester`、`stress-ng --vm`、`memtest` |

**原则：** DDR 不稳定（随机崩溃、偶发 ECC、高温死机）**九成是硬件 / training 问题**，不要在 Linux 驱动里绕。Linux 侧能做的是：正确描述内存、开 EDAC、限制 DVFS 频率点、提供复现手段。

## 2. 设备树

```dts
/ {
    memory@0 {
        device_type = "memory";
        /* 按 SoC 的 DDR 基址与大小填；多通道 / 非 0 起始时拆成多个节点 */
        reg = <0x0 0x0 0x0 0x80000000>;   /* 2GB，从 0 开始 */
    };

    reserved-memory {
        #address-cells = <2>;
        #size-cells = <2>;
        ranges;

        /* 给 Cortex-M / DSP / 固件留的内存 */
        rpm_msg_ram: rpm-msg-ram@0x778000 {
            reg = <0x0 0x778000 0x0 0x8000>;
            no-map;
        };

        cma_region: cma@0x60000000 {
            compatible = "shared-dma-pool";
            reusable;
            reg = <0x0 0x60000000 0x0 0x10000000>;   /* 256MB CMA */
        };
    };
};

/* Rockchip 风格的 DDR DVFS：DFI 监测 + DMC devfreq */
&dfi {
    status = "okay";
    operating-points-v2 = <&dmc_opp_table>;
};

dmc_opp_table: dmc-opp-table {
    compatible = "operating-points-v2";
    opp-1200000000 { opp-hz = /bits/ 64 <1200000000>; opp-microvolt = <900000>; };
    opp-1416000000 { opp-hz = /bits/ 64 <1416000000>; opp-microvolt = <950000>; };
};

&dmc {
    status = "okay";
    center-supply = <&vdd_center>;
    operating-points-v2 = <&dmc_opp_table>;
    /* 频率点越激进，对 training / 温度要求越高 */
};
```

- `memory@0` 节点由 bootloader 传递（`mem=` 或 DT fixup），**不要手写错**。
- `reserved-memory` 给固件 / DSP / CMA 用的区域必须 `no-map` 或 `reusable` 语义正确。
- 64 位平台 DMA 超过 4GB 要有 `dma-ranges`；没有 IOMMU 的外设（如 SDIO、USB）访问高地址会出错。

## 3. DDR training 问题速查（bring-up 阶段）

| 现象 | 可能原因 | 排查 |
|---|---|---|
| U-Boot 卡死在 DDR init | 颗粒型号未识别；training 失败 | 换颗粒 / 降频；查 BSP 的 `ddrbin` 参数或 `ddr_init` 日志 |
| 容量识别不对 | rank / 位宽 / 行列地址配置错 | 核对原理图与颗粒 datasheet |
| 高温下偶发崩溃 | 颗粒温度等级不够；training margin 小 | 用厂商 margin test；降 DVFS 最高频率 |
| 跑 `memtester` 报错 | 走线 / ODT / drive strength 不匹配 | 让硬件调整 ODT；软件降频或改 drive strength |
| ECC CE/UE | 单比特干扰（CE 正常）、硬件故障（UE） | 开 EDAC 监控；UE 应触发 panic |
| 多核并发时崩溃 | DDR 带宽不足 / 调度饥饿 | 降负载；检查 DVFS 升频延迟 |
| Linux 启动后内存少了 | `mem=` 截断；`reserved-memory` 占用 | `cat /proc/iomem` 看分配 |

## 4. 常见坑（Linux 侧）

| 症状 | 原因 | 解决 |
|---|---|---|
| 随机段错误 / 死机 | DDR 在最高频率点不稳 | 锁定 DVFS 到稳定频点；修 training |
| EDAC 没数据 | `CONFIG_EDAC` 未开或 DTS 节点缺失 | 开 `CONFIG_EDAC_*`；补 DT |
| suspend 后内存内容变 | DDR 未进 self-refresh | 检查 PM 驱动 `mem` 路径 |
| CMA 分配失败 | `cma=` 太小 / 碎片 | 加大 CMA；或用 `dma_alloc_coherent` 替代 |
| 设备 DMA 到高地址失败 | 无 IOMMU 的外设访问 >4GB | 用 `dma-ranges` 限制；或加 IOMMU |
| 高负载时延迟抖动 | DVFS 频繁切换 | 用 `devfreq` governor `performance` / `powersave` 锁定 |
| 启动参数 `mem=` 导致 CMA 失败 | 截断后内存不够 | 去掉 `mem=` 或调整 |

## 5. 调试命令

```bash
cat /proc/iomem                            # 物理内存布局
cat /proc/meminfo | grep -i -E "memtotal|cma"
cat /sys/devices/system/edac/mc/mc0/ce_count ue_count 2>/dev/null
cat /sys/class/devfreq/dmc/cur_freq        # 当前 DDR 频率
cat /sys/class/devfreq/dmc/trans_stat      # 频点切换统计
memtester 512M 3                           # 用户态压测（需留够内存）
stress-ng --vm 4 --vm-bytes 80% --vm-method all -t 10m
dmesg | grep -i -E "ddr|edac|devfreq|dmc"
```

硬件辅助：示波器 / VNA 看 DQ/DQS 眼图、ODT、Vref；厂商 training 工具的 margin 测试。

## 6. 评审 checklist（DDR 专项）

- [ ] `memory@` 节点与实际容量 / 基址一致
- [ ] `reserved-memory` 的 `no-map` / `reusable` 语义正确
- [ ] 高地址 DMA 场景有 `dma-ranges` 或 IOMMU
- [ ] EDAC 已启用并有 CE/UE 处理策略
- [ ] DVFS 频点经温度 / 压力验证，最坏情况稳定
- [ ] suspend 进 self-refresh，resume 恢复
- [ ] 启动参数 `mem=` / `cma=` 与产品需求匹配
