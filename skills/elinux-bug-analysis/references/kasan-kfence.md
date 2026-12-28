# 内存错误检测报告解读（KASAN / KFENCE / UBSAN / slub_debug / 其他）

## 1. 工具选型

| 工具 | 原理 | 能检测 | 开销 | 适用阶段 | 架构支持 |
|---|---|---|---|---|---|
| KASAN Generic | 编译器插桩 + 影子内存（1/8） | slab/page/vmalloc/全局/栈的越界、UAF、double free | CPU 约 1.5~3 倍；额外占用 1/8 RAM，slab 对象变大 | 开发、回归测试 | arm64、arm32（5.11+）、x86_64、riscv |
| KASAN SW_TAGS | 指针高 8 位标签（TBI），影子 1/16 | 同上（概率性，标签碰撞约 1/256） | 低于 Generic | 开发 | 仅 arm64 |
| KASAN HW_TAGS | ARM MTE 硬件标签 | slab/page/vmalloc（不覆盖栈和全局变量） | 低，可灰度量产 | 量产、灰度 | 支持 MTE 的 arm64 CPU（ARMv8.5-MemTag） |
| KFENCE | 采样 + guard page | slab 对象越界（单侧）、UAF、invalid free、对象尾部踩踏 | 极低 | **量产可开** | arm64、x86、arm32（5.18+）等 |
| slub_debug | redzone / poison，在分配、释放时校验 | 越界写（写到 redzone）、UAF 写、double free | 中；不需要重新编译（需 `CONFIG_SLUB_DEBUG`，多数配置默认开启） | 现场排查 | 全部 |
| UBSAN | 编译器插桩 | 数组越界（编译期已知大小）、移位越界、非法 bool/enum、未对齐 | 中 | 开发 | 全部 |
| DEBUG_LIST / LIST_HARDENED | 链表操作前后校验 | 链表损坏 | 极低 | 任意 | 全部 |
| DEBUG_PAGEALLOC / page_owner | 释放页取消映射 / 记录页分配栈 | 页级 UAF / 页泄漏与 double free | 中 | 开发 | 全部 |

**所有这些工具都有盲区：**
- **检测不到 DMA 设备的写入**（硬件写内存不经过 CPU 插桩）。DMA 写越界表现为"随机位置的内存被踩"，要用 `CONFIG_DMA_API_DEBUG` 或 IOMMU 排查
- 检测不到未插桩代码的访问：汇编、`KASAN_SANITIZE := n` 的文件、闭源 .ko
- 检测不到"读未初始化内存"（KMSAN 只支持 x86_64）
- Generic KASAN 需要额外约 1/8 内存，**512MB 以下的板子可能启动失败**，此时改用 KFENCE、slub_debug 或 SW_TAGS

## 2. KASAN 报告结构

内核 6.1，Generic 模式，右侧 `◀` 为解读：

```
==================================================================
BUG: KASAN: slab-use-after-free in foo_work_fn+0x48/0x1a0 [foo_sensor]     ◀ ① 类型 + 出错函数
Read of size 4 at addr ffff000104a3c210 by task kworker/2:1/87            ◀ ② 读/写、访问大小、地址、任务

CPU: 2 PID: 87 Comm: kworker/2:1 Tainted: G    B      O   6.1.75 #1
Workqueue: events foo_work_fn [foo_sensor]                                ◀    workqueue 上下文
Call trace:                                                                ◀ ③ 出错访问的调用栈
 dump_backtrace+0xd8/0x130
 show_stack+0x20/0x30
 dump_stack_lvl+0x68/0x84
 print_report+0x158/0x484
 kasan_report+0x98/0xe0
 __asan_load4+0x88/0xb0
 foo_work_fn+0x48/0x1a0 [foo_sensor]                                       ◀    第一个非 KASAN 函数 = 出错点
 process_one_work+0x2a8/0x6c0
 worker_thread+0x80/0x500
 kthread+0x10c/0x110
 ret_from_fork+0x10/0x20

Allocated by task 245:                                                     ◀ ④ 分配时的调用栈
 kasan_save_stack+0x2c/0x58
 __kasan_kmalloc+0x90/0xb8
 __kmalloc_node_track_caller+0x74/0x120
 devm_kmalloc+0x60/0x110
 foo_probe+0x7c/0x3b0 [foo_sensor]                                         ◀    devm 分配
 platform_probe+0x70/0xe0
 really_probe+0x15c/0x3a0

Freed by task 312:                                                         ◀ ⑤ 释放时的调用栈
 kasan_save_stack+0x2c/0x58
 kasan_save_free_info+0x38/0x60
 __kasan_slab_free+0xe4/0x150
 kfree+0xd0/0x2e0
 devres_release_all+0xb8/0x110                                             ◀    devm 资源在解绑时被释放
 device_unbind_cleanup+0x1c/0x84
 device_release_driver_internal+0x214/0x2a0
 driver_detach+0x58/0xa4
 bus_remove_driver+0x70/0x104
 driver_unregister+0x34/0x60
 foo_driver_exit+0x18/0x30 [foo_sensor]
 __arm64_sys_delete_module+0x1c4/0x2a0                                     ◀    rmmod 触发

Last potentially related work creation:                                    ◀ ⑥ 辅助栈：谁把这个 work 排进了队列
 kasan_save_stack+0x2c/0x58
 __kasan_record_aux_stack+0x9c/0xb0
 insert_work+0x34/0xd0
 __queue_work+0x1e0/0x5a0
 queue_work_on+0x80/0xa0
 foo_irq_handler+0x60/0x120 [foo_sensor]                                   ◀    在中断处理函数中排队

The buggy address belongs to the object at ffff000104a3c200               ◀ ⑦ 所属对象和 cache
 which belongs to the cache kmalloc-128 of size 128
The buggy address is located 16 bytes inside of                           ◀    对象内偏移 0x10，"freed" 表示已释放
 freed 128-byte region [ffff000104a3c200, ffff000104a3c280)

The buggy address belongs to the physical page:
page:fffffc0004128f00 refcount:1 mapcount:0 mapping:0000000000000000 index:0x0 pfn:0x144a3c
...
Memory state around the buggy address:                                     ◀ ⑧ 影子内存（每字节对应 8 字节内存）
 ffff000104a3c100: fa fb fb fb fb fb fb fb fb fb fb fb fb fb fb fb
 ffff000104a3c180: fc fc fc fc fc fc fc fc fc fc fc fc fc fc fc fc
>ffff000104a3c200: fa fb fb fb fb fb fb fb fb fb fb fb fb fb fb fb
                         ^
 ffff000104a3c280: fc fc fc fc fc fc fc fc fc fc fc fc fc fc fc fc
==================================================================
```

**演示结论**：rmmod 时 devres 释放了 priv，但中断处理函数排进队列的 `foo_work` 之后仍然执行，访问了已释放的 priv。根因是 remove 中**缺少 `cancel_work_sync()`**，或者 cancel 发生在中断释放之前（中断仍可再次排队）。见 bug-pattern-library 的生命周期类模式。

## 3. KASAN 报告类型

| 类型 | 含义 | 常见原因 |
|---|---|---|
| `slab-out-of-bounds` | kmalloc 对象越界 | 长度计算错误、off-by-one、用户传入长度未校验、柔性数组大小算错 |
| `slab-use-after-free`（旧版为 `use-after-free`） | slab 对象释放后访问 | 生命周期问题：异步上下文（中断、work、定时器、fops）比对象活得久 |
| `double-free` / `invalid-free`（旧版为 `double-free or invalid-free`） | 重复释放，或释放了非 kmalloc 指针 | 错误路径重复 kfree；手动 kfree 了 devm 内存；释放指针加了偏移 |
| `global-out-of-bounds` | 全局或静态数组越界 | 查表索引没有校验 |
| `stack-out-of-bounds` | 栈上数组越界 | 局部数组越界、使用了已返回函数的局部变量地址 |
| `vmalloc-out-of-bounds` | vmalloc 区越界（需 `CONFIG_KASAN_VMALLOC`） | 大缓冲区越界 |
| `use-after-free`（页级） | 页释放后访问 | `__free_pages` 后仍使用 |
| `wild-memory-access` | 访问非规范或非法地址 | 野指针 |
| `null-ptr-deref` | Generic 模式下截获的 NULL 附近访问 | 与 NULL Oops 相同 |
| `user-memory-access` | 内核直接访问用户地址 | 未使用 `copy_from_user` |
| `invalid-access` | 标签模式下标签不匹配，无法区分越界与 UAF | 结合分配、释放栈判断 |
| `alloca-out-of-bounds` | 变长数组（VLA）越界 | VLA 长度计算错误 |

**从描述行快速判断：**
- `located N bytes inside of freed X-byte region` → UAF，访问的是对象内偏移 N
- `located N bytes to the right of allocated X-byte region` → 向后越界 N 字节；N=0 通常是 off-by-one
- `located N bytes to the left of` → 向前越界（负索引）

## 4. 影子内存取值（Generic 模式）

| 值 | 含义 |
|---|---|
| `00` | 对应的 8 字节全部可访问 |
| `01`~`07` | 只有前 N 字节可访问（对象尾部不足 8 字节） |
| `fc` | slab redzone（对象之间的隔离区） |
| `fb` | slab 对象已释放 |
| `fa` | slab 对象已释放（该位置存放了释放元数据） |
| `fe` | 页 redzone |
| `ff` | 页已释放 |
| `f9` | 全局变量 redzone |
| `f1` / `f2` / `f3` | 栈左 / 中 / 右 redzone |
| `f8` | vmalloc 无效区域 |
| `ca` / `cb` | alloca 左 / 右 redzone |

> 具体取值以对应版本 `mm/kasan/kasan.h` 为准。标签模式（SW_TAGS/HW_TAGS）下影子内存存放的是标签，报告会打印 `Pointer tag: [f3], memory tag: [fe]`；memory tag 为 `fe` 表示已释放或无效内存，`ff` 为通配标签。

## 5. KASAN 分析步骤

1. **定位出错行**：在访问调用栈中跳过 `kasan_*`、`__asan_*`、`print_report` 等，第一个业务函数就是出错点，用 faddr2line 查行号。
2. **确定访问的成员**：用"对象内偏移"配合 `pahole --hex -C <struct>` 找到成员；访问大小（`Read of size 4`）可以帮助验证成员类型。
3. **UAF：对比三个栈**，回答以下问题：
   - 谁释放的？（Freed by）在什么流程中？（remove、close、错误路径、引用计数归零）
   - 谁在释放之后访问？（访问栈）属于什么上下文？（中断、work、定时器、fops、RCU 回调）
   - 释放者是否保证在释放前让访问者停止？（cancel_work_sync、del_timer_sync、free_irq、synchronize_rcu、引用计数）
4. **越界：对比所需长度与实际分配长度**，追溯长度的来源（用户输入、硬件寄存器、协议字段、`sizeof` 用错对象）。
5. **看辅助栈**（`Last potentially related work creation` / `call_rcu`）：它告诉你是谁安排了这次异步访问。
6. **默认只报告一次**：Generic KASAN 第一次报告后就不再报告（加 `kasan_multi_shot` 可以报告全部）。修复第一个问题后再跑。
7. **默认不停机**：报告后系统继续运行，之后的 Oops 往往是连锁反应。调试时加 `kasan.fault=panic`，让问题停在第一现场。

## 6. KFENCE

### 6.1 报告示例

```
==================================================================
BUG: KFENCE: use-after-free read in foo_work_fn+0x48/0x1a0 [foo_sensor]

Use-after-free read at 0x00000000d8a3c3f0 (in kfence-#37):
 foo_work_fn+0x48/0x1a0 [foo_sensor]
 process_one_work+0x2a8/0x6c0
 worker_thread+0x80/0x500
 kthread+0x10c/0x110
 ret_from_fork+0x10/0x20

kfence-#37: 0x00000000a1b2c3d4-0x000000004e5f6a7b, size=128, cache=kmalloc-128

allocated by task 245 on cpu 1 at 35.123456s:
 devm_kmalloc+0x60/0x110
 foo_probe+0x7c/0x3b0 [foo_sensor]
 ...

freed by task 312 on cpu 0 at 80.654321s:
 devres_release_all+0xb8/0x110
 ...

CPU: 2 PID: 87 Comm: kworker/2:1 Tainted: G    B      O   6.1.75 #1
==================================================================
```

> 地址默认经过哈希，看起来不连续。需要真实地址时加启动参数 `no_hash_pointers`（仅用于调试）。

### 6.2 报告类型

| 类型 | 含义 | 注意事项 |
|---|---|---|
| `out-of-bounds read/write` | 访问到对象所在页旁边的 guard page | 报告中有 `(8B right of kfence-#12)` 这类描述 |
| `use-after-free read/write` | 访问已释放的 KFENCE 对象 | 处理方式同 KASAN UAF |
| `invalid free` | 释放的地址不是对象起始或重复释放 | — |
| `memory corruption` | **释放时**发现对象尾部（对象与页尾之间）被写过 | 打印 `Corrupted memory at 0x... [ 0xac . . . ]`；**这里的栈是释放栈，不是写坏的现场**，写坏者通常是对象所有者自己越界写 |
| `invalid read/write` | 访问 KFENCE 池中不属于任何对象的地址 | 野指针 |

### 6.3 使用要点

- KFENCE 是**采样**的：默认每 100ms 才让一次分配进入 KFENCE 池，偶现问题可能要长时间压测才能命中
- 测试时提高采样频率：`kfence.sample_interval=1`（或 10），并增大 `CONFIG_KFENCE_NUM_OBJECTS`
- 运行时调整：`echo 10 > /sys/module/kfence/parameters/sample_interval`
- 查看状态：`/sys/kernel/debug/kfence/stats`、`/sys/kernel/debug/kfence/objects`
- 每个对象随机放在页的左侧或右侧，**一次分配只能检测一个方向的越界**
- 只覆盖 slab 分配，不覆盖栈、全局变量和页分配器

## 7. UBSAN

### 7.1 报告示例

```
================================================================================
UBSAN: array-index-out-of-bounds in drivers/misc/foo/foo_core.c:212:17
index 8 is out of range for type 'u32 [8]'
CPU: 1 PID: 412 Comm: foo_app Tainted: G           O       6.1.75 #1
Call trace:
 ...
 __ubsan_handle_out_of_bounds+0xb8/0xf0
 foo_set_channel+0x84/0x120 [foo_sensor]
 ...
================================================================================
```

UBSAN 直接给出文件、行号、列号，通常是最容易定位的一类报告。

### 7.2 常见类型

| 类型 | 示例描述 | 说明 |
|---|---|---|
| `array-index-out-of-bounds` | `index 8 is out of range for type 'u32 [8]'` | 只对编译期已知大小的数组生效 |
| `shift-out-of-bounds` | `shift exponent 32 is too large for 32-bit type 'unsigned int'` | **不同架构结果不同**（ARM 和 x86 对超范围移位的处理不同），能解释"只在某个平台出问题" |
| `signed-integer-overflow` | `2147483647 + 1 cannot be represented in type 'int'` | 部分版本默认未启用 |
| `invalid-load` | `load of value 2 is not a valid value for type '_Bool'` | 未初始化或内存被踩 |
| `misaligned-access` | `load of misaligned address ... for type 'u32'` | 需 `CONFIG_UBSAN_ALIGNMENT`；arm64 上噪声较多 |
| `object-size-mismatch` | — | 类型转换错误 |

开启 `CONFIG_UBSAN_TRAP` 时不打印描述，而是执行 `brk #0x55xx`（ARM64），只能从 ESR 中的立即数低 8 位判断检查类型。

## 8. slub_debug

### 8.1 报告示例

```
=============================================================================
BUG kmalloc-64 (Tainted: G           O     ): Right Redzone overwritten
-----------------------------------------------------------------------------

0xffff000102a1b940-0xffff000102a1b943 @offset=2368. First byte 0x0 instead of 0xcc
Allocated in foo_alloc_buf+0x2c/0x80 [foo_sensor] age=120 cpu=1 pid=245
 __kmem_cache_alloc_node+0x1a0/0x2d0
 __kmalloc+0x58/0x1a0
 foo_alloc_buf+0x2c/0x80 [foo_sensor]
 ...
Freed in ... age=... cpu=... pid=...
Slab 0xfffffc000408a840 objects=21 used=19 fp=0x... flags=0x...
Object   0xffff000102a1b900: 00 01 02 03 04 05 06 07 08 09 0a 0b 0c 0d 0e 0f  ................
...
Redzone  0xffff000102a1b940: 00 00 00 00 cc cc cc cc                          ........
Padding  0xffff000102a1b9a0: 5a 5a 5a 5a 5a 5a 5a 5a                          ZZZZZZZZ
...
FIX kmalloc-64: Restoring Right Redzone 0xffff000102a1b940-0xffff000102a1b943=0xcc
```

> 不同版本格式略有差异，旧版本在 `Allocated in` 前有 `INFO:` 前缀。

### 8.2 报告类型

| 类型 | 含义 | 分析方向 |
|---|---|---|
| `Left/Right Redzone overwritten` | 对象前/后越界写 | `First byte 0x.. instead of 0xcc` 告诉你写入的值；被越界的对象的所有者（Allocated in）**最可能**是写坏者 |
| `Poison overwritten` | 释放后的对象被写（0x6b 被改） | UAF 写；从 Freed in 找释放者，再找仍持有指针的一方 |
| `Object already free` | double free | 检查错误路径和 remove 路径 |
| `Freepointer corrupt` | 空闲链表指针被覆盖 | UAF 写或越界写 |
| `Padding overwritten` | slab 页尾填充区被写 | 越界写 |

### 8.3 关键注意事项

- **slub_debug 是事后检测**：在分配、释放或手动校验时才发现，报告中的栈**不是写坏的现场**。`Allocated in` 只说明对象属于谁
- 主动触发校验：`echo 1 > /sys/kernel/slab/kmalloc-64/validate`
- 限定范围以降低开销：`slub_debug=FZPU,kmalloc-64`；加 `slab_nomerge` 避免不同 cache 合并导致 cache 名称误导
- 6.6+ 开启 `CONFIG_RANDOM_KMALLOC_CACHES` 时，cache 名称形如 `kmalloc-rnd-05-64`
- 毒化值：`0xcc` 活跃对象 redzone、`0xbb` 已释放对象 redzone、`0x6b` 释放毒化、`0xa5` 毒化结束字节、`0x5a` 填充区
- **SLUB 下，未清零的 kmalloc 对象会保留上次释放时的 0x6b**。因此读到 `0x6b6b6b6b...` 既可能是 UAF，也可能是**使用了未初始化的 kmalloc 内存**。`esr_decode.py` 的地址分类是启发式的，需要结合代码判断
- slub_debug 会改变对象布局和大小，可能让问题消失或换个位置出现

## 9. 其他内存错误报告

### 9.1 Bad page state

```
BUG: Bad page state in process kworker/0:2  pfn:4a3c1
page:fffffc0000d28f00 refcount:-1 mapcount:0 mapping:0000000000000000 index:0x0 pfn:0x4a3c1
flags: 0x0()
page dumped because: nonzero _refcount
```

| `page dumped because` | 含义 | 常见原因 |
|---|---|---|
| `nonzero _refcount`（refcount 为负） | 页被多释放了一次 | `__free_pages` 重复调用；`put_page` 多调了一次；`free_pages` 的 order 与分配时不一致 |
| `nonzero mapcount` | 释放时仍映射在用户空间 | 驱动 mmap 的缓冲区在用户映射还在时被释放 |
| `PAGE_FLAGS_CHECK_AT_FREE flag(s) set` | 释放时页标志异常 | 页仍被锁定或处于其他状态 |
| `Bad page map in process` | 页表项指向异常的页 | 驱动 mmap 实现错误、页表被破坏 |

辅助工具：`page_owner=on`（需 `CONFIG_PAGE_OWNER`）后读 `/sys/kernel/debug/page_owner`；`debug_pagealloc=on`（需 `CONFIG_DEBUG_PAGEALLOC`）让页级 UAF 立即触发缺页异常。

### 9.2 链表损坏（CONFIG_DEBUG_LIST，6.x 为 CONFIG_LIST_HARDENED）

| 日志 | 含义 |
|---|---|
| `list_del corruption, X->next is LIST_POISON1 (dead000000000100)` | **重复 list_del** |
| `list_del corruption, X->prev is LIST_POISON2 (dead000000000122)` | 同上 |
| `list_del corruption. prev->next should be X, but was Y` | 链表被并发修改（缺锁），或节点所在内存被覆盖、已释放 |
| `list_add corruption. next->prev should be prev (X), but was Y` | 同上 |
| `list_add double add: new=X, prev=X, next=Y` | 把已在链表中的节点再次加入 |

修复方向：链表的所有增删和遍历都在同一把锁下；遍历时删除用 `list_for_each_entry_safe`；节点删除后如需再次判断，用 `list_del_init` + `list_empty`。

### 9.3 引用计数

| 日志 | 含义 |
|---|---|
| `refcount_t: underflow; use-after-free.` | put 多于 get，对象可能已被释放 |
| `refcount_t: addition on 0; use-after-free.` | 对已归零（正在或已经释放）的对象 get |
| `refcount_t: saturated; leaking memory.` | get 多于 put（泄漏）或计数被破坏 |

驱动中最常见：`of_node_put`、`put_device`、`kobject_put` 不配对；`for_each_child_of_node` 中途 `break` 却没有 put。

## 10. 驱动典型场景 → 检测器表现

| 场景 | 检测器表现 |
|---|---|
| remove 后 work/定时器/中断仍在运行 | UAF，释放栈在 `devres_release_all` 或 remove 中，访问栈在 work/timer/irq |
| 用户进程持有 fd，设备已解绑 | UAF，访问栈在 fops（read/ioctl/release），释放栈在 remove |
| ioctl 中用户长度未校验 | `slab-out-of-bounds` Write，栈中有 `_copy_from_user` |
| 环形缓冲区索引 off-by-one | `located 0 bytes to the right of` |
| 柔性数组未用 `struct_size()` | `slab-out-of-bounds`，越界量与元素大小相关 |
| 错误路径重复释放 | `double-free`，两次释放栈在同一函数的不同出口 |
| 手动 kfree 了 devm 内存 | `invalid-free` 或 `double-free`（第二次在 devres 释放时） |
| **DMA 设备写越界** | **KASAN/KFENCE 检测不到**；表现为 slub_debug 的 redzone 被覆盖且写入值像数据，或随机崩溃；用 `CONFIG_DMA_API_DEBUG`、IOMMU |
| 栈上缓冲区用于 DMA | DMA-API debug 报 `device driver maps memory from stack`；`VMAP_STACK` 下可能直接出错 |

## 11. 禁止事项

- 不要把 slub_debug 的 `Allocated in` 直接当作写坏内存的代码
- 不要把"开启 KASAN 后不再复现"当成问题已解决
- 不要通过加 NULL 判断或"释放后置 NULL"来掩盖 UAF。必须让异步访问者在释放之前停止
- 不要只修复访问点而忽略释放顺序
