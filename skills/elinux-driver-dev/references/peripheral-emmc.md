# eMMC 驱动开发参考

> 本文件由 elinux-driver-dev skill 按需读取。时序 / 频率均为占位值，必须按 eMMC datasheet 与 SoC BSP 修改。
> 适用：eMMC 4.5+/5.0/5.1（HS200、HS400、HS400 Enhanced Strobe），SDIO/SD 卡共用的 MMC host 控制器（sdhci-of-*、dw_mmc、meson-gx、sunxi-mmc、sdhci-msm、sdhci-am654、rockchip sdhci）。

## 1. 架构与切入点

```
块层（mmcblk0 / mmcblk0boot0 / mmcblk0rpmb）
        │
   MMC core（drivers/mmc/core/）──► 块设备（drivers/mmc/core/block.c）
        │
   MMC host 驱动（drivers/mmc/host/<so>.c）──► eMMC 芯片
```

eMMC **不需要单独的设备驱动**：eMMC 芯片由 MMC core 统一管理，Linux 侧的工作是**把 host 控制器驱动配对、把 DT 写对**，让芯片协商到最高总线模式。

| 要做的事 | 代码位置 | API |
|---|---|---|
| host 控制器 probe | `drivers/mmc/host/<so>.c` | `sdhci_pltfm_init` / `dw_mci_probe` |
| 总线模式协商 | MMC core | 根据 DT `mmc-hs200-1_8v` 等能力自动协商 |
| 分区访问 | `drivers/mmc/core/block.c` | `mmcblk0boot0/1`、`mmcblk0rpmb` |
| 调谐（HS200/HS400） | host 驱动 `.execute_tuning` | `sdhci_execute_tuning` / `dw_mci_execute_tuning` |
| 省电 / 休眠 | MMC core | `mmc_suspend_host` / `mmc_resume_host` |
| 缓存 / 可靠写入 | MMC core | `mmc_flush_cache`、` reliable_write` |

**原则：** 能用主线 host 驱动就不要用 BSP 私有分支；eMMC 问题大多是 **DT 能力位、pinctrl 状态、vqmmc 1.8V 切换** 的问题，不是驱动 bug。

## 2. 设备树

```dts
&sdhci {
    status = "okay";
    bus-width = <8>;
    non-removable;                       /* eMMC 焊死，必写 */
    no-sd;                               /* 只用 eMMC 时关掉 SD 协商，加快启动 */
    max-frequency = <200000000>;         /* HS400 最高 200MHz */

    mmc-hs200-1_8v;                      /* HS200：1.8V I/O，200MHz SDR */
    mmc-hs400-1_8v;                      /* HS400：8bit DDR，需 strobe */
    mmc-hs400-enhanced-strobe;           /* HS400 Enhanced Strobe */
    cap-mmc-highspeed;
    mmc-ddr-1_8v;

    /* HS400 的驱动强度类型（A~D），按走线与信号质量调；不写则用芯片默认 */
    fixed-emmc-driver-type = /bits/ 8 <MMC_SET_DRIVER_TYPE_D>;

    vmmc-supply = <&vdd_3v3>;
    vqmmc-supply = <&vddio_1v8>;         /* 1.8V 切换由 MMC core 控制 */

    /* 高速模式需要独立 pinctrl 状态 */
    pinctrl-names = "default", "state_200mhz";
    pinctrl-0 = <&emmc_bus8>;
    pinctrl-1 = <&emmc_bus8_200mhz>;

    /* 休眠时不重新初始化（部分 SoC） */
    keep-init-in-suspend;
};
```

> `no-mmc` 会禁掉 MMC（即 eMMC）协议——**eMMC 项目千万别加**；`no-sd` / `no-sdio` 才是关 SD/SDIO 协商。

**HS 模式能力位速查：**

| 模式 | 必须的 DT 属性 | 时钟 | I/O 电压 |
|---|---|---|---|
| DDR52 | `mmc-ddr-1_8v` | 52MHz DDR | 1.8V |
| HS200 | `mmc-hs200-1_8v` | 200MHz SDR | 1.8V |
| HS400 | `mmc-hs400-1_8v` + strobe | 200MHz DDR | 1.8V |
| HS400 ES | 上一行 + `mmc-hs400-enhanced-strobe` | 200MHz DDR | 1.8V |

## 3. host 驱动要点

```c
/* 调谐：HS200/HS400 在切换总线模式时必须执行 */
static int sdhci_dwcmshc_execute_tuning(struct mmc_host *mmc, u32 opcode)
{
    struct sdhci_host *host = mmc_priv(mmc);
    int ret;

    /* 多数 SoC 的 tuning 实现在 BSP 的 host 驱动里，用 hw tuning 或 sw tuning */
    ret = sdhci_execute_tuning(mmc, opcode);
    if (ret) {
        dev_err(mmc_dev(mmc), "tuning failed, fallback to slower mode\n");
        /* 可按 BSP 约定降速：例如回到 HS200 / DDR52 */
    }
    return ret;
}
```

- `vqmmc` 必须能切到 1.8V，否则 HS200/HS400 协商失败，退回 high speed。
- `pinctrl-1` 的高速状态通常要调 drive strength / slew rate，由 SoC 厂商决定。

## 4. 常见坑

| 症状 | 原因 | 解决 |
|---|---|---|
| 识别不到 eMMC | `no-mmc` 误加；vqmmc 没电；`bus-width` 与硬件 4/8 线不符 | 删 `no-mmc`；示波器量 vqmmc；核对 bus-width |
| 只能跑 high speed（52MHz） | HS200/HS400 位没开；vqmmc 不能切 1.8V；pinctrl 高速状态缺失 | 补 DT 能力位；`cat /sys/kernel/debug/mmc0/ios` 看当前模式 |
| HS400 偶发 CRC / 掉盘 | 走线太长 / drive strength 太强；strobe 信号质量差 | 换 `fixed-emmc-driver-type`；用示波器看 DS / strobe；必要时降到 HS200 |
| 复测后 tuning 失败 | suspend 时调谐值丢失，resume 没重做 | resume 路径重新 `execute_tuning` |
| `mmcblk0boot0` 不可写 | boot 分区默认只读 | `echo 0 > /sys/class/block/mmcblk0boot0/force_ro`，写完恢复 |
| 写入速率极低 | 没开 cache；或文件系统 mount 参数（sync） | `mmc extcsd read` 看 cache 大小；mount 加 `noatime`、去掉 `sync` |
| 突然掉电数据丢 | cache 未刷新 | 关机流程调 `mmc_flush_cache`；或用 `f2fs` / 带 FLUSH 的文件系统策略 |
| 容量比标称小 | boot 分区 / RPMB / generic purpose 分区占用 | `mmc extcsd read /dev/mmcblk0` 看 PARTITION_CONFIG |
| RPMB 不可用 | 没编 RPMB 支持（`CONFIG_MMC_BLOCK` + RPMB char 设备，或 SoC OP-TEE RPMB 路径） | 打开对应 config；`ls /dev/mmcblk0rpmb` |
| 休眠后读写出错 | `keep-init-in-suspend` 与芯片低功耗行为不匹配 | 去掉该属性，让 core 休眠时完整断电 |

## 5. 调试命令

```bash
cat /sys/kernel/debug/mmc0/ios                 # 当前时钟 / 总线宽度 / 电压 / 模式
cat /sys/class/block/mmcblk0/device/type        # MMC
cat /sys/class/block/mmcblk0/device/name
cat /sys/class/block/mmcblk0/device/preferred_erase_size
mmc extcsd read /dev/mmcblk0                    # 看 PARTITION_CONFIG / cache / HS 特性
lsblk -o NAME,SIZE,TYPE,MOUNTPOINT
fio --name=t --filename=/dev/mmcblk0 --rw=write --bs=1M --size=512M --direct=1
dmesg | grep -i -E "mmc|sdhci|dwmmc"
```

## 6. 评审 checklist（eMMC 专项）

- [ ] `non-removable`，且**没有** `no-mmc`
- [ ] HS200/HS400 能力位与芯片规格匹配
- [ ] vqmmc 1.8V 可切换
- [ ] 高速模式 pinctrl 状态存在且 drive strength 合适
- [ ] resume 重做 tuning
- [ ] 关机流程 flush cache
- [ ] boot 分区 / RPMB 访问路径按产品需求开启
