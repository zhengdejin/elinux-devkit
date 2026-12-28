# 功耗优化

## 1. 指标与口径

| 指标 | 含义 | 测量 |
|---|---|---|
| 空闲功耗 | 系统 idle 时的整机电流/功率 | 功率计/电源分析仪（最准）；板载电流传感器（INA2xx 等） |
| 负载功耗 | 典型负载下的功率 | 同上 + 负载脚本固定 |
| 休眠功耗 | suspend 状态电流 | 同上；区分 s2idle 与 deep |
| 休眠/唤醒时间 | suspend→resume 耗时 | `pm_print_times`、串口时间戳 |
| 唤醒次数 | 单位时间被唤醒次数 | `/sys/kernel/debug/wakeup_sources`、`wakeup_count` |

**软件估算（powertop）只能定方向，定量必须实测电流。** 口径确认：测哪条电源轨、什么负载、什么温度（漏电与温度相关）。

## 2. 测量

```bash
powertop --html=powertop.html          # 估算各组件贡献（需校准）
cat /sys/kernel/debug/wakeup_sources > wakeup.txt
cat /sys/devices/system/cpu/cpuidle/state*/{name,time,usage} > cpuidle.txt
cat /sys/devices/system/cpu/cpufreq/policy0/stats/time_in_state > freq.txt
# 休眠路径耗时
echo 1 > /sys/power/pm_print_times
echo mem > /sys/power/state            # 或 rtcwake -m mem -s 10
dmesg > suspend.log
# runtime PM 状态
for d in /sys/bus/platform/devices/*/power/runtime_status; do echo "$d: $(cat $d)"; done
```

回传：电流实测数据（空闲/负载/休眠）、powertop.html、wakeup.txt、cpuidle/freq 统计、suspend.log。

## 3. 功耗来源分类与对策

| 来源 | 证据 | 对策 | 级别 |
|---|---|---|---|
| CPU 频率偏高 | time_in_state 集中在高频；governor 激进 | schedutil/conservative；负载敏感场景权衡（cpu-perf.md） | 配置级 |
| CPU 不进深度 idle | cpuidle 浅状态 usage 占比高；中断频繁 | 减少唤醒源；中断合并；评估 idle 退出延迟代价（irq-latency.md） | 配置级 |
| 外设未 runtime suspend | runtime_status 常 active | 驱动 runtime PM 完善（driver-dev power-management.md）；autosuspend 延时调优 | 代码级 |
| 唤醒源过多 | wakeup_sources 计数增长快 | 关闭不必要 wakeup（`echo disabled > .../power/wakeup`）；网络 WoL 按需 | 配置级 |
| 中断风暴 | 某 IRQ 计数异常增长 | 修驱动（电平中断未清源等，bug-pattern-library）；这是 bug | 修复 |
| 显示/背光 | 显示子系统 active | 背光 PWM 降亮度、DPMS、panel 自刷新 | 配置/代码级 |
| 休眠漏电 | deep 电流仍高 | 检查 suspend 时未断电的轨/未进复位的外设；GPIO 漏电（上下拉配置）；逐个 regulator 排查 | 代码级 |
| s2idle vs deep | s2idle 电流高于 deep | 平台支持 deep（suspend-to-RAM）时优先；固件配合 | 架构级（G2） |
| 网络持续活动 | 网卡中断/流量 | 批处理、EEE（节能以太网，评估延迟）、WoL 替代常开 | 配置级 |

## 4. 休眠路径优化

- `pm_print_times` 找出 suspend/resume 耗时最大的设备 → 该驱动回调优化（去长延时、并行化 `async_suspend`）
- 休眠失败/反复唤醒：`wakeup_sources` 的 `active_count`/`wakeup_count` 定位；`/sys/power/wakeup_count` 竞态处理
- 唤醒时间敏感场景：限制深度 idle、保留部分时钟（与功耗权衡，用户拍板）

## 5. 权衡矩阵（多指标诉求时用）

| 手段 | 功耗 | 延迟 | 吞吐 |
|---|---|---|---|
| 降频/conservative | ↓ | ↑ | ↓ |
| 深度 idle | ↓ | ↑（退出延迟） | — |
| 中断合并 | ↓ | ↑ | ↑（批处理） |
| runtime PM 激进 autosuspend | ↓ | ↑（resume 延迟） | — |
| 关唤醒源 | ↓ | 功能受限 | — |

**每个方案在报告中标注对其他指标的影响**；冲突时列取舍让用户确认（G2）。

## 6. 常见误区

| 误区 | 事实 |
|---|---|
| powertop 瓦数当实测 | 估算值，定量靠电流实测 |
| 只看 CPU 功耗 | 外设/显示/漏电常是大头 |
| 休眠电流高怪内核 | 先排硬件：GPIO 配置、未断电轨、上拉电阻 |
| 关所有 wakeup | 产品功能（按键/网络唤醒）需要保留；列清单确认 |

## 7. 检查清单

- [ ] 电流实测数据（空闲/负载/休眠），口径记录
- [ ] 来源分类有证据（sysfs 统计/唤醒计数）
- [ ] 权衡矩阵随方案输出
- [ ] 休眠路径改动有 suspend/resume 循环回归（rtcwake ×100）
- [ ] 验证含功耗、唤醒时间、功能（唤醒源可用）