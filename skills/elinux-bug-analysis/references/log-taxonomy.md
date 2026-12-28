# 内核日志分类与阅读方法

## 1. 日志来源与获取

| 来源 | 获取方式 | 特点与注意事项 |
|---|---|---|
| 串口控制台 | 串口工具记录（如 `picocom -b 1500000 /dev/ttyUSB0 --logfile x.log`） | **最可靠**，panic 后的输出也能完整保留；建议始终开启记录 |
| dmesg | `dmesg -T`、`journalctl -k -b -1`（上一次启动） | 系统还活着时可用；ring buffer 有大小限制，可加 `log_buf_len=4M` |
| pstore / ramoops | `mount -t pstore pstore /sys/fs/pstore`，读取 `dmesg-ramoops-*`、`console-ramoops-*` | 重启后仍保留上次的日志；需要 DTS 预留内存，且内存在复位时不能断电 |
| Android last_kmsg | `/sys/fs/pstore/console-ramoops-0` 或旧版的 `/proc/last_kmsg` | 同上 |
| kdump / vmcore | 配置 `crashkernel=`，panic 后用 crash 工具分析 | 信息最全（可查看任意变量），配置成本较高 |
| netconsole | `netconsole=@/eth0,6666@192.168.1.10/` | 没有串口时的替代方案；网卡驱动本身出问题时不可用 |

**获取完整日志的建议：**
- 调高日志级别：启动参数加 `loglevel=8` 或 `ignore_loglevel`，运行时执行 `dmesg -n 8`
- 日志出现 `printk: N messages suppressed` 时，说明有日志被丢弃，必要时关闭限速：`sysctl kernel.printk_ratelimit=0`
- 串口波特率高、日志量大时，panic 前的日志可能来不及输出，可以同时配置 pstore

## 2. 人工提取清单

没有脚本可用时，按以下顺序提取（与 `parse_kernel_log.py` 的输出等价）：

1. **首个异常行**：从日志开头向下找第一个匹配第 3 节特征的行，记录行号和时间戳
2. **异常类型**：按第 3 节对照
3. **出错位置**：`pc :`（ARM64）/ `PC is at`（ARM32）/ `RIP:`（x86）
4. **调用者**：`lr :`（ARM64）/ `LR is at`（ARM32）
5. **故障地址**：`at virtual address XXXX`、KASAN 的 `at addr XXXX`
6. **ARM64 ESR**：`ESR = 0x...` 或 `Internal error: Oops: XXXXXXXX`
7. **CPU / PID / Comm / Tainted / 内核版本**：`CPU: 2 PID: 345 Comm: xxx Tainted: G O 6.1.75 #1`
8. **调用栈**：`Call trace:` 后的所有帧，注意 `<IRQ>` 标记和 `?` 前缀
9. **中断状态**：ARM64 `pstate` 中 `daif` 的大小写；ARM32 `Flags:` 行的 `IRQs on/off`
10. **模块列表**：`Modules linked in:`，带 `(O)` 的是外部模块

## 3. 异常特征分类表

| 日志特征 | 类型 | 含义 | 参考文档 |
|---|---|---|---|
| `Unable to handle kernel NULL pointer dereference` | Oops | 访问了 0 附近的地址 | oops-anatomy-* |
| `Unable to handle kernel paging request` | Oops | 访问了没有映射的内核地址 | oops-anatomy-* |
| `Unable to handle kernel write to read-only memory` | Oops | 写只读内存 | oops-anatomy-arm64 |
| `Unable to handle kernel execute from non-executable memory` | Oops | 执行了不可执行的内存 | oops-anatomy-arm64 |
| `Unhandled fault: imprecise external abort` | Oops（ARM32） | 异步外部中止，PC 不精确 | oops-anatomy-arm32 |
| `SError Interrupt on CPU` | Oops（ARM64） | 异步系统错误 | oops-anatomy-arm64 |
| `kernel BUG at file:line` | BUG() | 代码中的断言失败 | 直接看对应源码行 |
| `Internal error: Oops - undefined instruction` | Oops | 执行了未定义指令 | oops-anatomy-* |
| `WARNING: CPU: x PID: y at file:line` | WARN | 代码中的警告条件成立，系统继续运行 | bug-pattern-library |
| `BUG: KASAN: slab-use-after-free / slab-out-of-bounds / ...` | 内存错误 | KASAN 检测到 | kasan-kfence |
| `BUG: KFENCE: ...` | 内存错误 | KFENCE 采样检测到 | kasan-kfence |
| `UBSAN: array-index-out-of-bounds / shift-out-of-bounds` | 未定义行为 | UBSAN 检测到 | kasan-kfence |
| `BUG: Bad page state` / `BUG: Bad page map` | 内存错误 | 页结构状态异常，常见于 double free 或页引用计数错误 | kasan-kfence |
| `list_add corruption` / `list_del corruption` | 内存错误 | 链表被破坏（CONFIG_DEBUG_LIST） | kasan-kfence |
| `refcount_t: underflow; use-after-free` | 内存错误 | 引用计数下溢 | kasan-kfence |
| `WARNING: possible circular locking dependency detected` | 锁 | 潜在 ABBA 死锁 | lockdep |
| `WARNING: possible recursive locking detected` | 锁 | 同一个锁重复获取 | lockdep |
| `WARNING: inconsistent lock state` | 锁 | 同一个锁在中断和非中断上下文中使用方式不一致 | lockdep |
| `BUG: sleeping function called from invalid context` | 原子上下文 | 在原子上下文中调用了可能睡眠的函数 | lockdep |
| `BUG: scheduling while atomic` | 原子上下文 | 在原子上下文中实际发生了调度 | lockdep |
| `BUG: spinlock lockup suspected` | 锁 | 自旋锁长时间无法获取 | lockdep / watchdog |
| `INFO: task xxx:pid blocked for more than N seconds` | 挂起 | 任务处于 D 状态超时 | hung-task |
| `BUG: workqueue lockup` | 挂起 | workqueue 长时间没有进展 | hung-task |
| `rcu: INFO: rcu_sched detected stalls on CPUs/tasks` | RCU | RCU 宽限期无法结束 | rcu-stall |
| `BUG: soft lockup - CPU#n stuck for Ns!` | 锁死 | CPU 长时间不调度 | watchdog |
| `Watchdog detected hard LOCKUP on cpu n` | 锁死 | CPU 长时间不响应中断 | watchdog |
| `xxx invoked oom-killer` / `Out of memory: Killed process` | 内存不足 | OOM | oom |
| `page allocation failure: order:N` | 内存不足 | 分配失败（高阶分配失败可能是碎片化） | oom |
| `VFS: Unable to mount root fs` | 启动 | 根文件系统挂载失败 | boot-failure |
| `Kernel panic - not syncing: No working init found` | 启动 | 找不到 init 程序 | boot-failure |
| `Kernel panic - not syncing: Attempted to kill init!` | 启动/运行 | init 进程退出（可能是用户态崩溃） | boot-failure |
| `Kernel panic - not syncing: ...` | panic | 系统停止，**通常是结果**，原因在它之前 | 往前找首错 |

## 4. 阅读时间线的方法

1. **首错优先**：以时间戳排序后，最早的异常最可能是根因
2. **识别连锁反应**，常见链条：

| 先出现 | 随后出现 | 关系 |
|---|---|---|
| 某个 WARNING | Oops | WARN 揭示的异常状态导致了后续崩溃 |
| lockdep 警告 | hung task | 潜在死锁真的发生了 |
| 驱动超时（`timeout`、`timed out`） | hung task | 等待硬件完成的任务被卡住 |
| soft lockup | RCU stall | 长时间关抢占的 CPU 也阻止了 RCU 宽限期结束 |
| 页分配失败 | OOM，或驱动 probe 失败 | 内存不足 |
| Oops `[#1]` | Oops `[#2]`、`Tainted: D` | 第一次 Oops 留下了损坏的状态 |
| 任意 Oops（在中断中） | `Kernel panic - not syncing: Fatal exception in interrupt` | 中断中 Oops 必然 panic |

3. **关注时间间隔**：两个事件相隔几毫秒，通常有因果关系；相隔数小时，可能只是巧合
4. **关注异常前的普通日志**：驱动 probe、suspend/resume、模块加载、热插拔等事件通常就是触发条件

## 5. 常见"噪声"与需要警惕的信息

| 日志 | 是否需要关注 |
|---|---|
| `loading out-of-tree module taints kernel` | 只是标记污染，本身无害 |
| `module verification failed: signature and/or required key missing` | 未签名模块，本身无害 |
| `random: crng init done` | 无害 |
| `printk: N messages suppressed` | **需要关注**：说明有日志丢失，分析结论可能缺少证据 |
| `deferred probe pending` | **需要关注**：某些设备的依赖一直没有就绪，可能导致功能缺失 |
| `Unknown symbol xxx (err -2)` | **需要关注**：模块与内核版本或配置不匹配 |
| `clk: Not disabling unused clocks` | 一般无害（`clk_ignore_unused` 调试参数的结果） |
| `-EPROBE_DEFER` 相关的 probe 重试打印 | 一般无害，最终仍未成功时才需要关注 |

## 6. Tainted 标志

| 标志 | 含义 | 分析意义 |
|---|---|---|
| G / P | G：所有模块均为 GPL；P：加载了专有模块 | P 时分析受限 |
| F | 强制加载模块 | 可能存在版本不匹配 |
| R | 强制卸载模块 | 卸载路径可能留下问题 |
| M | 处理器报告了 Machine Check | 疑似硬件问题 |
| B | 遇到过 bad page | 之前就存在内存损坏 |
| U | 用户空间请求的污染 | — |
| D | **之前已经 Oops 过** | 往前查找更早的异常 |
| A | ACPI 表被覆盖 | — |
| W | **之前出现过 WARNING** | WARN 可能就是首个异常 |
| C | 加载了 staging 驱动 | 驱动质量风险较高 |
| I | 平台固件 bug 的规避措施被启用 | — |
| O | 加载了树外（out-of-tree）模块 | 优先检查这些模块 |
| E | 加载了未签名模块 | — |
| L | 之前发生过 soft lockup | 往前查找 |
| K | 内核已被热补丁修改 | — |
| X | 辅助污染（发行版定义） | — |
| T | 使用结构体随机化编译 | 结构体偏移不能直接用 pahole 默认结果，需要从同一次编译产物中查 |

## 7. printk 日志级别

| 级别 | 宏 | 含义 |
|---|---|---|
| 0 | KERN_EMERG | 系统不可用 |
| 1 | KERN_ALERT | 必须立即处理 |
| 2 | KERN_CRIT | 严重 |
| 3 | KERN_ERR | 错误 |
| 4 | KERN_WARNING | 警告 |
| 5 | KERN_NOTICE | 正常但值得注意 |
| 6 | KERN_INFO | 信息 |
| 7 | KERN_DEBUG | 调试 |

pstore 和部分串口日志中的 `<3>` 这类前缀就是日志级别。