# diagram-examples.md —— 10 种图型的最小可过 candidate

每个示例都通过了 `ARCHIFY_UPDATE_CHECK_DISABLED=1 node "$ARCHIFY/bin/archify.mjs" finalize <type> candidate.json <slug>.html --quality showcase`（validate / deliver / check / browser-check 四道门全过）。

- **用法**：按图型取下面的 JSON，改 id / label / 内容，写进 `<DIR>/candidate.json`，然后跑 SKILL.md 场景一的 `finalize` 命令。
- 字段含义查 `external/archify/schemas/<type>.schema.json`，布局原则查 `external/archify/references/authoring-defaults.md`。
- 示例教的是**形态**，不是事实：id、文案、数值都要换成你的内容；不要照抄传感器型号或地址。
- `meta.output` 是相对工作目录的输出路径，套件统一改到 `eldk-output/diagrams/<时间戳>-<slug>/<slug>.html`。
- 改完若 `finalize` 失败，receipt 的 `diagnostics[].message` 会给出**具体字段路径和修复建议**（如 labelDy 数值），照它改，不要猜。

## 图型 → 嵌入式场景速查

| 图型 | 示例场景 | 起草要点 |
|---|---|---|
| `architecture` | I2C 传感器驱动分层 | 用户态 → sysfs/hwmon → 驱动 → i2c core → adapter → 外设；节点 explanation 写一句话职责；layout.mode=auto 让渲染器定位置 |
| `workflow` | 新驱动 DTS 节点启用流程 | 三条泳道（开发 / 构建 / 板端）；分支用 edge label（是/否）表达，节点 type 只能是 componentType，没有 decision 类型；同列两个分支节点用 yOffset ±70 错开 |
| `sequence` | I2C probe 调用顺序 | participant 用 subsystem 类型着色；messages 的 y 必须 ≥160 且自消息（from==to）不允许；return 变体画返回虚线 |
| `dataflow` | 摄像头采集数据流 | stages ≥2、nodes ≥2；payload 必须是对象 {summary, contentType} 且带 payload 的 flow 必须有 id；标签与节点重叠时按 receipt 建议设 labelDy；viewBox 宽度影响 showcase 的桌面可读性门槛（≤1085） |
| `lifecycle` | 设备电源管理状态 | schema_version 必须是 3；mainPath 列出主路径状态 id；state type 用 start/active/waiting/decision/success/failure/neutral/external |
| `erd` | 设备树 → 驱动 → 运行时对象 | 带 tag 的实体必须给 row/col（按 tag 分域，一域一列），否则渲染器内部报错；relationship 用 fromCardinality/toCardinality: one|many；fk 字段必须带 references |
| `class` | Linux 设备驱动模型 | attributes / methods 是对象数组 {name, type} / {name, parameters, returns}；kind: class/abstract/interface/enum/record；relationship kind: inheritance/association/dependency/realization/composition/aggregation |
| `tree` | DTS 板级层级 | 只能有一个根（没有 parent 的节点只能有 1 个）；parent 用 id 引用 |
| `timeline` | 一次 Oops 的排查时间线 | meta.evidence 必填（observed/illustrative）；events.at 是 ISO 8601 带时区；lane 是 id，顶层 lanes 声明；kind: default/change/alert/action/recovery |
| `waterfall` | 启动到 shell 各阶段耗时 | meta.evidence 必填（measured/illustrative）；unit: us/ms/s；父 span 用 start+end，子 span 用 start+duration+parent |

---

## `architecture` —— I2C 传感器驱动分层

> 用户态 → sysfs/hwmon → 驱动 → i2c core → adapter → 外设；节点 explanation 写一句话职责；layout.mode=auto 让渲染器定位置

```json
{
  "schema_version": 1,
  "diagram_type": "architecture",
  "meta": { "title": "I2C 传感器驱动分层", "output": "architecture.html", "quality_profile": "showcase", "locale": "zh-CN" },
  "layout": { "mode": "auto" },
  "components": [
    { "id": "app", "type": "frontend", "label": "用户态应用", "sublabel": "read()/ioctl()", "explanation": "通过 sysfs 或字符设备读取温度。" },
    { "id": "sysfs", "type": "backend", "label": "sysfs / hwmon", "sublabel": "内核抽象层", "explanation": "hwmon 核心把传感器暴露为 /sys/class/hwmon。" },
    { "id": "drv", "type": "backend", "label": "sht30 驱动", "sublabel": "drivers/iio/temperature/", "explanation": "注册 i2c_driver，probe 中初始化寄存器并注册 hwmon 设备。" },
    { "id": "i2ccore", "type": "messagebus", "label": "i2c core", "sublabel": "drivers/i2c/i2c-core.c", "explanation": "匹配 id_table / of_match_table 后调用驱动 probe。" },
    { "id": "adapter", "type": "backend", "label": "i2c adapter 驱动", "sublabel": "SoC I2C 控制器", "explanation": "实现 master_xfer，产生总线时序。" },
    { "id": "sensor", "type": "external", "label": "SHT30 传感器", "sublabel": "addr 0x44 @ i2c-3" }
  ],
  "connections": [
    { "from": "app", "to": "sysfs", "label": "读温度" },
    { "from": "sysfs", "to": "drv", "label": "hwmon 设备" },
    { "from": "drv", "to": "i2ccore", "label": "i2c_transfer" },
    { "from": "i2ccore", "to": "adapter", "label": "master_xfer" },
    { "from": "adapter", "to": "sensor", "label": "SDA/SCL", "variant": "emphasis" }
  ]
}
```

## `workflow` —— 新驱动 DTS 节点启用流程

> 三条泳道（开发 / 构建 / 板端）；分支用 edge label（是/否）表达，节点 type 只能是 componentType，没有 decision 类型；同列两个分支节点用 yOffset ±70 错开

```json
{
  "schema_version": 2,
  "diagram_type": "workflow",
  "meta": { "title": "新驱动 DTS 节点启用流程", "output": "workflow.html", "quality_profile": "showcase", "locale": "zh-CN" },
  "lanes": [ { "id": "dev", "label": "开发" }, { "id": "build", "label": "构建" }, { "id": "board", "label": "板端" } ],
  "nodes": [
    { "id": "dts", "lane": "dev", "col": 0, "type": "backend", "label": "写 DTS 节点", "sublabel": "compatible / reg" },
    { "id": "drv", "lane": "dev", "col": 1, "type": "backend", "label": "实现驱动 probe", "sublabel": "of_match_table" },
    { "id": "kconfig", "lane": "build", "col": 0, "type": "backend", "label": "使能 Kconfig", "sublabel": "CONFIG_SENSORS_SHT30=y" },
    { "id": "build", "lane": "build", "col": 1, "type": "database", "label": "编译 dtb + kernel" },
    { "id": "boot", "lane": "board", "col": 0, "type": "external", "label": "烧写启动", "sublabel": "观察 dmesg" },
    { "id": "probe", "lane": "board", "col": 1, "type": "backend", "label": "probe 成功？", "sublabel": "看 dmesg 有无 probe 返回值" },
    { "id": "ok", "lane": "board", "col": 2, "type": "backend", "label": "读 /sys/class/hwmon", "sublabel": "验证温度值", "yOffset": -70 },
    { "id": "fail", "lane": "board", "col": 2, "type": "security", "label": "查 dmesg / dtbs_check", "sublabel": "回到 DTS 修正", "yOffset": 70 }
  ],
  "edges": [
    { "from": "dts", "to": "drv", "label": "节点字段决定 probe 参数" },
    { "from": "drv", "to": "kconfig" },
    { "from": "kconfig", "to": "build" },
    { "from": "build", "to": "boot" },
    { "from": "boot", "to": "probe" },
    { "from": "probe", "to": "ok", "label": "是" },
    { "from": "probe", "to": "fail", "label": "否" },
    { "from": "fail", "to": "dts", "label": "修 DTS 后重试", "variant": "dashed" }
  ]
}
```

## `sequence` —— I2C probe 调用顺序

> participant 用 subsystem 类型着色；messages 的 y 必须 ≥160 且自消息（from==to）不允许；return 变体画返回虚线

```json
{
  "schema_version": 1,
  "diagram_type": "sequence",
  "meta": { "title": "I2C probe 调用顺序", "output": "sequence.html", "viewBox": [1080, 580], "quality_profile": "showcase", "locale": "zh-CN" },
  "participants": [
    { "id": "drv", "type": "backend", "label": "sht30 驱动", "sublabel": "module init" },
    { "id": "core", "type": "messagebus", "label": "i2c core", "sublabel": "i2c-core.c" },
    { "id": "bus", "type": "backend", "label": "i2c-3 adapter", "sublabel": "SoC 控制器" },
    { "id": "sensor", "type": "external", "label": "SHT30", "sublabel": "0x44" }
  ],
  "messages": [
    { "id": "m1", "from": "drv", "to": "core", "y": 170, "label": "i2c_add_driver(&sht30_driver)", "variant": "emphasis" },
    { "id": "m2", "from": "core", "to": "drv", "y": 210, "label": "of_match_device → probe(client)", "variant": "emphasis" },
    { "id": "m3", "from": "drv", "to": "bus", "y": 250, "label": "i2c_master_send(soft reset)" },
    { "id": "m4", "from": "bus", "to": "sensor", "y": 285, "label": "SMBus write 0x30A2", "variant": "dashed" },
    { "id": "m5", "from": "sensor", "to": "bus", "y": 320, "label": "ACK", "variant": "dashed" },
    { "id": "m6", "from": "bus", "to": "drv", "y": 355, "label": "return 0", "variant": "return" },
    { "id": "m7", "from": "drv", "to": "core", "y": 395, "label": "devm_hwmon_device_register", "variant": "emphasis" },
    { "id": "m8", "from": "core", "to": "drv", "y": 435, "label": "probe 返回 0", "variant": "return" }
  ]
}
```

## `dataflow` —— 摄像头采集数据流

> stages ≥2、nodes ≥2；payload 必须是对象 {summary, contentType} 且带 payload 的 flow 必须有 id；标签与节点重叠时按 receipt 建议设 labelDy；viewBox 宽度影响 showcase 的桌面可读性门槛（≤1085）

```json
{
  "schema_version": 1,
  "diagram_type": "dataflow",
  "meta": { "title": "摄像头采集数据流", "output": "dataflow.html", "viewBox": [1000, 560], "quality_profile": "showcase", "locale": "zh-CN" },
  "stages": [ { "label": "采集" }, { "label": "处理" }, { "label": "编码" }, { "label": "输出" } ],
  "nodes": [
    { "id": "sensor", "type": "external", "label": "MIPI sensor", "sublabel": "raw12 1920x1080", "stage": 0, "row": 1 },
    { "id": "csi", "type": "backend", "label": "CSI-2 receiver", "sublabel": "drivers/media/platform", "stage": 0, "row": 2 },
    { "id": "isp", "type": "backend", "label": "ISP", "sublabel": "demosaic / 3A", "stage": 1, "row": 1 },
    { "id": "enc", "type": "backend", "label": "H.264 编码器", "sublabel": "vendor", "stage": 2, "row": 1 },
    { "id": "v4l2", "type": "frontend", "label": "V4L2 队列", "sublabel": "vb2", "stage": 3, "row": 1 },
    { "id": "app", "type": "frontend", "label": "应用", "sublabel": "VIDIOC_DQBUF", "stage": 3, "row": 2 }
  ],
  "flows": [
    { "id": "f1", "from": "sensor", "to": "csi", "label": "4-lane MIPI", "variant": "emphasis", "labelDy": -57, "payload": { "summary": "RAW12 1920x1080 @30fps", "contentType": "image/x-raw" } },
    { "id": "f2", "from": "csi", "to": "isp", "label": "dma", "payload": { "summary": "RAW → YUV", "contentType": "image/x-raw" } },
    { "id": "f3", "from": "isp", "to": "enc", "label": "YUV420", "payload": { "summary": "NV12 两平面", "contentType": "video/x-raw" } },
    { "id": "f4", "from": "enc", "to": "v4l2", "label": "bitstream", "payload": { "summary": "H.264 码流", "contentType": "video/h264" } },
    { "id": "f5", "from": "v4l2", "to": "app", "label": "mmap", "labelDy": 25, "payload": { "summary": "30fps 已编码帧", "contentType": "video/h264" } }
  ]
}
```

## `lifecycle` —— 设备电源管理状态

> schema_version 必须是 3；mainPath 列出主路径状态 id；state type 用 start/active/waiting/decision/success/failure/neutral/external

```json
{
  "schema_version": 3,
  "diagram_type": "lifecycle",
  "meta": { "title": "设备电源管理状态", "output": "lifecycle.html", "quality_profile": "showcase", "locale": "zh-CN" },
  "mainPath": [ "unregistered", "bound", "active", "suspended", "removed" ],
  "states": [
    { "id": "unregistered", "type": "start", "label": "未注册", "sublabel": "驱动未 probe", "tag": "init" },
    { "id": "bound", "type": "active", "label": "Bound / probe 成功", "sublabel": "runtime PM enabled", "tag": "ready" },
    { "id": "active", "type": "active", "label": "Active", "sublabel": "clk / regulator on", "tag": "run" },
    { "id": "suspended", "type": "waiting", "label": "Suspended", "sublabel": "runtime_suspended", "tag": "sleep" },
    { "id": "removed", "type": "neutral", "label": "Unbound", "sublabel": "rmmod / unbind", "tag": "end" },
    { "id": "failed", "type": "failure", "label": "Probe 失败", "sublabel": "-EPROBE_DEFER", "tag": "retry" }
  ],
  "transitions": [
    { "id": "t1", "from": "unregistered", "to": "bound", "label": "probe 返回 0" },
    { "id": "t2", "from": "unregistered", "to": "failed", "label": "资源未就绪", "variant": "security" },
    { "id": "t3", "from": "failed", "to": "unregistered", "label": "defer 后重试", "variant": "dashed" },
    { "id": "t4", "from": "bound", "to": "active", "label": "resume / get_sync" },
    { "id": "t5", "from": "active", "to": "suspended", "label": "idle timeout" },
    { "id": "t6", "from": "suspended", "to": "active", "label": "irq / wakeup" },
    { "id": "t7", "from": "active", "to": "removed", "label": "unbind" },
    { "id": "t8", "from": "suspended", "to": "removed", "label": "unbind" }
  ]
}
```

## `erd` —— 设备树 → 驱动 → 运行时对象

> 带 tag 的实体必须给 row/col（按 tag 分域，一域一列），否则渲染器内部报错；relationship 用 fromCardinality/toCardinality: one|many；fk 字段必须带 references

```json
{
  "schema_version": 1,
  "diagram_type": "erd",
  "meta": { "title": "设备树 → 驱动 → 运行时对象", "output": "erd.html", "quality_profile": "showcase", "locale": "zh-CN" },
  "entities": [
    { "id": "dts", "label": "DTS 节点", "sublabel": "sht30@44", "tag": "描述", "row": 0, "col": 0,
      "attributes": [ { "name": "compatible", "type": "string", "key": "pk" }, { "name": "reg", "type": "u32" }, { "name": "status", "type": "string" } ] },
    { "id": "driver", "label": "i2c_driver", "sublabel": "sht30_driver", "tag": "描述", "row": 1, "col": 0,
      "attributes": [ { "name": "of_match_table", "type": "ptr", "key": "pk" }, { "name": "probe", "type": "fn" }, { "name": "id_table", "type": "ptr" } ] },
    { "id": "client", "label": "i2c_client", "sublabel": "运行时对象", "tag": "运行时", "row": 0, "col": 1,
      "attributes": [ { "name": "addr", "type": "u16", "key": "pk" }, { "name": "adapter", "type": "ptr", "key": "fk", "references": "adapter.nr" }, { "name": "dev", "type": "device" } ] },
    { "id": "adapter", "label": "i2c_adapter", "sublabel": "i2c-3", "tag": "运行时", "row": 1, "col": 1,
      "attributes": [ { "name": "nr", "type": "int", "key": "pk" }, { "name": "algo", "type": "ptr" }, { "name": "dev", "type": "device" } ] }
  ],
  "relationships": [
    { "from": "dts", "to": "driver", "label": "compatible 匹配", "fromCardinality": "one", "toCardinality": "one" },
    { "from": "driver", "to": "client", "label": "probe(client)", "fromCardinality": "one", "toCardinality": "many" },
    { "from": "client", "to": "adapter", "label": "挂在", "fromCardinality": "many", "toCardinality": "one" }
  ]
}
```

## `class` —— Linux 设备驱动模型

> attributes / methods 是对象数组 {name, type} / {name, parameters, returns}；kind: class/abstract/interface/enum/record；relationship kind: inheritance/association/dependency/realization/composition/aggregation

```json
{
  "schema_version": 1,
  "diagram_type": "class",
  "meta": { "title": "Linux 设备驱动模型", "output": "class.html", "quality_profile": "showcase", "locale": "zh-CN" },
  "types": [
    { "id": "device", "label": "struct device", "kind": "record", "row": 0, "col": 1,
      "attributes": [ { "name": "kobj", "type": "struct kobject" }, { "name": "parent", "type": "struct device *" }, { "name": "driver", "type": "struct device_driver *" }, { "name": "bus", "type": "struct bus_type *" } ] },
    { "id": "driver", "label": "struct device_driver", "kind": "record", "row": 1, "col": 1,
      "attributes": [ { "name": "name", "type": "const char *" }, { "name": "bus", "type": "struct bus_type *" }, { "name": "of_match_table", "type": "const of_device_id *" } ],
      "methods": [ { "name": "probe", "parameters": "struct device *", "returns": "int" }, { "name": "remove", "parameters": "struct device *", "returns": "void" } ] },
    { "id": "bus", "label": "struct bus_type", "kind": "interface", "row": 2, "col": 1,
      "methods": [ { "name": "match", "parameters": "device, driver", "returns": "int" }, { "name": "probe", "parameters": "struct device *", "returns": "int" }, { "name": "shutdown", "parameters": "struct device *", "returns": "void" } ] },
    { "id": "class", "label": "struct class", "kind": "record", "row": 2, "col": 0 },
    { "id": "i2c_client", "label": "struct i2c_client", "kind": "class", "row": 0, "col": 2,
      "attributes": [ { "name": "addr", "type": "u16" }, { "name": "adapter", "type": "struct i2c_adapter *" }, { "name": "flags", "type": "u16" } ] },
    { "id": "i2c_driver", "label": "struct i2c_driver", "kind": "class", "row": 1, "col": 2,
      "attributes": [ { "name": "id_table", "type": "const struct i2c_device_id *" } ] }
  ],
  "relationships": [
    { "from": "i2c_client", "to": "device", "kind": "inheritance" },
    { "from": "i2c_driver", "to": "driver", "kind": "inheritance" },
    { "from": "driver", "to": "bus", "kind": "association", "label": "registered on" },
    { "from": "device", "to": "driver", "kind": "association", "label": "bound to 0..1" },
    { "from": "device", "to": "class", "kind": "association", "label": "belongs to" }
  ]
}
```

## `tree` —— DTS 板级层级

> 只能有一个根（没有 parent 的节点只能有 1 个）；parent 用 id 引用

```json
{
  "schema_version": 1,
  "diagram_type": "tree",
  "meta": { "title": "DTS 板级层级", "output": "tree.html", "quality_profile": "showcase", "locale": "zh-CN" },
  "nodes": [
    { "id": "soc", "label": "SoC (rk3588.dtsi)" },
    { "id": "i2c3", "label": "&i2c3", "parent": "soc", "sublabel": "clock-frequency = <400000>" },
    { "id": "sht30", "label": "sht30@44", "parent": "i2c3", "sublabel": "compatible = \"sensirion,sht30\"" },
    { "id": "gpio", "label": "&gpio1", "parent": "soc" },
    { "id": "led", "label": "status-led", "parent": "gpio", "sublabel": "gpios = <&gpio1 5 GPIO_ACTIVE_HIGH>" },
    { "id": "uart2", "label": "&uart2", "parent": "soc", "sublabel": "status = \"okay\"" }
  ]
}
```

## `timeline` —— 一次 Oops 的排查时间线

> meta.evidence 必填（observed/illustrative）；events.at 是 ISO 8601 带时区；lane 是 id，顶层 lanes 声明；kind: default/change/alert/action/recovery

```json
{
  "schema_version": 1,
  "diagram_type": "timeline",
  "meta": { "title": "一次 Oops 的排查时间线", "output": "timeline.html", "evidence": "illustrative", "timezone": "Asia/Shanghai", "quality_profile": "showcase", "locale": "zh-CN" },
  "lanes": [ { "id": "field", "label": "现场" }, { "id": "analysis", "label": "分析" }, { "id": "fix", "label": "修复与 review" } ],
  "events": [
    { "id": "e1", "at": "2026-11-30T09:12:00+08:00", "title": "板子复现 NULL 解引用", "detail": "dmesg: Unable to handle kernel NULL pointer dereference", "lane": "field", "kind": "alert" },
    { "id": "e2", "at": "2026-11-30T09:40:00+08:00", "title": "addr2line 定位到 sht30_probe+0x48", "detail": "client->dev.of_node 为空", "lane": "analysis", "kind": "default" },
    { "id": "e3", "at": "2026-11-30T10:05:00+08:00", "title": "补丁：of_node 判空 + -EINVAL", "lane": "fix", "kind": "change" },
    { "id": "e4", "at": "2026-11-30T10:30:00+08:00", "title": "review 发现错误路径漏 put", "lane": "fix", "kind": "alert" },
    { "id": "e5", "at": "2026-11-30T11:00:00+08:00", "title": "v2 通过，板端回归 OK", "lane": "fix", "kind": "recovery" }
  ]
}
```

## `waterfall` —— 启动到 shell 各阶段耗时

> meta.evidence 必填（measured/illustrative）；unit: us/ms/s；父 span 用 start+end，子 span 用 start+duration+parent

```json
{
  "schema_version": 1,
  "diagram_type": "waterfall",
  "meta": { "title": "启动到 shell 各阶段耗时", "output": "waterfall.html", "evidence": "measured", "unit": "ms", "quality_profile": "showcase", "locale": "zh-CN" },
  "spans": [
    { "id": "boot", "name": "上电 → shell", "service": "系统", "start": 0, "end": 2400, "detail": "initcall_debug + bootgraph 测得" },
    { "id": "spl", "name": "SPL", "service": "bootloader", "start": 0, "duration": 180, "parent": "boot" },
    { "id": "uboot", "name": "U-Boot", "service": "bootloader", "start": 180, "duration": 620, "parent": "boot" },
    { "id": "kernel", "name": "Kernel initcalls", "service": "kernel", "start": 800, "duration": 1100, "parent": "boot" },
    { "id": "i2c", "name": "i2c probe", "service": "kernel", "start": 1250, "duration": 320, "parent": "kernel" },
    { "id": "rootfs", "name": "mount rootfs", "service": "init", "start": 1900, "duration": 500, "parent": "boot" }
  ]
}
```
