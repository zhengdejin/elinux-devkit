# Audio Codec & PA（音频编解码器与功放）驱动开发参考

> 本文件由 elinux-driver-dev skill 按需读取。寄存器 / 时序均为占位值，必须按芯片 datasheet 修改。
> 适用：I2S/PCM/TDM 接口的 audio codec（TI TLV320AIC3100/TLV320AIC32x4、Cirrus WM8960/WM8994/CS42L51、Realtek RT5640/RT5651、ES8311/ES8388、Nau88L25、MAX98090）；D 类功放（TI TAS2563/TAS2770、Analog MAX98357A/MAX98927、NXP TFA98xx、AWINIC AW8737/AW8826）。

## 1. 架构与切入点

ALSA SoC（ASoC）三层：**machine**（板级，把 CPU DAI 与 codec DAI 连起来）、**platform**（CPU 侧 DAI，如 I2S 控制器）、**codec**（芯片侧）。

```
userspace（aplay / arecord / PipeWire / tinyalsa）
       │ ALSA core
   ASoC machine driver（sound/soc/generic/simple-card.c 或 板级 machine）
       │
   ┌───┴────┐
  CPU DAI   codec DAI（sound/soc/codecs/<codec>.c）──► PA（功放 codec 或 GPIO 使能）
  (I2S/TDM)        DAPM widgets / controls / routes
```

| 要做的事 | 代码位置 | API |
|---|---|---|
| 声卡注册 | DT `simple-audio-card` / `audio-graph-card` | 无需代码 |
| codec 寄存器访问 | `sound/soc/codecs/<codec>.c` | regmap + `snd_soc_component_init_regmap` |
| DAI 配置 | codec 驱动 | `snd_soc_dai_driver`（`.hw_params`、`.set_fmt`、`.set_sysclk`） |
| 电源管理（DAPM） | codec 驱动 | `SND_SOC_DAPM_*` widget + route |
| 音量 / 开关 | codec 驱动 | `SOC_SINGLE_TLV` / `SOC_DOUBLE_R_TLV` |
| PA 使能 | machine 或 PA codec | `snd_soc_dapm_gpio` 或 PA 驱动 |
| 耳机检测 | codec 驱动 | `snd_soc_jack` + GPIO / JD |

**原则：** 新板优先用 **`simple-audio-card` / `audio-graph-card`**，零代码出声卡；codec 本身若主线已有驱动就直接用。只有 I2S 路由复杂（多 codec、TDM 多声道）才写 machine driver。

## 2. 设备树

```dts
sound: sound {
    compatible = "simple-audio-card";
    simple-audio-card,name = "rk-board";
    simple-audio-card,format = "i2s";
    simple-audio-card,mclk-fs = <256>;
    simple-audio-card,bitclock-master = <&dailink0_cpu>;
    simple-audio-card,frame-master = <&dailink0_cpu>;

    simple-audio-card,widgets =
        "Speaker", "Speaker Jack",
        "Microphone", "Mic Jack";

    simple-audio-card,routing =
        "Speaker Jack", "SPKOUTN",
        "Speaker Jack", "SPKOUTP",
        "MICBIAS", "Mic Jack",
        "IN1LN", "MICBIAS";   /* 注意：routing 用 codec 的 widget 名，必须与驱动一致 */

    dailink0: simple-audio-card,cpu {
        sound-dai = <&i2s0>;
    };

    simple-audio-card,codec {
        sound-dai = <&es8311>;
    };
};

&i2c1 {
    es8311: audio-codec@11 {
        compatible = "everest,es8311";
        reg = <0x11>;
        clocks = <&clk_i2s0_mclk>;          /* 若 codec 需要外部 MCLK */
        clock-names = "mclk";
        #sound-dai-cells = <0>;
        vdd-supply = <&vdd_3v3>;
        avdd-supply = <&vdd_3v3>;
        dvdd-supply = <&vddio_1v8>;
    };

    pa: audio-pa@3a {                       /* I2C 控制的功放 */
        compatible = "ti,tas2563";
        reg = <0x3a>;
        #sound-dai-cells = <0>;
        enable-gpios = <&gpio 20 GPIO_ACTIVE_HIGH>;
        reset-gpios = <&gpio 21 GPIO_ACTIVE_LOW>;
        vbat-supply = <&vbat>;
    };
};
```

- **routing 里的 widget 名必须与 codec 驱动 DAPM 定义完全一致**，拼错就静音且无报错。
- `mclk-fs = <256>` 表示 MCLK = 256 × fs；codec 要求 384fs 时要改。
- PA 若只是 GPIO 使能（如 MAX98357A），不需要单独 codec 节点，用 `simple-audio-card` 的 `speaker-gpios` 或 DAPM GPIO。

## 3. codec 驱动要点

```c
static const struct snd_soc_dapm_widget es8311_dapm_widgets[] = {
    SND_SOC_DAPM_SUPPLY("MICBIAS", ES8311_SDOUT, 0, 0, NULL, 0),
    SND_SOC_DAPM_INPUT("IN1LN"),
    SND_SOC_DAPM_ADC("ADC", NULL),
    SND_SOC_DAPM_DAC("DAC", NULL),
    SND_SOC_DAPM_OUTPUT("SPKOUTP"),
    SND_SOC_DAPM_OUTPUT("SPKOUTN"),
    SND_SOC_DAPM_PGA("PGA", ES8311_PGAGAIN, 0, 0x1f, 0, NULL, 0),
    SND_SOC_DAPM_MUX("DAC Mux", SND_SOC_NOPM, 0, 0, &es8311_dac_mux),
};

static const struct snd_soc_dapm_route es8311_routes[] = {
    {"ADC", NULL, "PGA"},
    {"PGA", NULL, "IN1LN"},
    {"DAC Mux", "DAC", "DAC"},
    {"SPKOUTP", NULL, "DAC Mux"},
    {"SPKOUTN", NULL, "DAC Mux"},
};

static int es8311_hw_params(struct snd_pcm_substream *substream,
                            struct snd_pcm_hw_params *params,
                            struct snd_soc_dai *dai)
{
    struct es8311_priv *priv = snd_soc_dai_get_drvdata(dai);
    unsigned int fs = params_rate(params);
    unsigned int bclk_div;
    int ret;

    ret = regmap_update_bits(priv->regmap, ES8311_CLK_DIV,
                             ES8311_FS_MASK, es8311_fs_bits(fs));
    if (ret)
        return ret;

    bclk_div = clk_get_rate(priv->mclk) / (fs * snd_soc_params_to_frame_size(params));
    return regmap_update_bits(priv->regmap, ES8311_CLK_DIV2,
                              ES8311_BCLK_DIV_MASK, bclk_div);
}

static const struct snd_soc_dai_driver es8311_dai = {
    .name = "es8311-hifi",
    .playback = {
        .stream_name = "Playback",
        .channels_min = 1, .channels_max = 2,
        .rates = SNDRV_PCM_RATE_8000_192000,
        .formats = SNDRV_PCM_FMTBIT_S16_LE | SNDRV_PCM_FMTBIT_S24_LE,
    },
    .capture = {
        .stream_name = "Capture",
        .channels_min = 1, .channels_max = 2,
        .rates = SNDRV_PCM_RATE_8000_96000,
        .formats = SNDRV_PCM_FMTBIT_S16_LE | SNDRV_PCM_FMTBIT_S24_LE,
    },
    .ops = &(struct snd_soc_dai_ops){
        .hw_params = es8311_hw_params,
        .set_fmt   = es8311_set_fmt,
        .set_sysclk = es8311_set_sysclk,
        .mute_stream = es8311_mute_stream,
    },
};
```

**关键点：**
- **DAPM 路径完整才有声音**：从 DAC/ADC widget 到 OUTPUT/INPUT 必须连通，中间不能有未注册的 widget。
- `.mute_stream` 比 `.mute` 好：能分别处理播放/录音。
- 上下电顺序（`set_bias_level`）直接影响**POP 噪**：DAC/ADC 使能后再开 PA，关闭前先关 PA。

## 4. 常见坑

| 症状 | 原因 | 解决 |
|---|---|---|
| 声卡注册成功但无声 | DAPM route 断开；widget 名拼错 | `alsamixer` 看 playback 音量；`cat /sys/kernel/debug/asoc/.../dapm` 看路径 |
| 只有噪声 / 速度错 | MCLK 与 fs 不匹配；BCLK 极性 / 格式（I2S vs LJ）错 | 核对 `mclk-fs`、`format`；示波器量 BCLK/LRCK |
| 开机 "啪" 一声 | PA 在 DAC 稳定前使能 | 先 DAC unmute → 延时 → PA 使能；关闭时逆序 |
| 录音音量极低 | PGA 增益、MICBIAS 电压不对 | `amixer cset numid=... `；按麦克风规格设 MICBIAS |
| 耳机插入无检测 | JD 脚没接 / 没注册 `snd_soc_jack` | 加 `hp-det-gpios`；codec 的 JD 功能使能 |
| TDM 多声道错位 | slot 映射（`.tdm_slot`）错；channel 数超 codec 支持 | `snd_soc_dai_set_tdm_slot()` 参数核对 |
| 播放有周期性爆音 | I2S FIFO 欠载（CPU 侧 DMA 延迟） | `aplay --period-size` 调大；检查 DMA 优先级 |
| 24bit 精度丢失 | 格式只声明了 S16 | 补 `SNDRV_PCM_FMTBIT_S24_LE`/`S32_LE` |
| suspend 后无声 | codec 断电，resume 没 `regcache_sync` | `set_bias_level` 或 resume 调 `regcache_sync` |
| 多 codec（ speaker + headphone 各一颗）路由乱 | machine driver 没区分 DAI link | 每个 link 单独 `dai-link` 节点，指定 cpu/codec |

## 5. 调试命令

```bash
aplay -l / arecord -l                       # 声卡列表
cat /proc/asound/card0/pcm0p/sub0/hw_params # 当前采样参数
amixer -c 0 scontents                       # 所有控件
alsamixer                                   # 交互调音量
cat /sys/kernel/debug/asoc/                 # DAPM / components
speaker-test -c 2 -r 48000 -F S16_LE
arecord -D hw:0,0 -f S16_LE -r 48000 -d 3 /tmp/t.wav
dmesg | grep -i -E "asoc|es8311|tas2563|i2s"
```

## 6. 评审 checklist（Audio 专项）

- [ ] `simple-audio-card` 的 routing 与 codec DAPM widget 名完全一致
- [ ] MCLK / BCLK / LRCK 比例与 codec 要求匹配
- [ ] 上下电顺序：DAC 稳定后再开 PA，关闭逆序（防 POP）
- [ ] 采样率 / 格式 / 声道数声明完整（含 24bit 场景）
- [ ] TDM slot 映射正确
- [ ] suspend/resume 有 `regcache_sync`
- [ ] 耳机检测（若硬件支持）注册 `snd_soc_jack`
- [ ] 音量控件有 TLV，用户态可调

## 7. 音频问题分层排查（无声 / 杂音 / 卡顿）

自底向上或二分法隔离，先斩断问题在 Kernel 还是 Android 上层：

1. **声卡注册与控制通路**：`/proc/asound/cards`、`/proc/asound/pcm` 确认 DAI link 绑定；codec I2C/SPI 通信正常；PA 使能脚（spk-en GPIO）拉高。
2. **Tinyalsa 绕过上层直测内核**：`tinymix` 看开关/音量，`/sys/kernel/debug/asoc/` 看 DAPM widget 是否闭合上电（路径未闭合则流不会真正启动）；`tinyplay`/`tinycap` 直测内核通路——据此区分 Kernel/硬件层还是 Android HAL/Framework 层。
3. **硬件信号与 DMA 时序**：
   - 无声 / `pcm_write` 超时：90% 是时钟未发出（codec 做 Master 未配 PLL，或 CPU 做 Master 但 pinmux 未切出 BCLK/LRCK），DMA 无法搬运触发中断。
   - 音调变快/变慢/白噪音：采样率、slot 宽度、声道数或 I2S/DSP 格式主从不匹配；或 BCLK 分频误差大。
   - Pop/Click：上下电时序（PA 开启过早/关闭过晚、DAC ramp 未开）或直流偏置。
   - 断续 / XRUN：DMA `period_size`/`period_count` 配置、CPU 调度延迟或中断屏蔽过久。
4. **Android 音频层**：`dumpsys media.audio_flinger`、`dumpsys media.audio_policy` 看活跃 Device、Stream Volume、HAL 选路；核对 `mixer_paths.xml` 控件名与内核 `tinymix` 完全一致（Audio HAL HIDL/AIDL/TinyHAL、`audio_policy_configuration.xml`、AudioFlinger Threads/Tracks/Resampler、AAudio 低延迟通路）。

输出要求：明确给出**下一步要敲的命令**或**示波器要量哪个引脚的期望频率值**；点出新旧内核差异（DAI format 宏 `SND_SOC_DAIFMT_CBS_CFS` → `SND_SOC_DAIFMT_CBC_CFC`，`snd_soc_component` 已统一替代旧版 codec 结构）。

