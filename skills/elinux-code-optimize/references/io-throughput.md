# I/O 吞吐优化

## 1. 指标与口径

| 指标 | 含义 | 工具 |
|---|---|---|
| 带宽（MB/s） | 顺序吞吐 | `dd`/`fio`、`iostat -x` |
| IOPS | 随机小 I/O 次数 | `fio` randread/randwrite |
| 延迟（await） | 单 I/O 平均等待 | `iostat -x`（await、r_await、w_await） |
| iowait | CPU 等 I/O 占比 | `top`/`mpstat`（高 iowait ≠ 存储慢，需结合队列深度） |
| 队列深度 | 在途 I/O 数 | `iostat -x` aqu-sz |

口径确认：顺序/随机、块大小、读写比、队列深度、文件系统/裸设备、缓存是否计入。**fio 参数不同结论不可比。**

## 2. 测量

```bash
iostat -x 1 > iostat.log &          # 采集期间跑负载
# 标准负载（示例：4k 随机读，队列深度 32，60s）
fio --name=randread --rw=randread --bs=4k --iodepth=32 --numjobs=1 \
    --runtime=60 --time_based --direct=1 --filename=/dev/mmcblk0p3 \
    --output-format=json > fio.json
# 块层轨迹（怀疑调度/合并问题时）
blktrace -d /dev/mmcblk0 -o - | blkparse -i - > blktrace.log
```

回传：iostat.log、fio.json、负载描述、存储介质型号（eMMC/SD/NAND/USB）。

## 3. 分层定位

```
应用 → 文件系统 → 块层（调度/合并） → 驱动（DMA/中断） → 介质
```

| 层 | 瓶颈特征 | 对策 | 级别 |
|---|---|---|---|
| 应用 | 同步小 I/O、频繁 fsync | 批处理、异步 I/O（io_uring）、减少 fsync（评估可靠性） | 应用侧 |
| 文件系统 | 日志开销、碎片 | 挂载选项（noatime、data=writeback 评估风险）、f2fs（flash）、只读根+overlay | 配置级 |
| 块层 | 调度器不当、合并率低 | NVMe/多队列用 `none`；旋转/慢介质 `mq-deadline`；读ahead 调整（`blockdev --setra`） | 配置级 |
| 驱动 | 单队列 PIO、中断每包、无 DMA | DMA + 描述符环、中断合并、批处理完成；见 dma-and-memory.md | 架构级（G2） |
| 介质 | 达到介质上限 | 换介质/接口（SD→eMMC HS400）；fio 裸设备对比确认上限 | 硬件 |

**先测介质上限**（裸设备 fio），再测文件系统层，差值才是软件可优化空间。

## 4. 驱动数据路径要点

| 手段 | 说明 | 风险 |
|---|---|---|
| DMA 替代 PIO | 大块传输必备 | cache 一致性、缓冲对齐（dma-and-memory.md） |
| 描述符环 + 批完成 | 减少中断次数 | 环大小与延迟权衡 |
| 中断合并 | 网络/存储通用 | 延迟上升（irq-latency.md 权衡） |
| 零拷贝 | 用户态直达 DMA 缓冲 | 生命周期与校验（userspace-interfaces.md 第 5 节） |
| 多队列 | 多核并行提交 | 锁与 per-cpu 设计（concurrency-pitfalls.md） |

## 5. 常见误区

| 误区 | 事实 |
|---|---|
| dd 测吞吐 | dd 默认块小、含缓存；用 fio + direct=1 |
| iowait 高就优化存储 | 可能是 CPU 侧提交慢；看 aqu-sz 与 await 分解 |
| 调度器换 none 一定快 | 慢介质上 none 可能更差；实测对比 |
| 关 journal 提吞吐 | 掉电可靠性下降；必须用户确认风险 |
| 缓存命中当真实吞吐 | direct=1 或清缓存后测 |

## 6. 检查清单

- [ ] fio 参数口径记录完整（bs/rw/iodepth/direct/介质）
- [ ] 介质上限已测，软件空间已量化
- [ ] 分层定位有证据（iostat/blktrace/fio 对比）
- [ ] 可靠性相关改动（fsync/journal）经用户确认
- [ ] 验证同参数 fio，带宽/IOPS/延迟三指标 + CPU 占用