# ARM32 Oops 解剖

> 适用于 ARMv5/v6/v7（Cortex-A7/A9/A15 等）32 位内核。和 ARM64 的主要差异：
> 没有 ESR，用 FSR（fault status register）；寄存器是 r0~r15；调用栈格式不同；
> 常见"不精确外部中止"；可能是 Thumb-2 内核。

## 1. 标注示例

内核 6.1，i.MX6Q，与 ARM64 示例是同一类问题，便于对照：

```
8<--- cut here ---                                                     ◀ 新版本内核的起始标记
Unable to handle kernel NULL pointer dereference at virtual address 00000010 when read   ◀ ① 故障地址 + 读/写
[00000010] *pgd=00000000                                               ◀    一级页表项为空
Internal error: Oops: 5 [#1] SMP ARM                                   ◀ ② 5 = FSR（段转换错误）；[#1] 首次 Oops
Modules linked in: foo_sensor(O)
CPU: 0 PID: 0 Comm: swapper/0 Tainted: G           O      6.1.55 #1
Hardware name: Freescale i.MX6 Quad/DualLite (Device Tree)
PC is at foo_irq_handler+0x1c/0x9c [foo_sensor]                        ◀ ③ 出错位置
LR is at __handle_irq_event_percpu+0x50/0x1d4                          ◀ ④ 返回地址
pc : [<bf0001c4>]    lr : [<c0187e3c>]    psr: 60000193                ◀ ⑤ bf...：模块区；psr 见第 5 节
sp : c1001ec8  ip : c1001ef0  fp : c1001eec
r10: 00000000  r9 : c1000000  r8 : 0000002d
r7 : c2104c00  r6 : 00000000  r5 : 00000001  r4 : c2c45080             ◀ r6 = 0（出错基址）；r4 = priv
r3 : 00000000  r2 : 00000000  r1 : c2c45080  r0 : 0000002d             ◀ r0 = irq 号；r1 = dev_id
Flags: nZCv  IRQs off  FIQs on  Mode SVC_32  ISA ARM  Segment none     ◀ ⑥ IRQ 已屏蔽；SVC 模式；ARM 指令集
Control: 10c5387d  Table: 1234404a  DAC: 00000051
Process swapper/0 (pid: 0, stack limit = 0x(ptrval))
Stack: (0xc1001ec8 to 0xc1002000)
1ec0:                   c2c45080 c2104c00 ...
...
Backtrace:                                                             ◀ ⑦ 部分配置下为 "Backtrace:" 或无标题
[<bf0001a8>] (foo_irq_handler [foo_sensor]) from [<c0187e3c>] (__handle_irq_event_percpu+0x50/0x1d4)
[<c0187dec>] (__handle_irq_event_percpu) from [<c0188000>] (handle_irq_event+0x48/0x8c)
[<c0187fb8>] (handle_irq_event) from [<c018c5a4>] (handle_fasteoi_irq+0xb4/0x1a8)
[<c018c4f0>] (handle_fasteoi_irq) from [<c0186b84>] (generic_handle_domain_irq+0x2c/0x3c)
[<c0186b58>] (generic_handle_domain_irq) from [<c05a1d20>] (gic_handle_irq+0x74/0x88)
[<c05a1cac>] (gic_handle_irq) from [<c0100b8c>] (__irq_svc+0x6c/0x90) ◀ ⑧ __irq_svc：SVC 模式（内核态）被 IRQ 打断
Exception stack(0xc1001f30 to 0xc1001f78)
1f20:                                     00000000 ...
[<c0100b20>] (__irq_svc) from [<c0108f04>] (arch_cpu_idle+0x38/0x3c)  ◀    被打断的是 idle
[<c0108ecc>] (arch_cpu_idle) from [<c0a0b4b8>] (default_idle_call+0x34/0xc8)
[<c0a0b484>] (default_idle_call) from [<c015e6c4>] (do_idle+0x1f4/0x26c)
[<c015e4d0>] (do_idle) from [<c015ea44>] (cpu_startup_entry+0x18/0x1c)
[<c015ea2c>] (cpu_startup_entry) from [<c0a01404>] (rest_init+0xc4/0xc8)
Code: e92d4070 e1a04001 e5946048 e3a05001 (e5960010)                    ◀ ⑨ 括号内为出错指令
---[ end trace 0000000000000000 ]---
Kernel panic - not syncing: Fatal exception in interrupt
---[ end Kernel panic - not syncing: Fatal exception in interrupt ]---
```

> 较老的内核（约 5.15 之前）首行没有 `when read/write` 后缀，也没有 `8<--- cut here ---`。

## 2. 首行类型速查

| 首行 | 含义 | 常见原因 |
|---|---|---|
| `Unable to handle kernel NULL pointer dereference at virtual address X` | X < PAGE_SIZE | 空指针或空指针 + 成员偏移 |
| `Unable to handle kernel paging request at virtual address X` | X 无映射或权限不符 | 野指针、UAF、ERR_PTR、毒化值 |
| `Unhandled fault: <描述> (0xNNN) at 0xADDR` | FSR 对应的错误类型没有处理函数 | 外部中止、对齐错误等，见第 3 节 |
| `Unhandled fault: imprecise external abort (0x1406) at 0x...` | **不精确外部中止** | 见第 9 节，pc 不可信 |
| `Unhandled prefetch abort: <描述> (0xNNN) at 0x...` | 取指错误 | 跳转到非法地址 |
| `Internal error: Oops - undefined instruction: 0 [#1]` | 未定义指令 | 代码被破坏、跳到数据区、ARM/Thumb 状态错乱 |
| `Internal error: Oops - BUG: 0 [#1]` | BUG()（ARM32 用未定义指令 `0xe7f001f2` 实现） | 看前面的 `kernel BUG at file:line` |
| `Bad mode in data abort handler detected` | 异常处理过程中的模式异常 | 栈破坏、异常嵌套 |
| `Unable to handle kernel paging request` + `Alignment trap` 相关打印 | 对齐异常 | 见第 10 节 |

## 3. FSR 解读（`Internal error: Oops: N` 中的 N）

先看 **bit 9**：为 1 表示 LPAE 长描述符格式（开启 `CONFIG_ARM_LPAE`），否则为短描述符格式。

### 3.1 短描述符格式（非 LPAE，最常见）

`FS = bit[10] : bit[3:0]`，`bit[11]` = WnR（1 表示写），`bit[7:4]` = domain。

| FS | 含义 |
|---|---|
| 0x01 | 对齐错误 |
| 0x02 | 调试事件 |
| 0x03 / 0x06 | 访问标志错误（段 / 页） |
| 0x04 | 指令 cache 维护错误 |
| **0x05** | **段转换错误**（一级页表无映射） |
| **0x07** | **页转换错误**（二级页表无映射） |
| 0x08 | 同步外部中止（精确） |
| 0x09 / 0x0b | 域错误（段 / 页） |
| 0x0c / 0x0e | 页表遍历时同步外部中止（一级 / 二级） |
| **0x0d / 0x0f** | **权限错误**（段 / 页） |
| **0x16（FSR 0x406）** | **不精确（异步）外部中止** |
| 0x18（FSR 0x408） | 异步奇偶校验错误 |

### 3.2 LPAE 长描述符格式

`STATUS = bit[5:0]`，`bit[11]` = WnR。

| STATUS | 含义 |
|---|---|
| 0x04~0x07 | 转换错误（level 0~3） |
| 0x08~0x0b | 访问标志错误 |
| 0x0c~0x0f | 权限错误 |
| 0x10 | 同步外部中止 |
| 0x11 | 异步外部中止 |
| 0x18 / 0x19 | 同步 / 异步奇偶校验错误 |
| 0x21 | 对齐错误 |
| 0x22 | 调试事件 |

### 3.3 常见值速查

| Oops 码 | 格式 | 含义 |
|---|---|---|
| `5` | 短 | 读，段转换错误（NULL 附近地址最常见） |
| `7` / `17` | 短 | 读，页转换错误（17 中 domain=1） |
| `805` / `807` / `817` | 短 | 写，转换错误 |
| `80d` / `80f` / `81f` | 短 | 写，权限错误（写只读内存） |
| `1` / `801` | 短 | 读 / 写，对齐错误 |
| `8` / `808` | 短 | 读 / 写，同步外部中止 |
| `406` / `1406` | 短 | 不精确外部中止（bit 12 为 ExT，部分 SoC 会置位） |
| `206` / `207` | LPAE | 读，转换错误（level 2 / 3） |
| `a06` / `a07` | LPAE | 写，转换错误 |
| `20f` / `a0f` | LPAE | 读 / 写，权限错误 |

## 4. 地址空间布局

默认 `CONFIG_VMSPLIT_3G`（`PAGE_OFFSET = 0xC0000000`）：

| 起始 | 结束 | 区域 |
|---|---|---|
| `0x00000000` | `0xBEFFFFFF` | 用户空间 |
| `0xBF000000` | `0xBFFFFFFF` | **模块区**（PAGE_OFFSET − 16MB） |
| `0xC0000000` | high_memory | lowmem（线性映射：kmalloc、内核镜像） |
| high_memory + 8MB | `0xFF7FFFFF` 附近 | vmalloc / ioremap |
| `0xFFC00000` 附近 | — | fixmap、kmap |
| `0xFFFF0000` | — | 异常向量页 |

**注意：**
- 其他划分：`VMSPLIT_2G` → `PAGE_OFFSET = 0x80000000`；`VMSPLIT_1G` → `0x40000000`。按 `.config` 中的 `CONFIG_PAGE_OFFSET` 重新判断。
- 32 位下 `LIST_POISON1/2`（0x100/0x122）与 NULL+偏移重叠，两种可能都要考虑。
- ERR_PTR 位于 `0xFFFFF001`~`0xFFFFFFFF`。
- 高端内存（HIGHMEM）页没有固定映射，必须 `kmap`/`kmap_local_page` 后访问；直接用 `page_address()` 得到 NULL 是常见错误。

示例归类：`pc = bf0001c4` 模块区；`r4 = c2c45080` lowmem（priv）；`r6 = 0` 出错基址。

## 5. 寄存器与状态解读

### 5.1 AAPCS 调用约定

| 寄存器 | 别名 | 用途 | 出错时是否可信 |
|---|---|---|---|
| r0~r3 | a1~a4 | 参数 / 返回值 / 临时 | **不太可信** |
| r4~r8 | v1~v5 | 被调用者保存 | **最可信** |
| r9 | sb | 平台寄存器（Linux 中一般作被调用者保存） | 较可信 |
| r10 | sl | 被调用者保存 | 较可信 |
| r11 | fp | ARM 模式下的帧指针 | 用于回溯 |
| r7 | — | **Thumb-2 内核中的帧指针** | 用于回溯 |
| r12 | ip | 过程内临时寄存器 | 不可信 |
| r13 | sp | 栈指针 | — |
| r14 | lr | 链接寄存器 | 即 `LR is at` |
| r15 | pc | 程序计数器 | 即 `PC is at` |

### 5.2 psr（CPSR）

示例：`psr: 60000193`

| 位 | 名称 | 示例值 | 含义 |
|---|---|---|---|
| 31~28 | N Z C V | 0x6 → nZCv | 条件标志 |
| 8 | A | 1 | 异步中止（不精确外部中止）已屏蔽 |
| 7 | **I** | **1** | **IRQ 已屏蔽** |
| 6 | F | 0 | FIQ 未屏蔽 |
| 5 | T | 0 | 0 = ARM 状态；1 = Thumb 状态 |
| 4~0 | M | 0x13 | 处理器模式，见下表 |

| M | 模式 | 含义 |
|---|---|---|
| 0x10 | USR | 用户态 |
| 0x11 | FIQ | 快速中断 |
| 0x12 | IRQ | 中断（Linux 会很快切换到 SVC） |
| **0x13** | **SVC** | **内核态正常运行模式** |
| 0x17 | ABT | 中止 |
| 0x1B | UND | 未定义指令 |
| 0x1F | SYS | 系统模式 |

### 5.3 Flags 行

`Flags: nZCv  IRQs off  FIQs on  Mode SVC_32  ISA ARM  Segment none` 是 psr 的可读版本：

- `IRQs off` 而调用栈中没有 `__irq_svc`/`__irq_usr` → **出错时持有 `spin_lock_irq*` 或处于 `local_irq_disable` 区间**
- `ISA Thumb` → 出错时处于 Thumb 状态，Code 行按 16 位半字解读
- `Segment user`（旧内核）→ 处于 `set_fs(USER_DS)` 状态

### 5.4 其他行

| 行 | 含义 |
|---|---|
| `Control: 10c5387d` | SCTLR（MMU、cache、对齐检查等开关），一般不需要关注；bit 1（A）为对齐检查 |
| `Table: 1234404a` | TTBR0，页表基址 |
| `DAC: 00000051` | 域访问控制寄存器 |
| `Stack: (A to B)` 及后续十六进制 | 栈内容转储，可以手工查找返回地址和局部变量 |

## 6. 调用栈阅读

### 6.1 格式

```
[<函数地址>] (函数名) from [<返回地址>] (调用者+偏移/大小)
```

- 每行的**右半部分**是"从哪里被调用的"：`from [<c0187e3c>] (__handle_irq_event_percpu+0x50/0x1d4)` 表示 `foo_irq_handler` 是被 `__handle_irq_event_percpu+0x50` 调用的
- 第一行左侧的函数没有偏移，出错偏移要看 `PC is at` 行
- 符号化时，右侧的 "调用者+偏移" 是返回地址，应按偏移 − 4（ARM）或 − 2（Thumb）定位调用指令；`faddr2line` 和 `decode_stacktrace.sh` 会处理

### 6.2 异常入口

| 函数 | 含义 |
|---|---|
| `__irq_svc` | 内核态（SVC）被 IRQ 打断，下面的帧是被打断的代码 |
| `__irq_usr` | 用户态被 IRQ 打断 |
| `vector_swi` / `ret_fast_syscall` | 系统调用 |
| `__dabt_svc` / `__dabt_usr` | 内核态 / 用户态数据中止 |
| `__pabt_svc` / `__pabt_usr` | 内核态 / 用户态取指中止 |
| `__und_svc` | 内核态未定义指令 |
| `Exception stack(...)` | 紧跟在异常入口后，打印异常时保存的寄存器区 |
| `ret_from_fork` → `kthread` | 内核线程 |

### 6.3 回溯器差异

| 配置 | 特点 |
|---|---|
| `CONFIG_ARM_UNWIND`（基于 unwind 表，Thumb-2 内核必需） | 依赖编译时生成的 `.ARM.exidx`；汇编函数缺少注解时会断链 |
| `CONFIG_FRAME_POINTER`（ARM 模式，基于 fp） | 较可靠；手写汇编破坏 fp 时会出现乱码 |

调用栈过短、在某个汇编函数处中断、或出现 `Unable to unwind`/`no frame pointer` 时，回溯器失效，不代表调用关系就是这样。可以手工扫描 `Stack:` 转储中落在内核代码区（`c0xxxxxx`、`bfxxxxxx`）的值作为线索。

## 7. 从 PC 到源码行

```bash
# 有调试信息
./scripts/faddr2line path/to/foo_sensor.ko foo_irq_handler+0x1c/0x9c
bash scripts/symbolize.sh -e vmlinux -m <ko目录> -k <内核源码> -c arm-linux-gnueabihf- oops.log

# 反汇编
arm-linux-gnueabihf-objdump -dr foo_sensor.ko | awk '/<foo_irq_handler>:/,/^$/'

# 解码 Code 行（ARM 模式为 32 位字；Thumb 为 16 位半字，例如 "Code: 4604 6c80 (6900)"）
echo "Code: e92d4070 e1a04001 e5946048 e3a05001 (e5960010)" | \
    ARCH=arm CROSS_COMPILE=arm-linux-gnueabihf- ./scripts/decodecode
```

**Thumb-2 内核**（`CONFIG_THUMB2_KERNEL=y`）：objdump 反汇编时如果出现大量乱码，加 `-M force-thumb`；函数地址的最低位为 1 表示 Thumb 入口，计算偏移时要去掉。

## 8. 寄存器回推

方法与 ARM64 相同（见 oops-anatomy-arm64.md 第 6.2 节）。用示例演示：

| 机器码 | 汇编 | 含义 |
|---|---|---|
| `e92d4070` | `push {r4, r5, r6, lr}` | 函数序言，保存 callee-saved 寄存器 |
| `e1a04001` | `mov r4, r1` | r4 = 第 2 个参数 = `dev_id` = `priv` |
| `e5946048` | `ldr r6, [r4, #0x48]` | r6 = `priv` 偏移 0x48 的成员（`priv->ctx`） |
| `e3a05001` | `mov r5, #1` | 无关（与寄存器转储中 r5 = 1 吻合） |
| **`e5960010`** | **`ldr r0, [r6, #0x10]`** | **读 r6 偏移 0x10 → 出错** |

核对：`r6 + 0x10 = 0x10 = 故障地址` ✅；`r0` 仍是 irq 号 `0x2d`，说明出错指令没有完成；`r4 = r1 = priv` 有效。

> 32 位结构体布局与 64 位不同（指针 4 字节），**偏移必须用 32 位编译产物查**：`pahole --hex -C foo_priv foo_sensor.ko`（32 位 .ko）。

### 常见指令速查

| ARM 指令 | Thumb-2 对应 | 含义 | 关注 |
|---|---|---|---|
| `ldr rT, [rN, #imm]` | `ldr rT, [rN, #imm]` | 读 4 字节 | 基址 rN |
| `ldrb` / `ldrh` / `ldrsh` | 同 | 读 1/2 字节 | 同上 |
| `ldrd rT, rT2, [rN]` | 同 | 读 8 字节（要求 8 字节对齐，否则对齐错误） | 对齐 |
| `str` / `strb` / `strh` / `strd` | 同 | 写 | 基址 rN |
| `ldr rT, [rN, rM, lsl #2]` | 同 | 数组访问 | 索引 rM 越界 |
| `ldm rN, {...}` / `stm` / `push` / `pop` | 同 | 多寄存器读写 | `pop {..., pc}` 读到坏值 → 踩栈 |
| `ldrex` / `strex` | 同 | 独占访问（spinlock、atomic） | 锁地址是否有效、是否在 Device 内存上 |
| `blx rN` | `blx rN` | 通过函数指针调用 | **rN 是否有效** |
| `bx lr` | `bx lr` | 返回 | lr 被破坏 |
| `.word 0xe7f001f2` | `0xde02` | BUG() | 看 `kernel BUG at` |

## 9. 不精确外部中止（imprecise external abort）专项

这是 ARMv7 平台（i.MX6、AM335x、Zynq、全志等）最常见、也最容易误判的问题。

### 9.1 特征

```
Unhandled fault: imprecise external abort (0x1406) at 0xb6f2c000
```

- **`at` 后面的地址和 `PC is at` 都不可信**：写操作经过写缓冲后，总线错误在若干条指令之后才返回
- 经常落在毫不相关的函数里，甚至落在用户态进程中（`at` 后面是用户地址）
- 早期启动阶段可能表现为：在某处突然 panic，每次位置略有不同

### 9.2 常见原因

1. 访问外设寄存器时**时钟门控关闭**（例如 i.MX 的 CCM CCGR 未打开）、电源域关闭或处于复位
2. 访问的物理地址没有对应外设（DTS 中 `reg` 写错）
3. 外设对访问宽度有要求（例如只支持 32 位访问，却被 `readb`/`writeb` 访问）
4. DMA 访问非法地址
5. 访问 PCIe 等总线上不存在的设备

### 9.3 定位方法

```c
writel(val, base + REG);
mb();                       /* 内含 dsb，强制等待写完成，错误会在这里附近暴露 */
(void)readl(base + REG);    /* 回读也能让写操作提交 */
```

- 在可疑驱动的寄存器访问后加 `mb()` 或回读，把错误"拉"到真正的出错位置附近
- 结合 `initcall_debug` 看最后一个开始但未完成的 initcall
- 检查 clk、regulator、reset、power-domain 的获取和使能是否早于第一次寄存器访问；检查 runtime PM 状态
- 用 `devmem`（用户态）或 U-Boot `md` 读同一地址做交叉验证
- 临时在启动参数加 `clk_ignore_unused`、`pd_ignore_unused`：若问题消失，基本可以确定是时钟或电源域被关闭导致

## 10. ARM32 特有问题

| 问题 | 特征 | 说明与处理 |
|---|---|---|
| 对齐错误 | FSR 1/801，或 `/proc/cpu/alignment` 计数增长 | ARMv5 及更早不支持非对齐访问；ARMv7 对 `ldrd/strd/ldm/stm` 和 Device 内存仍要求对齐。packed 结构体、网络协议头解析常见；使用 `get_unaligned()`/`put_unaligned()` |
| 高端内存 | 访问 `page_address()` 返回的 NULL | HIGHMEM 页需 `kmap_local_page()`；DMA 缓冲区不要假定在 lowmem |
| 非一致性 DMA | 通常不会 Oops，而是数据错误 | ARMv7 多数 SoC 的 DMA 非一致；流式 DMA 必须正确 `dma_sync_*`，方向不能写错 |
| ARM/Thumb 状态错乱 | 未定义指令、乱跳 | 汇编函数缺少 `ENTRY/ENDPROC`，或函数指针最低位被清除 |
| 32 位溢出 | 计算出的地址或长度异常 | `jiffies` 回绕（用 `time_after()`）、`size_t` 乘法溢出（用 `array_size()`）、`phys_addr_t` 在 LPAE 下为 64 位，打印要用 `%pa` |
| 栈小 | 栈溢出 | ARM32 内核栈只有 8KB（`THREAD_SIZE`），比 ARM64 的 16KB 小，大局部变量更容易溢出 |
| 向量页 / 用户辅助页 | 地址 `0xffff0xxx` | 内核向量区，与 kuser helper 相关，一般是代码跳转错误 |

## 11. 特征 → 可能原因速查

| 特征 | 最可能的原因 | 下一步 |
|---|---|---|
| Oops: 5/7，地址小，在 IRQ 处理函数中 | 中断注册早于资源初始化；remove 时释放顺序错误 | 检查 probe/remove 顺序 |
| 地址 0x100/0x122 | LIST_POISON，或 NULL + 0x100/0x122 | 同时检查两种可能 |
| 地址 `0x6b6b6b6b` | UAF | KASAN（ARM32 从 5.11 起支持）/ `slub_debug=FZPU` |
| 地址 `0xfffffff4` 等 | ERR_PTR 未检查 | `IS_ERR()` |
| 80d/80f/81f | 写只读内存（const、rodata、代码段） | 查找被写变量 |
| `Unhandled prefetch abort`，pc 在模块区 | 已卸载模块的回调被调用 | 检查 exit/remove 中的注销 |
| imprecise external abort | 时钟/电源域关闭、地址错误、访问宽度错误 | 见第 9 节 |
| `Oops - undefined instruction` | 代码被破坏、跳到数据区、ARM/Thumb 错乱 | 看 lr；Code 行是否像代码 |
| 对齐错误 | packed 结构体、`__iomem` 上的 memcpy、`ldrd` 未对齐 | `get_unaligned`、`memcpy_fromio` |
| 调用栈很短或乱码 | 回溯器失效或栈被破坏 | 手工扫描 `Stack:` 转储 |

## 12. 分析检查清单

- [ ] 确认是 `[#1]`
- [ ] 判断 FSR 格式（bit 9：LPAE 与否），解码读/写与错误类型
- [ ] 是否为不精确外部中止（若是，pc 与地址都不可信，转第 9 节）
- [ ] 按 `CONFIG_PAGE_OFFSET` 归类故障地址和寄存器值
- [ ] psr/Flags：IRQ 是否屏蔽、处理器模式、ARM 还是 Thumb
- [ ] 调用栈中的异常入口（`__irq_svc` / `__dabt_svc` / `vector_swi` 等）
- [ ] 解码 Code 行出错指令，核对"基址 + 偏移 = 故障地址"
- [ ] 用 32 位编译产物的 pahole 结果对应成员
- [ ] 从 r4~r10 找上一层指针
- [ ] faddr2line 定位源码行；回答"这个指针为什么在此时无效"