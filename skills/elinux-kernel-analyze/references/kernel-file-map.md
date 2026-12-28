# 内核文件映射参考（三阶段发现流程用）

> 由 `elinux-kernel-analyze` 的 **Phase 1 DISCOVER**（三阶段回退路径）按需查找：**有 codegraph 索引时不需要读本文件**。
> 用途：关键词 → 候选内核文件路径的启发式映射（目录结构、常见符号所在文件、子系统文件模式）。

## Kernel Knowledge Base

### Top-level Directory Map

| 目录 | 用途 | 关键子目录 |
|------|------|-----------|
| `arch/` | 架构相关代码（x86, arm64, riscv 等） | `arch/x86/`, `arch/arm64/`, `arch/riscv/` |
| `block/` | 块层 I/O 调度 | `block/blk-mq/`, `block/bfq/` |
| `crypto/` | 内核加密 API | `crypto/async_tx/` |
| `Documentation/` | 内核文档 | `Documentation/admin-guide/`, `Documentation/devicetree/` |
| `drivers/` | 设备驱动 | `drivers/gpu/`, `drivers/net/`, `drivers/pci/`, `drivers/usb/` |
| `fs/` | 文件系统 | `fs/ext4/`, `fs/btrfs/`, `fs/xfs/`, `fs/proc/`, `fs/namespace.c` |
| `include/` | 头文件 | `include/linux/`, `include/net/`, `include/uapi/`, `include/asm-generic/` |
| `init/` | 内核初始化 | `init/main.c` |
| `ipc/` | 进程间通信 | `ipc/shm.c`, `ipc/msg.c` |
| `kernel/` | 核心内核 | `kernel/sched/`, `kernel/locking/`, `kernel/rcu/`, `kernel/irq/`, `kernel/time/` |
| `lib/` | 内核库函数 | `lib/zstd/`, `lib/crc32c.c` |
| `mm/` | 内存管理 | `mm/page_alloc.c`, `mm/vmscan.c`, `mm/slub.c`, `mm/huge_memory.c` |
| `net/` | 网络协议栈 | `net/ipv4/`, `net/ipv6/`, `net/core/`, `net/wireless/`, `net/sched/` |
| `samples/` | 示例代码 | `samples/bpf/`, `samples/trace_events/` |
| `scripts/` | 构建和辅助脚本 | `scripts/kconfig/`, `scripts/dtc/` |
| `security/` | 安全模块 | `security/selinux/`, `security/apparmor/`, `security/lsm_audit.c` |
| `sound/` | 音频子系统 | `sound/core/`, `sound/pci/`, `sound/soc/` |
| `tools/` | 用户态工具 | `tools/perf/`, `tools/bpf/`, `tools/testing/selftests/` |
| `usr/` | initramfs 相关 | `usr/gen_init_cpio.c` |
| `virt/` | 虚拟化 | `virt/kvm/` |

### Common Symbol → File Mappings

#### 进程调度 (kernel/sched/)

| 符号 | 文件 | 置信度 |
|------|------|--------|
| `entity_tick` | kernel/sched/fair.c | HIGH |
| `update_curr` | kernel/sched/fair.c | HIGH |
| `enqueue_task_fair` | kernel/sched/fair.c | HIGH |
| `dequeue_task_fair` | kernel/sched/fair.c | HIGH |
| `pick_next_task_fair` | kernel/sched/fair.c | HIGH |
| `task_tick_fair` | kernel/sched/fair.c | HIGH |
| `check_preempt_wakeup` | kernel/sched/fair.c | HIGH |
| `sched_init` | kernel/sched/core.c | HIGH |
| `schedule` | kernel/sched/core.c | HIGH |
| `__schedule` | kernel/sched/core.c | HIGH |
| `try_to_wake_up` | kernel/sched/core.c | HIGH |
| `sched_setaffinity` | kernel/sched/core.c | HIGH |
| `dl_task_timer` | kernel/sched/deadline.c | HIGH |
| `enqueue_task_dl` | kernel/sched/deadline.c | HIGH |
| `enqueue_task_rt` | kernel/sched/rt.c | HIGH |
| `struct sched_entity` | include/linux/sched.h | HIGH |
| `struct task_struct` | include/linux/sched.h | HIGH |
| `struct rq` | kernel/sched/sched.h | HIGH |
| `struct cfs_rq` | kernel/sched/sched.h | HIGH |
| `sched_feat` | kernel/sched/features.h | HIGH |
| `update_load_avg` | kernel/sched/fair.c | HIGH |
| `hrtick_start_fair` | kernel/sched/fair.c | MEDIUM |
| `yield_task_fair` | kernel/sched/fair.c | MEDIUM |

#### 内存管理 (mm/)

| 符号 | 文件 | 置信度 |
|------|------|--------|
| `__alloc_pages_nodemask` | mm/page_alloc.c | HIGH |
| `alloc_pages_current` | mm/mempolicy.c | HIGH |
| `alloc_pages_vma` | mm/mempolicy.c | HIGH |
| `free_pages` | mm/page_alloc.c | HIGH |
| `__free_pages` | mm/page_alloc.c | HIGH |
| `kswapd` | mm/vmscan.c | HIGH |
| `kswapd_run` | mm/vmscan.c | HIGH |
| `shrink_node` | mm/vmscan.c | HIGH |
| `shrink_lruvec` | mm/vmscan.c | HIGH |
| `try_to_free_pages` | mm/vmscan.c | HIGH |
| `wakeup_kswapd` | mm/vmscan.c | HIGH |
| `do_try_to_free_pages` | mm/vmscan.c | HIGH |
| `oom_kill_process` | mm/oom_kill.c | HIGH |
| `out_of_memory` | mm/oom_kill.c | HIGH |
| `__alloc_pages_slowpath` | mm/page_alloc.c | HIGH |
| `__alloc_pages_direct_compact` | mm/page_alloc.c | MEDIUM |
| `__alloc_pages_direct_reclaim` | mm/page_alloc.c | MEDIUM |
| `kmem_cache_alloc` | mm/slub.c | HIGH |
| `kmem_cache_free` | mm/slub.c | HIGH |
| `kfree` | mm/slub.c | HIGH |
| `kmalloc` | include/linux/slab.h | HIGH |
| `do_anonymous_page` | mm/memory.c | HIGH |
| `do_fault` | mm/memory.c | HIGH |
| `handle_mm_fault` | mm/memory.c | HIGH |
| `alloc_pages_slowpath` | mm/page_alloc.c | MEDIUM |
| `page_frag_new_trunc` | mm/page_alloc.c | LOW |
| `zap_page_range` | mm/memory.c | MEDIUM |
| `struct page` | include/linux/mm_types.h | HIGH |
| `struct zone` | include/linux/mmzone.h | HIGH |
| `struct zonelist` | include/linux/mmzone.h | HIGH |
| `struct lruvec` | include/linux/mmzone.h | HIGH |
| `thp_vma_allowable_order` | mm/huge_memory.c | MEDIUM |
| `split_huge_page_to_list` | mm/huge_memory.c | MEDIUM |

#### 网络栈 (net/)

| 符号 | 文件 | 置信度 |
|------|------|--------|
| `tcp_v4_connect` | net/ipv4/tcp_ipv4.c | HIGH |
| `tcp_v4_do_rcv` | net/ipv4/tcp_ipv4.c | HIGH |
| `tcp_connect` | net/ipv4/tcp_output.c | HIGH |
| `tcp_sendmsg` | net/ipv4/tcp.c | HIGH |
| `tcp_recvmsg` | net/ipv4/tcp.c | HIGH |
| `tcp_rcv_established` | net/ipv4/tcp_input.c | HIGH |
| `tcp_rcv_state_process` | net/ipv4/tcp_input.c | HIGH |
| `tcp_v4_rcv` | net/ipv4/tcp_ipv4.c | HIGH |
| `tcp_schedule_loss_probe` | net/ipv4/tcp_timer.c | HIGH |
| `tcp_retransmit_timer` | net/ipv4/tcp_timer.c | HIGH |
| `tcp_slow_start` | net/ipv4/tcp_cong.c | HIGH |
| `tcp_reno_cong_avoid` | net/ipv4/tcp_cong.c | HIGH |
| `tcp_cubic_cong_avoid` | net/ipv4/tcp_cubic.c | HIGH |
| `tcp_cong_control` | net/ipv4/tcp_input.c | MEDIUM |
| `tcp_write_xmit` | net/ipv4/tcp_output.c | HIGH |
| `__tcp_transmit_skb` | net/ipv4/tcp_output.c | HIGH |
| `tcp_ack` | net/ipv4/tcp_input.c | HIGH |
| `tcp_clean_rtx_queue` | net/ipv4/tcp_input.c | MEDIUM |
| `inet_create` | net/ipv4/af_inet.c | HIGH |
| `inet_bind` | net/ipv4/af_inet.c | HIGH |
| `ip_route_connect` | net/ipv4/route.c | MEDIUM |
| `ip_local_deliver_finish` | net/ipv4/ip_input.c | HIGH |
| `ip_rcv` | net/ipv4/ip_input.c | HIGH |
| `ip_output` | net/ipv4/ip_output.c | HIGH |
| `ip_queue_xmit` | net/ipv4/ip_output.c | HIGH |
| `sock_alloc` | net/core/sock.c | HIGH |
| `__sock_create` | net/core/sock.c | HIGH |
| `sock_init_data` | net/core/sock.c | HIGH |
| `sk_alloc` | net/core/sock.c | HIGH |
| `sk_free` | net/core/sock.c | HIGH |
| `struct sock` | include/net/sock.h | HIGH |
| `struct sk_buff` | include/linux/skbuff.h | HIGH |
| `struct tcphdr` | include/uapi/linux/tcp.h | HIGH |
| `struct net` | include/net/net_namespace.h | HIGH |
| `nf_hook_slow` | net/netfilter/core.c | MEDIUM |
| `nf_register_net_hook` | net/netfilter/core.c | MEDIUM |
| `dev_queue_xmit` | net/core/dev.c | HIGH |
| `netif_rx` | net/core/dev.c | HIGH |
| `__netif_receive_skb_core` | net/core/dev.c | HIGH |
| `neigh_resolve_output` | net/core/neighbour.c | MEDIUM |

#### 文件系统 / VFS (fs/)

| 符号 | 文件 | 置信度 |
|------|------|--------|
| `do_mount` | fs/namespace.c | HIGH |
| `path_mount` | fs/namespace.c | HIGH |
| `do_sys_open` | fs/open.c | HIGH |
| `do_filp_open` | fs/namei.c | HIGH |
| `path_openat` | fs/namei.c | HIGH |
| `vfs_read` | fs/read_write.c | HIGH |
| `vfs_write` | fs/read_write.c | HIGH |
| `vfs_open` | fs/open.c | HIGH |
| `vfs_iter_read` | fs/read_write.c | MEDIUM |
| `ext4_readdir` | fs/ext4/dir.c | HIGH |
| `ext4_file_read_iter` | fs/ext4/file.c | HIGH |
| `ext4_write_begin` | fs/ext4/inode.c | HIGH |
| `ext4_write_end` | fs/ext4/inode.c | HIGH |
| `ext4_writepages` | fs/ext4/inode.c | MEDIUM |
| `ext4_evict_inode` | fs/ext4/inode.c | MEDIUM |
| `ext4_fill_super` | fs/ext4/super.c | HIGH |
| `ext4_mount` | fs/ext4/super.c | HIGH |
| `ext4_init_journal_params` | fs/ext4/super.c | MEDIUM |
| `ext4_journal_start_sb` | fs/ext4/ext4_jbd2.c | HIGH |
| `ext4_journal_stop` | fs/ext4/ext4_jbd2.c | HIGH |
| `jbd2_journal_start` | fs/jbd2/transaction.c | HIGH |
| `jbd2_journal_stop` | fs/jbd2/transaction.c | HIGH |
| `jbd2_journal_commit_transaction` | fs/jbd2/commit.c | HIGH |
| `jbd2_journal_checkpoint` | fs/jbd2/checkpoint.c | HIGH |
| `btrfs_read_fs_root` | fs/btrfs/disk-io.c | MEDIUM |
| `btrfs_open_devices` | fs/btrfs/volumes.c | MEDIUM |
| `proc_create` | fs/proc/generic.c | HIGH |
| `proc_create_single` | fs/proc/generic.c | HIGH |
| `proc_create_data` | fs/proc/generic.c | MEDIUM |
| `d_alloc` | fs/dcache.c | HIGH |
| `d_lookup` | fs/dcache.c | HIGH |
| `d_add` | fs/dcache.c | HIGH |
| `inode_init_always` | fs/inode.c | HIGH |
| `__dentry` | include/linux/dcache.h | HIGH |
| `struct inode` | include/linux/fs.h | HIGH |
| `struct file` | include/linux/fs.h | HIGH |
| `struct super_block` | include/linux/fs.h | HIGH |
| `struct dentry` | include/linux/dcache.h | HIGH |
| `struct address_space` | include/linux/fs.h | HIGH |

#### RCU / 同步原语

| 符号 | 文件 | 置信度 |
|------|------|--------|
| `rcu_read_lock` | include/linux/rcupdate.h | HIGH |
| `rcu_read_unlock` | include/linux/rcupdate.h | HIGH |
| `synchronize_rcu` | kernel/rcu/tree.c | HIGH |
| `call_rcu` | kernel/rcu/tree.c | HIGH |
| `rcu_barrier` | kernel/rcu/tree.c | HIGH |
| `rcu_sched_clock_irq` | kernel/rcu/tree.c | MEDIUM |
| `spin_lock` | include/linux/spinlock.h | HIGH |
| `spin_unlock` | include/linux/spinlock.h | HIGH |
| `mutex_lock` | kernel/locking/mutex.c | HIGH |
| `mutex_unlock` | kernel/locking/mutex.c | HIGH |
| `mutex_lock_interruptible` | kernel/locking/mutex.c | HIGH |
| `raw_spin_lock_irqsave` | include/linux/spinlock.h | HIGH |
| `_raw_spin_lock` | kernel/locking/spinlock.c | MEDIUM |
| `down_read` | kernel/locking/rwsem.c | HIGH |
| `down_write` | kernel/locking/rwsem.c | HIGH |
| `up_read` | kernel/locking/rwsem.c | HIGH |
| `up_write` | kernel/locking/rwsem.c | HIGH |

#### 中断和时间子系统

| 符号 | 文件 | 置信度 |
|------|------|--------|
| `request_irq` | include/linux/interrupt.h | HIGH |
| `request_threaded_irq` | kernel/irq/manage.c | HIGH |
| `free_irq` | kernel/irq/manage.c | HIGH |
| `irqreturn` | include/linux/irqreturn.h | HIGH |
| `handle_irq` | kernel/irq/irqdesc.c | MEDIUM |
| `__do_softirq` | kernel/softirq.c | HIGH |
| `raise_softirq` | kernel/softirq.c | HIGH |
| `tasklet_hi_action` | kernel/softirq.c | MEDIUM |
| `hrtimer_start` | kernel/time/hrtimer.c | HIGH |
| `hrtimer_cancel` | kernel/time/hrtimer.c | HIGH |
| `hrtimer_init` | kernel/time/hrtimer.c | HIGH |
| `__hrtimer_run_queues` | kernel/time/hrtimer.c | MEDIUM |
| `timer_setup` | include/linux/timer.h | HIGH |
| `mod_timer` | kernel/time/timer.c | HIGH |
| `del_timer_sync` | kernel/time/timer.c | HIGH |
| `tick_nohz_idle_enter` | kernel/time/tick-sched.c | MEDIUM |
| `tick_nohz_idle_exit` | kernel/time/tick-sched.c | MEDIUM |
| `clockevents_program_event` | kernel/time/clockevents.c | MEDIUM |
| `timekeeping_get_ns` | kernel/time/timekeeping.c | MEDIUM |

#### 驱动框架

| 符号 | 文件 | 置信度 |
|------|------|--------|
| `pci_register_driver` | drivers/pci/pci-driver.c | HIGH |
| `pci_unregister_driver` | drivers/pci/pci-driver.c | HIGH |
| `pci_enable_device` | drivers/pci/pci.c | HIGH |
| `pci_request_regions` | drivers/pci/pci.c | HIGH |
| `pci_iomap` | drivers/pci/pci.c | HIGH |
| `platform_driver_register` | drivers/base/platform.c | HIGH |
| `platform_driver_unregister` | drivers/base/platform.c | HIGH |
| `platform_get_resource` | drivers/base/platform.c | HIGH |
| `devm_kzalloc` | drivers/base/devres.c | HIGH |
| `devm_request_irq` | drivers/base/devres.c | MEDIUM |
| `dma_alloc_coherent` | kernel/dma/mapping.c | HIGH |
| `dma_free_coherent` | kernel/dma/mapping.c | HIGH |
| `of_match_node` | drivers/of/base.c | MEDIUM |
| `of_property_read_string` | drivers/of/property.c | MEDIUM |
| `module_init` | include/linux/module.h | HIGH |
| `module_exit` | include/linux/module.h | HIGH |
| `__this_module` | include/linux/export.h | MEDIUM |

#### 追踪 / BPF

| 符号 | 文件 | 置信度 |
|------|------|--------|
| `tracepoint_probe_register` | kernel/tracepoint.c | HIGH |
| `__tracepoint_##name` | include/linux/tracepoint.h | HIGH |
| `DECLARE_EVENT_CLASS` | include/trace/events/ | HIGH |
| `bpf_prog_load` | kernel/bpf/syscall.c | MEDIUM |
| `bpf_prog_create` | kernel/bpf/core.c | MEDIUM |
| `bpf_prog_select_runtime` | kernel/bpf/core.c | MEDIUM |
| `perf_event_open` | kernel/events/core.c | MEDIUM |

### Subsystem File Patterns

| 子系统 | 目录模式 | 关键文件 |
|--------|----------|---------|
| TCP/IPv4 | `net/ipv4/` | `tcp_input.c`, `tcp_output.c`, `tcp_ipv4.c`, `tcp.c`, `tcp_timer.c`, `tcp_cong.c`, `af_inet.c`, `ip_input.c`, `ip_output.c`, `route.c` |
| TCP/IPv6 | `net/ipv6/` | `tcp_ipv6.c`, `ipv6_input.c`, `af_inet6.c`, `route6.c` |
| 网络核心 | `net/core/` | `sock.c`, `dev.c`, `neighbour.c`, `net_namespace.c`, `skbuff.c`, `rtnetlink.c` |
| Netfilter | `net/netfilter/` | `core.c`, `nf_log.c`, `xtables.c`, `nf_tables_api.c` |
| CFS 调度 | `kernel/sched/` | `fair.c`, `core.c`, `sched.h`, `features.h` |
| Deadline 调度 | `kernel/sched/` | `deadline.c`, `core.c` (dl 部分) |
| RT 调度 | `kernel/sched/` | `rt.c` |
| 页分配器 | `mm/` | `page_alloc.c`, `mempolicy.c`, `slub.c`, `memory.c` |
| 页回收 | `mm/` | `vmscan.c`, `oom_kill.c`, `swap.c`, `page_io.c` |
| 透明大页 | `mm/` | `huge_memory.c`, `khugepaged.c` |
| ext4 | `fs/ext4/` | `super.c`, `inode.c`, `file.c`, `dir.c`, `ext4_jbd2.c`, `balloc.c`, `ialloc.c` |
| jbd2 | `fs/jbd2/` | `transaction.c`, `commit.c`, `checkpoint.c`, `journal.c`, `recovery.c` |
| VFS 核心 | `fs/` | `namespace.c`, `open.c`, `namei.c`, `read_write.c`, `dcache.c`, `inode.c`, `super.c`, `fs_struct.c` |
| procfs | `fs/proc/` | `generic.c`, `proc_net.c`, `task_mmu.c`, `base.c` |
| RCU | `kernel/rcu/` | `tree.c`, `tree_plugin.h`, `srcutree.c`, `rcu.h` |
| 锁 | `kernel/locking/` | `mutex.c`, `rwsem.c`, `spinlock.c`, `lockdep.c` |
| 高精度定时器 | `kernel/time/` | `hrtimer.c`, `timer.c`, `tick-sched.c`, `timekeeping.c`, `clockevents.c` |
| 软中断/tasklet | `kernel/` | `softirq.c` |
| IRQ | `kernel/irq/` | `manage.c`, `irqdesc.c`, `chip.c`, `proc.c` |
| PCI 驱动 | `drivers/pci/` | `pci.c`, `pci-driver.c`, `probe.c`, `quirks.c` |
| Platform 驱动 | `drivers/base/` | `platform.c`, `devres.c`, `dd.c`, `power/` |
| DMA 映射 | `kernel/dma/` | `mapping.c`, `direct.c`, `swiotlb.c` |
| Device Tree | `drivers/of/` | `base.c`, `property.c`, `address.c`, `fdt.c` |
| BPF | `kernel/bpf/` | `syscall.c`, `core.c`, `verifier.c`, `helpers.c` |
| Tracepoints | `kernel/` | `tracepoint.c` |
| Perf | `kernel/events/` | `core.c` |
