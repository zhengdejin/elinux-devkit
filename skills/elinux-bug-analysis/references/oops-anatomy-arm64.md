# ARM64 Oops 解剖

## 1. 标注示例

下面是一个完整的 ARM64 Oops（内核 6.1），右侧 `◀` 为解读。第 6 节会基于这个例子完整演示寄存器回推。

```
Unable to handle kernel NULL pointer dereference at virtual address 0000000000000010   ◀ ① 类型 + 故障地址（NULL+0x10）
Mem abort info:
  ESR = 0x0000000096000005                       ◀ ② 异常综合征寄存器
  EC = 0x25: DABT (current EL), IL = 32 bits     ◀    内核态数据访问异常
  SET = 0, FnV = 0                               ◀    FnV=0：FAR 有效
  EA = 0, S1PTW = 0                              ◀    EA=0：不是外部中止
  FSC = 0x05: level 1 translation fault          ◀    转换错误：地址没有映射
Data abort info:
  ISV = 0, ISS = 0x00000005
  CM = 0, WnR = 0                                ◀    WnR=0：读访问
user pgtable: 4k pages, 48-bit VAs, pgdp=0000000041234000
[0000000000000010] pgd=0000000000000000, p4d=0000000000000000
Internal error: Oops: 0000000096000005 [#1] PREEMPT SMP    ◀ ③ [#1] 第一次 Oops；冒号后的数值就是 ESR
Modules linked in: foo_sensor(O)                 ◀ ④ (O)：树外模块
CPU: 2 PID: 0 Comm: swapper/2 Tainted: G           O       6.1.75 #1   ◀ ⑤ 被打断的任务是 idle
Hardware name: Rockchip RK3588 EVB1 V10 Board (DT)
pstate: 604000c5 (nZCv daIF +PAN -UAO -TCO -DIT -SSBS BTYPE=--)       ◀ ⑥ daIF：IRQ 和 FIQ 已屏蔽；低 4 位 0x5 = EL1h
pc : foo_irq_handler+0x34/0x120 [foo_sensor]     ◀ ⑦ 出错指令位置：函数+偏移/函数大小 [模块]
lr : __handle_irq_event_percpu+0x5c/0x240        ◀ ⑧ 返回地址（调用者）
sp : ffff800008013e90                            ◀    ffff8000... 区：IRQ 栈 / vmap 栈
x29: ffff800008013e90 x28: ffff000101ab8000 x27: 0000000000000000
x26: 0000000000000000 x25: ffff800009b2d000 x24: ffff000100d4e600
x23: 0000000000000000 x22: 0000000000000000 x21: ffff000100d4e600
x20: 000000000000002d x19: ffff000102c45080 x18: 0000000000000000   ◀ x19 是有效的内核指针（线性映射区）
x17: 0000000000000000 x16: 0000000000000000 x15: 0000000000000000
...
x2 : 0000000000000000 x1 : ffff000102c45080 x0 : 0000000000000000   ◀ x0 = 0；x1 = x19（dev_id）
Call trace:                                       ◀ ⑨ 调用栈，从内到外
 foo_irq_handler+0x34/0x120 [foo_sensor]
 __handle_irq_event_percpu+0x5c/0x240
 handle_irq_event+0x4c/0xc0
 handle_fasteoi_irq+0xa8/0x1f0
 generic_handle_domain_irq+0x2c/0x44
 gic_handle_irq+0x50/0x130                        ◀    GIC 中断入口
 call_on_irq_stack+0x2c/0x60
 do_interrupt_handler+0x80/0x84
 el1_interrupt+0x34/0x70
 el1h_64_irq_handler+0x18/0x24
 el1h_64_irq+0x64/0x68                            ◀ ⑩ 异常入口：EL1 被 IRQ 打断（内核态被打断）
 arch_cpu_idle+0x18/0x2c                          ◀    被打断的代码：idle 循环
 default_idle_call+0x50/0x114
 do_idle+0x20c/0x270
 cpu_startup_entry+0x28/0x30
 secondary_start_kernel+0x130/0x14c
 __secondary_switched+0xb0/0xb4
Code: a90153f3 aa0103f3 f9402660 52800021 (f9400800)   ◀ ⑪ 出错指令附近的机器码，括号内是出错指令
---[ end trace 0000000000000000 ]---
Kernel panic - not syncing: Oops: Fatal exception in interrupt    ◀ ⑫ 结果：中断中 Oops 必然 panic
SMP: stopping secondary CPUs
Kernel Offset: disabled                           ◀ ⑬ KASLR 偏移；非 disabled 时，裸地址要先减去偏移
CPU features: 0x...
Memory Limit: none
---[ end Kernel panic - not syncing: Oops: Fatal exception in interrupt ]---
```

**一句话结论（演示）**：IRQ 处理函数从有效的 `priv`（x19）中读出 `priv->ctx`（偏移 0x48）为 NULL，再读取 `ctx` 偏移 0x10 的成员时出错。下一步要回答"为什么中断触发时 `priv->ctx` 还是 NULL"，通常是初始化顺序问题（见 bug-pattern-library）。

## 2. 首行类型速查

ARM64 的 `do_mem_abort` / `die` 会输出以下几种首行：

| 首行 | 含义 | 常见原因 |
|---|---|---|
| `Unable to handle kernel NULL pointer dereference at virtual address X` | X < PAGE_SIZE | 空指针或空指针 + 成员偏移 |
| `Unable to handle kernel paging request at virtual address X` | X 无映射或权限不符 | 野指针、UAF、ERR_PTR、毒化值、越过映射末尾 |
| `Unable to handle kernel write to read-only memory at virtual address X` | 写只读页 | 写 const/rodata、写代码段 |
| `Unable to handle kernel execute from non-executable memory at virtual address X` | 取指权限错误 | 函数指针指向数据区或栈 |
| `Unable to handle kernel access to user memory outside uaccess routines at virtual address X` | PAN 拦截 | 直接解引用 `__user` 指针 |
| `Internal error: Oops - BUG: 00000000f2000800` | BUG()/BUG_ON() | 前面一般有 `kernel BUG at file:line` |
| `Internal error: Oops - undefined instruction` | EC=0 | 代码被破坏、跳到数据区、使用了不支持的指令 |
| `Internal error: Oops - BTI` / `- FPAC` / `- CFI` | 控制流保护触发 | 函数指针或返回地址被破坏、函数类型不匹配 |
| `SError Interrupt on CPU N, code 0x...` | 异步系统错误 | 外设未上电或时钟关闭、总线错误、ECC |
| `Insufficient stack space to handle exception!` + `kernel stack overflow` | 内核栈溢出 | 递归过深、栈上大数组、中断嵌套 |

## 3. ESR 常见值速查

完整解码使用 `scripts/esr_decode.py <ESR> --far <FAR>`。下面是高频值，可直接对照：

| ESR | EC | 含义 | 典型原因 |
|---|---|---|---|
| `0x96000004`~`0x96000007` | 0x25 | 读，转换错误（level 0~3） | NULL/野指针/已释放映射 |
| `0x96000044`~`0x96000047` | 0x25 | 写，转换错误（level 0~3） | 同上，写访问 |
| `0x9600000d`~`0x9600000f` | 0x25 | 读，权限错误（level 1~3） | PAN 拦截读用户地址 |
| `0x9600004d`~`0x9600004f` | 0x25 | 写，权限错误（level 1~3） | 写 rodata/const/代码段 |
| `0x96000010` / `0x96000050` | 0x25 | 读/写，同步外部中止 | 外设未上电、时钟关闭、地址落在总线空洞 |
| `0x96000210` / `0x96000250` | 0x25 | 同上，EA=1 | 同上，较新的 CPU 常见这种形式 |
| `0x96000021` / `0x96000061` | 0x25 | 读/写，对齐错误 | 对 `__iomem` 用 memcpy 或非对齐访问 |
| `0x96000035` / `0x96000075` | 0x25 | 不支持的独占/原子访问 | 在 Device/非 cacheable 内存上用原子操作或 spinlock |
| `0x86000004`~`0x86000007` | 0x21 | 取指，转换错误 | 跳转到无映射地址：回调指向已卸载模块、函数指针被破坏 |
| `0x8600000d`~`0x8600000f` | 0x21 | 取指，权限错误 | 执行不可执行内存（数据区、栈） |
| `0x8a000000` | 0x22 | PC 未对齐 | 跳转目标被破坏 |
| `0x9a000000` | 0x26 | SP 未对齐 | 栈指针被破坏 |
| `0x02000000` | 0x00 | 未定义指令 | 代码被覆盖、跳到数据区、`-march` 不匹配 |
| `0xbe000000` / `0xbf00xxxx` | 0x2F | SError（架构定义 / 实现定义） | 见第 10 节 |
| `0xf2000800` | 0x3C | BRK #0x800 | BUG()/BUG_ON() |
| `0xf20009xx` | 0x3C | BRK #0x9xx | KASAN（SW_TAGS / HW_TAGS 相关） |
| `0xf20055xx` | 0x3C | BRK #0x55xx | UBSAN trap |
| `0xf2008xxx` 及以上 | 0x3C | BRK ≥0x8000 | Kernel CFI 失败 |
| `0x92000xxx` | 0x24 | 用户态数据访问异常 | 用户态崩溃（通常由内核正常处理，不产生 Oops） |

**快速心算**：`ESR[31:26]` 是 EC；`ESR[6]`（0x40）为 1 表示写；`ESR[5:0]` 是 FSC。

## 4. 地址空间布局（判断 FAR 和寄存器值落在哪个区）

### 4.1 内核 ≥ 5.4，4K 页，48-bit VA（6.x 典型布局）

| 起始 | 结束 | 区域 |
|---|---|---|
| `0x0000000000000000` | `0x0000ffffffffffff` | 用户空间 |
| `0xffff000000000000` | `0xffff7fffffffffff` | 线性映射（kmalloc、页分配器内存） |
| `[0xffff600000000000` | `0xffff7fffffffffff]` | KASAN shadow（开启 KASAN 时，与线性映射高端重叠） |
| `0xffff800000000000` | `0xffff80007fffffff` | 模块区（2GB，部分版本为 128MB） |
| `0xffff800080000000` | `0xfffffbffefffffff` | vmalloc（含内核镜像、vmap 栈、ioremap） |
| `0xfffffbfff0000000` | `0xfffffbffffffffff` | fixmap、PCI I/O |
| `0xfffffc0000000000` | `0xfffffdffffffffff` | vmemmap（struct page 数组） |

> 不同小版本的模块区、vmalloc 区边界不同。精确布局以对应版本的 `Documentation/arch/arm64/memory.rst`（旧版本在 `Documentation/arm64/memory.rst`）为准。

### 4.2 内核 < 5.4（布局**倒置**）

| 区域 | 起始 |
|---|---|
| vmalloc / 模块 / 内核镜像 | `0xffff000000000000` 起 |
| 线性映射 | `0xffff800000000000` 起 |

**这一点非常容易判断错**：同一个 `0xffff8000...` 地址，在 4.19 上是线性映射，在 6.1 上是 vmalloc/镜像区。先确认内核版本。

### 4.3 其他 VA 位数

| 配置 | 线性映射起始（≥5.4） |
|---|---|
| 39-bit VA（常见于 Android/小内存设备） | `0xffffff8000000000` |
| 52-bit VA（LPA/LPA2） | `0xfff0000000000000` |

### 4.4 示例中的地址归类

| 值 | 区域 | 结论 |
|---|---|---|
| `x19 = ffff000102c45080` | 线性映射 | 合法的 kmalloc 对象（priv） |
| `sp = ffff800008013e90` | vmalloc 区 | IRQ 栈（VMAP_STACK） |
| `x0 = 0` | NULL | 出错基址 |

## 5. 从 PC 到源码行

### 5.1 有调试信息（首选）

```bash
# 内核源码自带，自动处理内联展开
./scripts/faddr2line vmlinux func+0x34/0x120
./scripts/faddr2line path/to/foo_sensor.ko foo_irq_handler+0x34/0x120

# gdb 方式
gdb-multiarch path/to/foo_sensor.ko
(gdb) list *(foo_irq_handler+0x34)
(gdb) info line *(foo_irq_handler+0x34)
(gdb) disassemble /s foo_irq_handler          # 源码与汇编混排

# 整段日志
bash scripts/symbolize.sh -e vmlinux -m <ko目录> -k <内核源码> -c aarch64-linux-gnu- oops.log
```

`faddr2line` 输出中出现 `(inlined by)` 时，说明出错点在被内联的函数里，**真正的出错源码行是第一行**，后面几行是内联链。

### 5.2 没有调试信息

```bash
# 反汇编出错函数（.ko 需要 -r 显示重定位，否则跳转/调用目标看不懂）
aarch64-linux-gnu-objdump -dr foo_sensor.ko | awk '/<foo_irq_handler>:/,/^$/'

# vmlinux 中的函数
aarch64-linux-gnu-objdump -d vmlinux --start-address=0x$(aarch64-linux-gnu-nm vmlinux | awk '$3=="func"{print $1}') \
    | head -n 200
```

找到函数起始地址 + 0x34 处的指令，应与 `Code:` 括号内的机器码一致。**不一致说明 .ko/vmlinux 与出错镜像不是同一次编译**，后续结论都不可信。

### 5.3 直接反汇编 Code 行

```bash
echo "Code: a90153f3 aa0103f3 f9402660 52800021 (f9400800)" | \
    ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- ./scripts/decodecode
```

### 5.4 KASLR

`Kernel Offset:` 不是 `disabled` 时，日志中的**裸地址**（如寄存器里的代码地址）需要先减去偏移再查符号。`函数+偏移` 形式不受 KASLR 影响，优先使用。调试阶段可加启动参数 `nokaslr`。

## 6. 寄存器回推方法

### 6.1 AArch64 调用约定（AAPCS64）

| 寄存器 | 用途 | 出错时是否可信 |
|---|---|---|
| x0~x7 | 参数 / 返回值 | **不太可信**：函数执行过程中会被覆盖 |
| x8 | 间接返回值地址 | 一般 |
| x9~x15 | 临时寄存器 | 不可信 |
| x16、x17 | IP0/IP1（链接器 veneer 使用） | 不可信 |
| x18 | 平台寄存器；开启 SCS 时为影子调用栈指针 | — |
| x19~x28 | **被调用者保存**（callee-saved） | **最可信**：函数常把参数保存在这里长期使用 |
| x29 | 帧指针（FP） | 用于栈回溯 |
| x30 | 链接寄存器（LR） | 即日志中的 `lr` |
| sp | 栈指针 | — |

### 6.2 回推步骤

1. **解码出错指令**，找出基址寄存器和偏移，例如 `ldr x0, [x0, #16]`：基址 x0，偏移 0x10。
2. **核对基址寄存器的值**：基址 + 偏移 应等于 FAR。不相等时，说明指令是变址寻址（`[xN, xM]`）或理解有误。
3. **偏移对应到结构体成员**：
   ```bash
   pahole --hex -C foo_ctx foo_sensor.ko        # 需要 .ko 含 BTF 或 DWARF
   gdb-multiarch foo_sensor.ko -ex 'ptype /o struct foo_ctx' -batch
   ```
4. **追溯基址寄存器从哪里来**：在反汇编中向上看是哪条指令给它赋值。
5. **到 callee-saved 寄存器（x19~x28）中找"上一层"指针**，通常就是函数参数或私有数据。

### 6.3 用示例完整演示

`Code: a90153f3 aa0103f3 f9402660 52800021 (f9400800)` 解码如下：

| 机器码 | 汇编 | 含义 |
|---|---|---|
| `a90153f3` | `stp x19, x20, [sp, #16]` | 保存 callee-saved 寄存器（函数序言） |
| `aa0103f3` | `mov x19, x1` | x19 = 第 2 个参数 = `dev_id` = `priv` |
| `f9402660` | `ldr x0, [x19, #0x48]` | x0 = `priv` 偏移 0x48 处的成员 |
| `52800021` | `mov w1, #1` | 无关 |
| **`f9400800`** | **`ldr x0, [x0, #0x10]`** | **读 x0 偏移 0x10 → 出错** |

对照寄存器：
- `x0 = 0`：出错指令还没执行完，x0 仍是上一条 ldr 的结果，即 `priv->(0x48) == NULL`
- `x0 + 0x10 = 0x10 = FAR` ✅ 自洽
- `x19 = x1 = ffff000102c45080`：priv 本身合法

用 pahole 确认成员：

```
$ pahole --hex -C foo_priv foo_sensor.ko
struct foo_priv {
	struct device *            dev;                  /*     0   0x8 */
	struct regmap *            regmap;               /*   0x8   0x8 */
	...
	struct foo_ctx *           ctx;                  /*  0x48   0x8 */
	...
};
$ pahole --hex -C foo_ctx foo_sensor.ko
struct foo_ctx {
	...
	u32                        status;               /*  0x10   0x4 */
```

于是对应源码为 `priv->ctx->status`，且 `priv->ctx == NULL`。结合"出错在硬中断上下文、被打断的是 idle"，最可能的根因是：**probe 中 `devm_request_irq()` 早于 `priv->ctx` 的分配**，或者 **remove/suspend 时先释放 ctx、后关中断**。

### 6.4 常见指令速查（看懂 Code 行和反汇编）

| 指令 | 含义 | 出错时关注 |
|---|---|---|
| `ldr xT, [xN, #imm]` | 从 xN+imm 读 8 字节 | 基址 xN |
| `ldr wT, [xN, #imm]` | 读 4 字节 | 同上 |
| `ldrb` / `ldrh` / `ldrsw` | 读 1/2/4 字节（带符号扩展） | 同上 |
| `str xT, [xN, #imm]` | 写 | 基址 xN；WnR=1 |
| `ldp x1, x2, [xN, #imm]` | 成对读 | 基址 xN |
| `ldr xT, [xN, xM, lsl #3]` | 数组访问 xN[xM] | 索引 xM 是否越界 |
| `ldar` / `stlr` | acquire 读 / release 写 | 常见于 `smp_load_acquire` |
| `ldxr` / `stxr` / `cas*` / `ldadd*` | 独占 / LSE 原子操作 | spinlock、atomic；锁地址是否有效 |
| `blr xN` | 通过函数指针调用 | **xN 是否有效**（EC=0x21 的常见来源） |
| `br xN` | 间接跳转 | 同上 |
| `ret` | 返回到 x30 | x30 被破坏 → 栈溢出/踩栈 |
| `brk #imm` | 断点 | BUG/WARN/KASAN/UBSAN/CFI |
| `paciasp` / `autiasp` | 指针认证 | FPAC 异常 |
| `bti c` | BTI 落点 | BTI 异常 |

## 7. pstate 解读

示例：`pstate: 604000c5 (nZCv daIF +PAN -UAO -TCO -DIT -SSBS BTYPE=--)`

| 字段 | 含义 | 分析价值 |
|---|---|---|
| `nZCv` | 条件标志，大写为置位 | 一般不需要关注 |
| `daIF` | **D**ebug、**A** SError、**I** IRQ、**F** FIQ 屏蔽位，**大写表示已屏蔽** | **I 大写：IRQ 已屏蔽** |
| `+PAN` | Privileged Access Never 生效 | 内核直接访问用户地址会被拦截 |
| `-UAO`、`-TCO`、`-DIT`、`-SSBS` | 其他特性位 | 一般不需要关注 |
| `BTYPE=--` | BTI 分支类型 | BTI 异常时关注 |
| 低 4 位 `0x5` | 异常级别与栈：`0x5`=EL1h，`0x4`=EL1t，`0x0`=EL0t | 确认是内核态出错 |

**判断规则：**

| IRQ 屏蔽 | 调用栈中有 IRQ 入口 | 解读 |
|---|---|---|
| 是 | 是 | 正常的硬中断处理 |
| 是 | 否 | **持有 `spin_lock_irq*` 或 `local_irq_disable` 期间出错**，检查临界区内做了什么 |
| 否 | 否 | 普通进程上下文 |

## 8. 调用栈阅读

### 8.1 方向与入口标记

- 第一行是出错函数，越往下越外层。
- 找到**异常入口函数**，就能分清"谁打断了谁"：

| 入口（6.x 命名） | 旧版命名（≤5.10） | 含义 |
|---|---|---|
| `el1h_64_irq` | `el1_irq` | 内核态被 IRQ 打断；它下面的帧是被打断的代码 |
| `el0t_64_irq` | `el0_irq` | 用户态被 IRQ 打断 |
| `el0t_64_sync` → `el0_svc` → `invoke_syscall` | `el0_sync` → `el0_svc` | 系统调用 |
| `el1h_64_sync` → `el1_abort` / `do_mem_abort` | `el1_sync` | 内核态同步异常（栈中出现时，通常是嵌套异常） |
| `call_on_irq_stack` | — | 切换到 IRQ 栈 |
| `ret_from_fork` → `kthread` | 同 | 内核线程 |
| `worker_thread` → `process_one_work` | 同 | workqueue |
| `irq_thread` → `irq_thread_fn` | 同 | 线程化中断 |
| `__do_softirq` / `handle_softirqs` | `__do_softirq` | 软中断 |

### 8.2 可靠性

- ARM64 基于帧指针回溯，一般不会出现 `?` 前缀的不可靠帧。
- **内联函数不会出现在调用栈中**，要用 `faddr2line` 展开。
- **尾调用**（`b func` 而非 `bl func`）会让中间一层"消失"。看到调用关系不连贯时，考虑尾调用。
- 出错函数是叶函数（不保存 LR）时，`lr` 是真实调用者，调用栈第二帧可能跳过一层。**两者不一致时，以 `lr` 为准**。
- 栈被破坏时，调用栈可能很短或包含乱码，此时调用栈本身就是"栈被踩"的证据。

## 9. 特征 → 可能原因速查

| ESR / FAR / 上下文特征 | 最可能的原因 | 下一步 |
|---|---|---|
| FAR 为小值，读，转换错误，在 IRQ 处理函数中 | 中断注册早于资源初始化；remove 时先释放资源、后关中断；`dev_id` 传错 | 检查 probe/remove 顺序 |
| FAR 为小值，在 probe 中 | `of_*`/`devm_*` 返回 NULL 未检查；`dev_get_drvdata` 尚未设置 | 检查返回值和 `platform_set_drvdata` 时机 |
| FAR = `0xdead000000000100` / `...122` | `list_del` 后仍访问节点 | 检查遍历与删除是否在同一把锁下 |
| FAR = `0x6b6b6b6b6b6b6b6b`（或相近） | UAF | 开 KASAN / `slub_debug=FZPU` |
| FAR ≈ `0xfffffffffffffff4` 等 | ERR_PTR(-ENOMEM 等) 未检查 | `IS_ERR()` |
| FAR 高位异常（非规范地址） | 内存踩踏、未初始化指针、位翻转 | KASAN；与合法值比对是否只差 1 bit |
| EC=0x21，FAR == pc，位于模块区 | 已卸载模块注册的回调仍被调用（定时器、工作队列、通知链、中断） | 检查 remove/exit 中的注销 |
| EC=0x21，pc 是随机值 | 函数指针或 ops 结构被破坏 | 看 `lr` 找发起者；KASAN |
| `0x96000210` 类，pc 在寄存器读写函数中 | 外设时钟或电源已关闭（runtime PM suspended 后访问） | 检查 `pm_runtime_get_sync`、`clk_prepare_enable` |
| `0x9600004f`（写权限） | 写 const 表、rodata、代码段 | 查找被写变量是否声明为 const |
| 对齐错误，地址在 ioremap 区 | 对 `__iomem` 使用 memcpy/memset，或直接解引用 | 改用 `memcpy_fromio`/`readl` |
| `0x96000035` | 在 Device/非 cacheable 内存上做原子操作 | 不要把锁或 atomic 放在 ioremap/`dma_alloc_coherent`（非一致性平台）内存中 |
| BRK `0x800` | BUG_ON 条件成立 | 直接看 `kernel BUG at file:line` |
| EC=0（未定义指令） | 跳到数据区、代码被覆盖、`-march` 过高 | 看 `lr` 和 Code 行是否像代码 |
| `Insufficient stack space` | 栈溢出 | 检查递归、大局部数组（`-Wframe-larger-than`）、`CONFIG_VMAP_STACK` |
| `access to user memory outside uaccess routines` | 直接解引用 `__user` 指针 | 改用 `copy_from_user`/`get_user`；用 sparse 检查 |

## 10. SError 与外部中止专项

### 10.1 区分

| 类型 | 同步 / 异步 | pc 是否精确 | 日志特征 |
|---|---|---|---|
| 同步外部中止（SEA） | 同步 | **精确** | `DABT`，`FSC = 0x10`，`EA = 1` |
| SError | 异步 | **不精确**，通常在出错指令之后若干条甚至若干函数 | `SError Interrupt on CPU` |

### 10.2 常见原因

1. 访问外设寄存器时，外设**时钟未开、电源域未上电或处于复位状态**（最常见）
2. 访问的地址没有挂接从设备（总线空洞），或总线超时
3. 写只读寄存器、访问宽度不被支持（例如对只支持 32 位访问的外设做 8 位访问）
4. DMA 访问了非法地址（SError 会出现在任意 CPU 上）
5. DDR 不稳定、ECC 错误（伴随 RAS 日志）

### 10.3 缩小范围的方法（仅用于调试）

```c
writel(val, base + REG);
dsb(sy);          /* 让总线错误尽早返回，SError 会落在这附近 */
isb();
```

- 在可疑的寄存器访问前后加打印，配合 `dsb(sy)` 二分定位
- 在 runtime PM 的 suspend/resume 回调和寄存器访问函数里打印电源状态：`pm_runtime_suspended(dev)`
- 在 U-Boot 或用户态用 `devmem` 读同一个寄存器，判断是否与驱动无关
- 查阅 SoC 手册中总线错误状态寄存器（部分 SoC 有 NoC/interconnect 错误记录）

## 11. 分析检查清单

- [ ] 确认是 `[#1]`，不是后续的连锁 Oops
- [ ] 解码 ESR：EC、读/写、FSC
- [ ] 归类 FAR：NULL+偏移 / ERR_PTR / 毒化值 / 用户地址 / 内核哪个区 / 非规范
- [ ] 按内核版本判断地址区（5.4 前后布局倒置）
- [ ] pstate 中 IRQ 是否屏蔽；调用栈中异常入口是什么
- [ ] 解码 Code 行出错指令，核对"基址 + 偏移 = FAR"
- [ ] 用 pahole 把偏移对应到成员
- [ ] 从 x19~x28 找上一层指针
- [ ] 用 faddr2line 定位源码行（注意 inlined by）
- [ ] 回答"这个指针为什么在此时无效"：初始化顺序、释放顺序、并发
