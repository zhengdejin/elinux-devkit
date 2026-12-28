# 嵌入式 Linux 知识域与题目模板

## 域 1 · C 语言与内存

考点：指针与数组、内存布局、`volatile`/`const`/`static`、字节序与对齐、位操作、柔性数组、函数指针、宏陷阱、`restrict`、栈溢出。

题目模板：
- 简历里用了 `struct` 直接映射寄存器，如何保证布局与硬件一致？`__attribute__((packed))` 有什么代价？
- 这段代码在 ARM 上跑正常、在 x86 上崩溃，为什么？（非对齐访问）
- `volatile` 能替代内存屏障吗？为什么不能？
- 嵌入式里为什么慎用 `malloc`？你的项目用了什么替代方案？

## 域 2 · 操作系统原理

考点：进程/线程/协程、上下文切换代价、调度算法（CFS、SCHED_FIFO/RR/DEADLINE）、虚拟内存与 MMU、页表与 TLB、缺页异常、写时复制、用户态/内核态切换、系统调用实现。

题目模板：
- `fork` 之后父子进程的文件描述符、内存、锁分别处于什么状态？
- 优先级反转是什么？你的项目里怎么规避？
- MMU 关闭时（如 uClinux）编程有什么不同？

## 域 3 · 内核机制

考点：内核模块加载、符号导出、内存分配（kmalloc/vmalloc/slab/伙伴系统）、中断（上半部/下半部、softirq/tasklet/workqueue/threaded irq）、内核抢占、时间管理（jiffies/hrtimer）、per-CPU 变量、内存屏障、RCU、内核态调试、Oops/panic 解析、`copy_to_user`。

题目模板：
- `kmalloc(GFP_KERNEL)` 在中断上下文调用会怎样？
- 中断处理为什么要分上下半部？tasklet 和 workqueue 怎么选？
- 一段 Oops 日志给你，如何定位到源码行？（`addr2line` / `objdump` / `decode_stacktrace.sh`）
- 内核栈只有 8K/16K，写驱动时有什么影响？

## 域 4 · 驱动开发

考点：字符设备（cdev、file_operations、ioctl、poll、mmap）、平台驱动与设备树、总线-设备-驱动模型、kobject/sysfs、devres（`devm_*`）、GPIO/pinctrl、时钟与 regulator、DMA 与一致性内存、input/V4L2/ALSA/netdev/MTD/regmap、udev 与设备节点、模块参数。

题目模板：
- 设备树的 `compatible`、`reg`、`interrupts`、`#address-cells` 分别起什么作用？
- `devm_kzalloc` 相比 `kzalloc` 好在哪？什么时候不能用？
- 用户态如何等待驱动的数据？`poll` 在驱动侧怎么实现？
- I2C 驱动里读一个寄存器为什么要两次 transfer？
- `ioremap` 之后能用 `memcpy` 吗？

## 域 5 · 并发与同步

考点：自旋锁 vs 互斥锁、`spin_lock_irqsave` 的使用场景、信号量、完成量、原子操作、seqlock、RCU、内存序、死锁与 lockdep、无锁环形缓冲。

题目模板：
- 中断处理函数和进程上下文共享数据，用什么锁？为什么不能用 mutex？
- 你的环形缓冲区在单生产者单消费者场景下能否去锁？需要什么屏障？
- `spin_lock` 在单核非抢占内核上编译成什么？

## 域 6 · 系统编程与 IPC

考点：文件 IO 与 O_NONBLOCK、select/poll/epoll（LT vs ET）、signal 与 signalfd、pthread（互斥量、条件变量、属性）、共享内存/消息队列/管道/UNIX socket、mmap、socket 编程与 TCP 粘包、守护进程、`/proc` `/sys` 接口。

题目模板：
- epoll ET 模式下你的读循环怎么写才不丢事件？
- 多线程程序里 `fork` 有什么风险？
- 进程间传递大块图像数据，你选哪种 IPC？为什么？

## 域 7 · 调试与性能

考点：gdb/gdbserver、core dump、`printk` 级别与 dmesg、ftrace/trace_event、perf、strace/ltrace、valgrind、kmemleak、静态分析、示波器/逻辑分析仪、内存泄漏与野指针定位、启动时间优化、CPU/内存/IO profiling。

题目模板：
- 现场偶发死机、无 core、无串口输出，你的排查路径？
- CPU 占用 100%，如何 5 分钟内定位到函数级别？
- 用 ftrace 测一次中断响应延迟，具体怎么操作？
- 系统运行 3 天后 OOM，怎么区分是用户态泄漏还是内核泄漏？

## 域 8 · 构建与启动

考点：交叉编译工具链（sysroot、ABI、硬浮点）、Makefile/CMake、Kconfig、Buildroot/Yocto、u-boot（启动流程、环境变量、bootcmd、tftp/nfs 启动）、根文件系统（busybox、init、systemd）、镜像分区与 OTA、动静态链接、strip 与体积优化、ARM 启动全流程（BootROM→SPL→u-boot→kernel→init）。

题目模板：
- 从上电到 shell 提示符，讲清每一级都做了什么、代码在哪。
- Buildroot 里加一个自研程序的完整步骤？
- 库版本不一致导致的 `undefined symbol`，怎么排查？
- 如何把启动时间从 8s 压到 3s？（列举 5 个手段）

## 域 9 · 硬件与总线

考点：GPIO/中断触发方式、UART（波特率、流控、帧格式）、I2C（时序、仲裁、时钟拉伸、地址冲突）、SPI（四种模式、片选、全双工）、CAN、USB（枚举、端点、gadget）、以太网 PHY/MAC/MDIO、DDR 与 Flash（NAND/NOR/eMMC）、电源域与低功耗（suspend/resume、runtime PM）、看门狗、时钟树。

题目模板：
- I2C 总线被从设备拉死（SDA 常低）怎么恢复？
- SPI CPOL/CPHA 配错会出现什么现象？怎么用逻辑分析仪确认？
- 设备进入 suspend 后唤醒失败，从驱动角度怎么查？

## 域 10 · 工程实践

考点：Git 工作流、Code Review、单元测试与硬件在环、日志规范、版本发布、需求拆解、跨团队协作（与硬件/测试/算法）、故障复盘、文档。

题目模板：
- 你们怎么保证驱动改动不引入回归？
- 和硬件工程师就一个信号完整性问题产生分歧，你怎么推进？
- 讲一次你负责的线上故障，从告警到根因到防复发。

---

## 简历稀薄时的通用锚点包

| 岗位画像 | 默认锚点 |
|---|---|
| 校招/无驱动经验 | C 语言 + 数据结构 + Linux 命令 + 系统编程 + 一道简单驱动概念题 |
| 应用层为主 | 系统编程 + IPC + 网络 + 调试 + 交叉编译 |
| 驱动方向 | 设备树 + platform 模型 + 中断 + 同步 + 一个具体总线 |
| BSP/系统方向 | u-boot + 启动流程 + Buildroot/Yocto + 分区 OTA + 功耗 |
