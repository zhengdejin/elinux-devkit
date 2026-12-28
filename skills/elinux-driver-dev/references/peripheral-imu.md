# IMU（惯性测量单元）驱动开发参考

> 本文件由 elinux-driver-dev skill 按需读取。寄存器 / 时序均为占位值，必须按芯片 datasheet 修改。
> 适用：6 轴 IMU（Bosch BMI160/BMI270、ST LSM6DSO/LSM6DSR、TDK ICM-42688-P/ICM-20602）、3 轴加速度计（BMA456、ADXL345、KX022）、陀螺仪（BMG160、SCC2230）、高精度 SPI IMU（ADIS16470/16495）。

## 1. 架构与切入点

IMU 归属 **IIO（Industrial I/O）子系统**。

| 要做的事 | 代码位置 | API |
|---|---|---|
| 注册 IIO 设备 | `drivers/iio/imu/<vendor>/` | `devm_iio_device_alloc` + `devm_iio_device_register` |
| 通道定义 | 驱动 | `iio_chan_spec`（`IIO_ACCEL` / `IIO_ANGL_VEL` / `IIO_TEMP`） |
| 触发缓冲（FIFO→ring buffer） | 驱动 | `devm_iio_triggered_buffer_setup` |
| 数据就绪中断 | 驱动 | `iio_trigger` + `request_irq` |
| 采样频率 / 量程 | `iio_info` | `.read_raw` / `.write_raw` |
| 安装方向 | DT | `mount-matrix` → `iio_read_mount_matrix` |
| 用户态读取 | 工具 | `iio_readdev`、`iio_generic_buffer`、libiio |

**原则：** 主线 IIO 已覆盖绝大多数消费级 IMU（`bmi160`、`bmi270`、`st_lsm6dsx`、`inv_icm42600`、`adis16480`）。优先复用主线驱动 + 正确的 DT；只有厂商私有融合算法（如 TDK 的 FIR 等）才考虑用户态处理。

## 2. 设备树

```dts
&spi1 {
    imu@0 {
        compatible = "invensense,icm42688";     /* 或 bosch,bmi270 / st,lsm6dso */
        reg = <0>;
        spi-max-frequency = <10000000>;
        vdd-supply = <&vdd_3v3>;
        vddio-supply = <&vddio_1v8>;
        interrupt-parent = <&gpio2>;
        interrupts = <7 IRQ_TYPE_EDGE_RISING>;
        interrupt-names = "INT1";               /* 有的芯片有 INT1/INT2 */
        /* 板级安装方向：3x3 旋转矩阵，按结构而定 */
        mount-matrix = "0", "-1", "0",
                       "1",  "0", "0",
                       "0",  "0", "1";
    };
};
```

- **`mount-matrix` 是 IMU 最常被忽略的属性**：芯片贴片方向与产品坐标不一致时，不写它算出来的姿态就是错的。
- I2C 接口时把 `reg` 换成 I2C 地址、`spi-max-frequency` 去掉即可。
- 高精度 ADIS 系列（ADIS16470）还需要 `spi-cpha`/`spi-cpol` 与更低的 `spi-max-frequency`（通常 ≤ 2MHz）。

## 3. 驱动骨架

```c
static int icm42600_read_raw(struct iio_dev *indio_dev,
                             struct iio_chan_spec const *chan,
                             int *val, int *val2, long mask)
{
    struct icm42600_data *data = iio_priv(indio_dev);
    int ret;

    switch (mask) {
    case IIO_CHAN_INFO_RAW:
        ret = iio_device_claim_direct_mode(indio_dev);
        if (ret)
            return ret;
        ret = icm42600_read_accel(data, chan->scan_index, val);
        iio_device_release_direct_mode(indio_dev);
        if (ret)
            return ret;
        return IIO_VAL_INT;
    case IIO_CHAN_INFO_SCALE:
        /* 量程换算：±16g → 16 * 2 * 9.80665 / 32768 (m/s²) */
        *val = 0;
        *val2 = icm42600_accel_scale[data->accel_range];
        return IIO_VAL_INT_PLUS_NANO;
    case IIO_CHAN_INFO_SAMP_FREQ:
        *val = icm42600_odr_to_hz(data->accel_odr);
        return IIO_VAL_INT;
    default:
        return -EINVAL;
    }
}

static const struct iio_info icm42600_info = {
    .read_raw  = icm42600_read_raw,
    .write_raw = icm42600_write_raw,
    .validate_trigger = icm42600_validate_trigger,
};

static irqreturn_t icm42600_irq_thread(int irq, void *private)
{
    struct iio_dev *indio_dev = private;
    struct icm42600_data *data = iio_priv(indio_dev);

    /* 读 FIFO 水位线并批量搬数据到 ring buffer */
    icm42600_fifo_flush(data);
    iio_trigger_poll_nested(data->trig);
    return IRQ_HANDLED;
}
```

**要点：**
- 使用**触发缓冲**（triggered buffer）时，DRDY 中断只做 `iio_trigger_poll_nested`；数据搬运在 trigger handler 里做，并用 `iio_push_to_buffers_with_timestamp()` 带时间戳。
- 高 ODR（≥ 1kHz）场景必须用 FIFO + watermark，不要每个采样一个中断。
- 读取 raw 与 buffer 不能并发：用 `iio_device_claim_direct_mode` 互斥。

## 4. 常见坑

| 症状 | 原因 | 解决 |
|---|---|---|
| 姿态/方向明显错 | `mount-matrix` 没写或写错 | 按结构图纸算旋转矩阵；用“静止放平 Z≈+1g”验证 |
| 数据偶发错位 / 丢点 | FIFO 溢出（watermark 太大、读得太慢） | 降 watermark；提高 `spi-max-frequency`；用 `iio_readdev -b N` 批量读 |
| 中断从不触发 | INT 脚极性反（push-pull vs open-drain）；INT1/INT2 映射错 | DT `interrupts` 触发边沿与芯片 `INT_CONFIG` 寄存器同时核对 |
| SPI 读全 0 / 全 FF | CPHA/CPOL 错；CS 建立时间不足 | 按 datasheet 设 `spi-cpha`/`spi-cpol`；降 SPI 频率 |
| 量程 / ODR 设置不生效 | 没等芯片模式切换完成就读 | 切量程后 `fsleep()` ≥ datasheet 的启动时间 |
| 温度漂移大 | 没做 bias 校准 | 用户态做零偏校准；或用芯片内建校准寄存器 |
| suspend 后数据冻结 | 芯片进了低功耗模式，resume 没恢复 ODR | resume 重写 config 寄存器 |
| 时间戳与数据不对应 | 用 `iio_push_to_buffers` 而非 `_with_timestamp` | 用带时间戳版本；检查 `iio_device_attach_buffer` 的 timestamp 位 |
| I2C 模式下 MAD/WHO_AM_I 读错 | I2C 地址 7bit vs 8bit 混淆 | `i2cdetect` 核对；DT 用 7bit |

## 5. 调试命令

```bash
iio_info                                   # 列出所有 IIO 设备与通道
cat /sys/bus/iio/devices/iio:device0/in_accel_x_raw
cat /sys/bus/iio/devices/iio:device0/in_accel_scale
cat /sys/bus/iio/devices/iio:device0/mount_matrix   # 核对安装矩阵
iio_readdev -b 256 -s 1000 iio:device0     # 批量读 buffer
iio_generic_buffer -a -N 0 -c 100          # 触发缓冲读
cat /sys/bus/iio/devices/iio:device0/buffer/watermark
```

## 6. 评审 checklist（IMU 专项）

- [ ] `mount-matrix` 与结构装配方向一致
- [ ] DRDY 中断极性 / INT 引脚映射正确，线程化处理
- [ ] FIFO watermark 与读取速率匹配，避免溢出
- [ ] 量程 / ODR 切换后有足够建立时间
- [ ] buffer 读取用 `iio_push_to_buffers_with_timestamp`
- [ ] raw 直读与 buffer 互斥（`claim_direct_mode`）
- [ ] suspend/resume 恢复全部配置
