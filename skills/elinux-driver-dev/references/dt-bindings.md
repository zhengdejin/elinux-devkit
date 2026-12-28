# 设备树 binding 编写与校验

## 1. binding 是什么

binding 是"驱动与 DTS 之间的接口契约"：规定一个 `compatible` 对应哪些属性、类型、取值范围和必填项。

| 事实 | 说明 |
|---|---|
| 主线只接受 YAML binding | `Documentation/devicetree/bindings/<子系统>/<vendor>,<chip>.yaml`；txt 格式自 5.x 起逐步转换，新 binding 一律 YAML |
| binding 描述硬件，不描述驱动 | 属性按硬件事实定义（寄存器区、中断、时钟输入），不按驱动实现细节定义 |
| binding 是 ABI | 发布后属性名不能改，只能废弃（`deprecated: true`）并新增；DTS 与驱动都依赖它 |
| 原厂树（vendor_tree）通常不校验 | 仍建议写 binding 或至少写清属性表，交付形态为 out-of-tree 时随模块附带 |

文件名与 `$id` 一致：`vendor,foo-sensor.yaml`。`vendor` 前缀必须已登记在 `Documentation/devicetree/bindings/vendor-prefixes.yaml`；虚构示例中的 `vendor` 在真实提交前替换为已登记前缀。

## 2. YAML schema 骨架

```yaml
# SPDX-License-Identifier: (GPL-2.0-only OR BSD-2-Clause)
%YAML 1.2
---
$id: http://devicetree.org/schemas/iio/temperature/vendor,foo-sensor.yaml#
$schema: http://devicetree.org/meta-schemas/core.yaml#

title: Foo vendor temperature sensor

maintainers:
  - Your Name <you@example.com>

properties:
  compatible:
    enum:
      - vendor,foo101
      - vendor,foo102

  reg:
    maxItems: 1

  interrupts:
    maxItems: 1

  vdd-supply: true

  reset-gpios:
    maxItems: 1

  "#io-channel-cells":
    const: 1

required:
  - compatible
  - reg
  - vdd-supply

additionalProperties: false

examples:
  - |
    i2c {
        #address-cells = <1>;
        #size-cells = <0>;

        temperature-sensor@44 {
            compatible = "vendor,foo101";
            reg = <0x44>;
            interrupt-parent = <&gpio2>;
            interrupts = <5 IRQ_TYPE_LEVEL_LOW>;
            vdd-supply = <&reg_3v3>;
            reset-gpios = <&gpio2 6 GPIO_ACTIVE_LOW>;
            #io-channel-cells = <1>;
        };
    };
```

要点：

| 字段 | 规则 |
|---|---|
| `$id` | 路径部分与文件在 bindings/ 下的实际路径一致，结尾带 `#` |
| `title` | 芯片是什么，不写驱动名 |
| `maintainers` | 真实维护者；主线提交时通常就是作者 |
| `required` | 只列硬件上不可缺的属性；可选属性（复位脚可能不接）不进 required |
| `additionalProperties: false` | 默认收紧；节点含子节点模式或引用公共 schema 时用 `unevaluatedProperties: false` 配合 `allOf` |
| `examples` | 必须能通过校验（`dt_binding_check` 会编译 examples）；包含全部可选属性的典型用法 |

## 3. 常用属性的写法

### 3.1 compatible

```yaml
# 单一型号
compatible:
  const: vendor,foo101

# 多个型号，行为一致
compatible:
  enum: [vendor,foo101, vendor,foo102]

# 具体型号 + 通用回退（fallback），顺序固定
compatible:
  items:
    - enum: [vendor,foo101, vendor,foo102]
    - const: vendor,foo-series
```

- 禁止通配符型号（`vendor,foo-xx`）；每个字符串对应真实存在的芯片
- fallback 只在"软件视角完全一致"时使用；有差异就用 `enum` + 驱动内部分支

### 3.2 标准资源属性

| 属性 | schema 写法 | 说明 |
|---|---|---|
| `reg` | `maxItems: 1`（I2C/SPI 从设备地址或 MMIO 区间） | MMIO 多区间用 `items` + `reg-names` 逐项描述 |
| `interrupts` | `maxItems: 1` 或 `items` 逐项描述 | 触发类型属于板级接线，**不在 binding 里固定**，DTS 中按原理图填 |
| `clocks` / `clock-names` | 见 3.3 | 名称与驱动 `devm_clk_get(dev, "name")` 一致 |
| `resets` / `reset-names` | 同 clocks | — |
| `*-supply` | `vdd-supply: true` | 每个电源轨一个属性；`true` 表示引用公共定义 |
| `*-gpios` | `maxItems: 1` | 极性在板级 DTS 填 `GPIO_ACTIVE_LOW/HIGH`，binding 不固定 |
| `power-domains` | `maxItems: 1` | SoC 内部外设常需要 |
| `#*-cells` | `const: N` | 本节点作为供应者时声明 |

### 3.3 带 names 的数组：逐项对应

```yaml
clocks:
  items:
    - description: core clock
    - description: bus interface clock

clock-names:
  items:
    - const: core
    - const: bus
```

数组类属性（clocks/resets/interrupts/reg）有多项时，**必须用 `items` 逐项描述顺序与含义**，不能只写 `maxItems`。`*-names` 与资源数组按下标一一对应，驱动按名字获取。

### 3.4 引用公共定义与条件约束

```yaml
allOf:
  - if:
      properties:
        compatible:
          contains:
            const: vendor,foo102
    then:
      properties:
        clocks:
          minItems: 2        # foo102 多一路时钟
      required:
        - clocks
        - clock-names
```

复用公共 schema 时用 `allOf` + `$ref`（如 SPI 从设备引用 `/schemas/spi/spi-peripheral-props.yaml#`），此时顶层必须用 `unevaluatedProperties: false`。常用类型 `$ref`：`/schemas/types.yaml#/definitions/uint32`、`phandle`、`string`；取值约束用 `minimum`/`maximum`/`enum`/`pattern`。

### 3.5 子节点

```yaml
patternProperties:
  "^channel@[0-9a-f]+$":
    type: object
    $ref: /schemas/iio/adc/adc.yaml#
    unevaluatedProperties: false
```

固定名字的子节点（如 `port`、`thermal-sensor`）直接写在 `properties` 下。含 `patternProperties` 的顶层用 `unevaluatedProperties: false` 而不是 `additionalProperties: false`。

## 4. DTS 节点编写规范

| 规则 | 说明 |
|---|---|
| 节点名用通用类别 | `temperature-sensor@44`、`dma-controller@fe000000`，不用芯片型号或驱动名；`@` 后是 reg 首地址（无 reg 则不带 `@`） |
| `status` | 芯片级 dtsi 中默认 `"disabled"`，板级 dts 中 `"okay"`；仅板级使能 |
| 板级差异只写板级 | GPIO 极性、中断触发类型、电源轨 phandle、引脚复用（pinctrl）属于板级；驱动与 binding 不硬编码 |
| label 与 phandle | `reg_3v3: regulator-3v3 { ... }`，消费者用 `<&reg_3v3>` 引用 |
| 属性名与驱动一致 | `clock-names`、`reset-names`、`*-supply`、`*-gpios` 的名字必须与代码中获取时用的字符串逐字一致 |
| overlay | 调试/扩展板用 overlay（`/plugin/;` + `fragment@N` + `__overlay__`）；主线板级支持仍用 dts/dtsi |

**先写 DTS 节点，再写代码**（SKILL.md 第 3 步）：两者属性名不一致是最高频的联调错误。

## 5. 校验

### 5.1 命令

```bash
# 只校验自己的 binding（快，开发时用）
make dt_binding_check DT_SCHEMA_FILES=Documentation/devicetree/bindings/iio/temperature/vendor,foo-sensor.yaml

# 校验全部 binding + 全部 DTS（慢，提交前用）
make dt_binding_check dtbs_check

# 直接用 dt-validate 校验单个 DTS（内核目录外）
dt-validate -s /path/to/processed-schema.json foo.dtb
```

依赖：`pip3 install dtschema`（提供 `dt-doc-validate`、`dt-mk-schema`、`dt-validate`），以及 `dtc`、`yamllint`。版本过旧的 dtschema 会产生误报，先升级再排查。

### 5.2 常见报错

| 报错 | 原因 | 处理 |
|---|---|---|
| `Additional properties are not allowed ('xxx' was unexpected)` | DTS 用了 binding 未声明的属性 | 属性是硬件事实 → 补进 binding；是笔误 → 改 DTS |
| `'xxx' is a required property` | 缺必填属性 | 补 DTS；若硬件上确实可选，改 binding 的 required |
| `is not of type 'object'` / `$ref` 解析失败 | `$ref` 路径错、公共 schema 未处理 | 检查路径；确认 `DT_SCHEMA_FILES` 包含了被引用的 schema |
| `compatible ... is not one of [...]` | 型号字符串不在 enum 中 | 核对芯片型号；新型号走 binding 更新 |
| examples 编译失败 | examples 里缺头文件宏定义或节点语法错 | examples 中 `#include` 用相对 bindings 目录的路径，或直接写数值 |
| `reg format` 类错误 | 父节点 `#address-cells/#size-cells` 与 reg 项数不符 | 核对父总线节点 |

## 6. 常见错误

| 错误 | 后果 | 正确做法 |
|---|---|---|
| binding 里固定中断触发类型/GPIO 极性 | 换板子就错 | 板级 DTS 决定 |
| 属性名带驱动色彩（`foo,enable-dma`） | 描述的是软件开关而非硬件 | 按硬件事实命名；纯软件参数用模块参数或 sysfs |
| 用 `additionalProperties: false` 却有 patternProperties | 子节点全部报错 | `unevaluatedProperties: false` |
| 多项 clocks 只写 `maxItems` | 无法约束顺序，dtbs_check 放行错误 DTS | `items` 逐项描述 |
| examples 缺可选属性 | 校验覆盖不足 | examples 展示典型完整用法 |
| 改了已发布属性名 | 破坏 ABI，旧 DTS 失效 | 新增属性 + 旧属性 `deprecated: true` |

## 7. 检查清单

- [ ] 文件名、`$id`、`compatible` 三者一致，vendor 前缀已登记
- [ ] required 只含硬件必需项；可选项有默认行为说明
- [ ] 数组属性逐项描述，`*-names` 与代码获取字符串逐字一致
- [ ] 板级差异（极性、触发类型、电源轨）不在 binding 中固定
- [ ] examples 覆盖可选属性且能通过编译
- [ ] `make dt_binding_check DT_SCHEMA_FILES=<file>` 通过
- [ ] 交付含 DTS 片段时，标注了需与板级核对的属性（SKILL.md 输出格式第 3 项）