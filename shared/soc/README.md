# SoC 知识库

按芯片平台组织的 BSP 经验与手册导航，跨技能共享（`bsp-bringup` / `elinux-driver-dev` / `elinux-bug-analysis` / `el-router`）。

## 何时加载

- `project.soc`（`.embedded-kit.yaml`，或用户明确说出的芯片型号）命中下表别名 → 在动手前读对应知识库文件
- 用户提到下表中的芯片型号/别名时同样加载
- 只读命中那一个文件；不要把整个目录一次读完

## 索引

| 知识库 | 别名（`project.soc` / 用户输入匹配，忽略大小写与 `-`/`_`） | 覆盖 |
|---|---|---|
| [ti-am62ax.md](ti-am62ax.md) | `ti-am62ax`、`am62ax`、`am62a`、`am62a7`、`am62a3`、`am62a7-q1`、`am62a3-q1` | TI K3 AM62Ax：MAIN/MCU/WKUP Pinmux 域、TISCI 时钟/电源/资源分区、tiboot3 启动链、McASP、BCDMA/PKTDMA、CSI2RX、EdgeAI 保留内存 |
| [ti-j722s.md](ti-j722s.md) | `ti-j722s`、`j722s`、`tda4ven`、`tda4aen`、`am67a` | TI J722S：Pinmux 域、异构核与 vision-apps overlay 外设归属权、CSI2RX/解串器、Reserved-memory、TISCI RM 分区 |

## 新增一个 SoC 知识库

1. 新建 `shared/soc/<vendor>-<soc>.md`：手册章节导航（给页码）、DTS/驱动潜规则、踩坑清单（每条带现象与排查动作）。不要写 frontmatter。
2. 在上表加一行（别名要覆盖 `detect_env.sh` 从 DT compatible 推出来的短名，如 `am62a7`、`j722s`）。
3. `python evals/run_evals.py` 跑结构回归。

## 芯片文档库（chip-docs）

芯片文档库（chip-docs）同时存放 SoC 官方手册（`<根>/<soc>/`）与外围器件手册（`<根>/<器件名>/`，如 sensor/PHY/Codec/panel/DDR 颗粒）；**文档本身不随套件分发**。在 `.embedded-kit.yaml` 配置根目录：

```yaml
chip_docs:
  root: ~/chip-docs        # 各 SoC 子目录名见下；远程模式按 build_host.path_map 换算
```

子目录命名与知识库文件名一致：`<根>/ti-am62ax/`、`<根>/ti-j722s/`；外围器件按型号/系列建子目录（如 `<根>/sht30/`、`<根>/dp83867/`）。

SoC 与外围器件的 datasheet/TRM/spec 检索一律优先交给 `agents/datasheet-lookup.md` 子代理（Claude Code 插件内名 `elinux-devkit:datasheet-lookup`）：把文件路径与章节线索传给它，**禁止在主会话整读手册 PDF**（含 driver-dev `references/peripheral-*.md` 中标注"按 datasheet"的寄存器/时序数值）。子代理不可用时，按它的方法自己分页：`pdftotext -layout -f <起页> -l <止页> file.pdf -`。
