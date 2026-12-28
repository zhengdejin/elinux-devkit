# DMA 与内存

## 1. 内存分配选择

| 需求 | 接口 | 物理连续 | 可用于 DMA | 上下文 |
|---|---|---|---|---|
| 小对象（< 页大小） | `kzalloc` / `kmalloc` | 是 | 可以（流式映射），注意对齐，见 4.4 | `GFP_KERNEL` 可睡眠；`GFP_ATOMIC` 原子 |
| 数组 | `kcalloc` / `kmalloc_array` / `devm_kcalloc` | 是 | 同上 | 同上 |
| 大缓冲区，不要求物理连续 | `kvzalloc` / `vzalloc` | 否 | **不能直接用于 DMA** | 可睡眠 |
| 整页 | `alloc_pages` / `__get_free_pages` | 是 | 可以（流式映射） | 同 kmalloc |
| 设备与 CPU 长期共享（描述符环） | `dma_alloc_coherent` / `dmam_alloc_coherent` | 对设备连续 | ✅ | 可睡眠（`GFP_KERNEL`） |
| 大量小的一致性缓冲区 | `dma_pool_create` / `dmam_pool_create` + `dma_pool_zalloc` | 每块连续 | ✅ | `dma_pool_alloc` 可用 `GFP_ATOMIC` |
| 需要 cache 加速的 DMA 缓冲区，自己负责同步 | `dma_alloc_noncoherent` / `dma_alloc_pages`（5.10+） | 对设备连续 | ✅，需手动 sync | 可睡眠 |
| 片上 SRAM | `of_gen_pool_get` / `gen_pool_alloc`（`mmio-sram` 节点） | 是 | 视 SoC | — |
| 固定保留区域 | DT `reserved-memory` + `of_reserved_mem_device_init()` 后 `dma_alloc_coherent`，或 `memremap()` | 是 | ✅ | — |

### 1.1 GFP 标志

| 标志 | 场景 |
|---|---|
| `GFP_KERNEL` | 进程上下文，允许睡眠和回收 |
| `GFP_ATOMIC` | 中断、自旋锁内；可能失败，必须处理 NULL |
| `GFP_NOWAIT` | 不睡眠，也不动用紧急储备 |
| `GFP_NOIO` / `GFP_NOFS` | 块设备 / 文件系统回写路径中（更推荐 `memalloc_noio_save()` 作用域接口） |
| `__GFP_NOWARN` | 允许失败的尝试性分配，有回退路径时使用 |
| `GFP_DMA` / `GFP_DMA32` | 设备寻址范围受限的旧做法；**新代码通过 DMA mask 和 DMA API 解决** |

## 2. DMA 地址与 DMA mask

- 设备看到的地址是 **`dma_addr_t`**，不一定等于物理地址（IOMMU、DT `dma-ranges` 偏移）。**不要用 `virt_to_phys()` 给设备编程**
- 默认 DMA mask 为 32 位。设备能寻址更多时在 probe 中设置：

```c
ret = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(40));	/* TODO: 按设备地址位宽 */
if (ret)
	return dev_err_probe(dev, ret, "no suitable DMA mask\n");
```

- 设备寻址不到的内存，DMA API 会通过 swiotlb 反弹缓冲（bounce buffer）中转：功能正确但更慢；日志 `swiotlb buffer is full` 表示中转区耗尽
- DT 中 `dma-coherent` 表示设备与 CPU cache 硬件一致；ARMv7 和多数 ARMv8 嵌入式 SoC 的外设**不是**一致的
- `dma-ranges` 在父总线节点中描述设备地址与 CPU 物理地址的映射

## 3. 一致性映射（coherent）

```c
priv->ring = dmam_alloc_coherent(dev, size, &priv->ring_dma, GFP_KERNEL);
if (!priv->ring)
	return -ENOMEM;
writel(lower_32_bits(priv->ring_dma), priv->base + RING_BASE_LO);
writel(upper_32_bits(priv->ring_dma), priv->base + RING_BASE_HI);
```

- CPU 与设备随时可见对方的写入，**不需要 sync**，但仍需要**内存屏障**保证顺序（第 6 节）
- 非一致平台上是 uncached 映射：CPU 读写慢，不适合大块数据处理
- **不要在其中放自旋锁或原子变量**（非 cacheable 内存上的独占访问可能产生外部中止，见 elinux-bug-analysis ESR `0x96000035`）
- 不要对它调用 `dma_sync_*`，不要用 `virt_to_page()`；映射到用户态用 `dma_mmap_coherent()`
- 释放：`dma_free_coherent(dev, size, cpu_addr, dma_addr)`，参数必须与分配时完全一致

## 4. 流式映射（streaming）

### 4.1 单缓冲区

```c
dma = dma_map_single(dev, buf, len, DMA_FROM_DEVICE);
if (dma_mapping_error(dev, dma))
	return -ENOMEM;

/* 启动设备传输，等待完成 */

dma_unmap_single(dev, dma, len, DMA_FROM_DEVICE);
/* unmap 之后 CPU 才能读取 buf */
```

- 页：`dma_map_page()`；scatterlist：`dma_map_sgtable()`（5.8+，推荐）/ `dma_map_sg()`
- `dma_map_sg()` 返回映射后的段数（可能少于输入，IOMMU 会合并），硬件编程时使用返回值和 `sg_dma_address()`/`sg_dma_len()`；`dma_unmap_sg()` 使用**原始**段数

### 4.2 方向

| 方向 | 数据流 | 映射/同步时 cache 操作（非一致平台） |
|---|---|---|
| `DMA_TO_DEVICE` | CPU 写 → 设备读 | 交给设备前写回 cache |
| `DMA_FROM_DEVICE` | 设备写 → CPU 读 | 交给设备前失效 cache，交回 CPU 后再失效 |
| `DMA_BIDIRECTIONAL` | 双向 | 两者都做，开销最大 |

方向写错的典型现象：收到的数据是旧数据或部分旧数据。

### 4.3 所有权与 sync

映射后缓冲区归设备所有。缓冲区要**反复使用而不 unmap** 时：

```c
/* 设备写完，CPU 要读 */
dma_sync_single_for_cpu(dev, dma, len, DMA_FROM_DEVICE);
process(buf);
/* 交还设备前 */
dma_sync_single_for_device(dev, dma, len, DMA_FROM_DEVICE);
```

| 规则 | 说明 |
|---|---|
| 归设备所有期间，CPU 不读也不写缓冲区 | 否则 cache 行写回会覆盖设备数据，或读到旧数据 |
| sync 的方向与映射时一致 | — |
| 只 sync 用到的部分时，地址与长度要正确 | `dma_sync_single_range_for_cpu()` |

### 4.4 缓冲区对齐与共享 cache 行

- DMA 缓冲区**不能与其他数据共享 cache 行**：非一致平台上，CPU 写相邻字段会把整行写回，覆盖设备写入的数据
- 结构体内嵌的 DMA 缓冲区要单独对齐：

```c
struct foo_priv {
	struct mutex lock;
	u32 state;
	u8 rx_buf[64] __aligned(ARCH_DMA_MINALIGN);	/* 与前面的字段隔开 */
	/* rx_buf 之后不要紧跟其他会被 CPU 写的字段，或同样加对齐 */
};
```

- `____cacheline_aligned` 是 L1 行大小，可能小于 `ARCH_DMA_MINALIGN`（某些平台为 128）
- 6.5+ arm64 降低了 `ARCH_KMALLOC_MINALIGN`，小的 kmalloc 对象不再保证 DMA 对齐；非一致设备上 DMA API 会自动用 swiotlb 中转（功能正确但慢）。大量小块 DMA 时考虑 `dma_pool` 或按 `ARCH_DMA_MINALIGN` 分配
- I2C/SPI 控制器驱动可能对传入缓冲区做 DMA：**传给 `spi_sync`/`i2c_transfer` 的缓冲区不能在栈上**（I2C 可用 `i2c_get_dma_safe_msg_buf`；regmap 内部会处理）

### 4.5 禁止用于 DMA 的内存

栈上变量、`vmalloc`/`kvmalloc`（可能落在 vmalloc）内存、模块的全局/静态变量（位于 vmalloc 区）、`__iomem`、`const` 数据（只读段）。

## 5. dmaengine 客户端（使用 SoC 的通用 DMA 控制器）

```c
/* probe：DT 中 dmas = <&dmac 5>; dma-names = "rx"; */
priv->rx_chan = dma_request_chan(dev, "rx");
if (IS_ERR(priv->rx_chan))
	return dev_err_probe(dev, PTR_ERR(priv->rx_chan), "no rx dma\n");
ret = devm_add_action_or_reset(dev, foo_release_dma, priv->rx_chan);	/* dma_release_channel */

struct dma_slave_config cfg = {
	.direction = DMA_DEV_TO_MEM,
	.src_addr = priv->phys_base + FOO_RX_FIFO,	/* 外设 FIFO 的物理/总线地址 */
	.src_addr_width = DMA_SLAVE_BUSWIDTH_4_BYTES,
	.src_maxburst = 8,
};
ret = dmaengine_slave_config(priv->rx_chan, &cfg);

/* 发起传输 */
desc = dmaengine_prep_slave_single(priv->rx_chan, dma, len, DMA_DEV_TO_MEM,
				   DMA_PREP_INTERRUPT | DMA_CTRL_ACK);
if (!desc)
	return -EIO;
desc->callback = foo_dma_done;		/* 通常在 tasklet / 软中断上下文：不能睡眠 */
desc->callback_param = priv;
cookie = dmaengine_submit(desc);
if (dma_submit_error(cookie))
	return -EIO;
dma_async_issue_pending(priv->rx_chan);	/* 不调用就不会开始 */
```

| 要点 | 说明 |
|---|---|
| 回调上下文 | 多数 DMA 控制器驱动在 tasklet 中调用，**原子上下文**；回调中只做 `complete()` 或排 work |
| 停止 | `dmaengine_terminate_sync()`（可睡眠，等待回调结束）；原子上下文用 `dmaengine_terminate_async()` 后在可睡眠处 `dmaengine_synchronize()` |
| 超时 | 等待完成必须有超时；超时后先 terminate 再 unmap |
| 外设 FIFO 地址 | 使用 `platform_get_resource()` 得到的物理地址（或 `dma_map_resource()`，有 IOMMU 时必需） |
| 循环传输（音频、ADC 连续采样） | `dmaengine_prep_dma_cyclic()` |
| 释放顺序 | terminate → unmap / free 缓冲区 → release channel |

## 6. 描述符与内存屏障

| 场景 | 屏障 |
|---|---|
| 写 coherent 内存中的描述符各字段，再置 OWN 位交给设备 | 字段写完后 `dma_wmb()`，再写 OWN 位 |
| 读设备写回的状态位，再读数据字段 | 读状态后 `dma_rmb()`，再读数据 |
| 内存写入完成后敲门铃寄存器 | `writel()`（自带写屏障）；**`writel_relaxed()` 不保证之前的内存写对设备可见** |
| 读设备寄存器得知完成，再读 DMA 内存 | `readl()`（自带读屏障）；`readl_relaxed()` 不保证 |
| 关键寄存器写入需要确认到达设备（关时钟、断电前） | 回读同一设备的寄存器 |

`_relaxed` 访问器只在确定**不涉及 DMA 内存顺序**的寄存器访问中使用（例如热路径的普通配置寄存器）。

## 7. 映射到用户态

| 内存 | 接口 |
|---|---|
| `dma_alloc_coherent` 分配的缓冲区 | `dma_mmap_coherent(dev, vma, cpu_addr, dma_addr, size)` |
| `dma_alloc_pages`/`dma_alloc_noncoherent` | `dma_mmap_pages()` / `dma_mmap_noncontiguous()`；用户态访问前后需要同步协议 |
| 寄存器区（仅限确实需要用户态直接访问的场景） | `vm_iomap_memory()`，或 `remap_pfn_range()` + `pgprot_noncached(vma->vm_page_prot)` |
| 内核页 | `vm_insert_pages()`；或 `vmf_insert_page()` 在 fault 中按需插入 |

规则：

- **校验 `vma->vm_pgoff` 与长度**，不能映射超出缓冲区的部分（安全问题）
- 设置 `vm_flags_set(vma, VM_IO | VM_DONTEXPAND | VM_DONTDUMP)`（6.3+；旧版本直接修改 `vma->vm_flags`）
- 用户态映射存在期间缓冲区不能释放：映射的生命周期独立于设备，见 `userspace-interfaces.md` 的引用计数
- 不要把 `kmalloc` 缓冲区按字节偏移直接映射（未按页对齐）

## 8. dma-buf（跨设备、跨进程共享缓冲区）

| 角色 | 典型驱动 | 关键接口 |
|---|---|---|
| 导出者 | GPU、摄像头、自定义采集设备 | `dma_buf_export()` + `struct dma_buf_ops`（`map_dma_buf`、`unmap_dma_buf`、`release`、`mmap`、`begin/end_cpu_access`） |
| 导入者 | 显示、编码器、NPU | `dma_buf_get(fd)` → `dma_buf_attach()` → `dma_buf_map_attachment_unlocked()`（6.2+；旧版本为 `dma_buf_map_attachment`）→ 使用 sg_table → 逆序释放 → `dma_buf_put()` |
| 用户态 | — | `DMA_BUF_IOCTL_SYNC`（`DMA_BUF_SYNC_START/END`）包裹 CPU 访问 |

- 不需要自己实现导出者时，优先使用 **DMA-BUF heaps**（`/dev/dma_heap/system`、`/dev/dma_heap/linux,cma`）分配缓冲区，驱动只做导入者
- 引用计数必须配对；每个 `dma_buf_get` 对应一个 `dma_buf_put`，泄漏表现为 CMA 持续减少（见 elinux-bug-analysis 的 oom.md）

## 9. ioremap 与 memremap

| 接口 | 用途 |
|---|---|
| `devm_platform_ioremap_resource()` | 外设寄存器（Device 内存属性），同时 request 资源区域防止冲突 |
| `devm_ioremap()` | 不 request 资源（多个驱动共享寄存器区时；更好的做法是 syscon/regmap） |
| `ioremap_wc()` | 写合并（帧缓冲等） |
| `memremap(phys, size, MEMREMAP_WB)` / `devm_memremap()` | 映射**普通 RAM**（例如 reserved-memory 中给协处理器的共享区），返回普通指针，**不要**对 RAM 使用 `ioremap` |
| `syscon_regmap_lookup_by_phandle()` | 多个驱动共享的系统控制寄存器（GRF、IOMUXC 等） |

`devm_platform_ioremap_resource` 返回 `-EBUSY`（`can't request region`）说明另一个驱动已占用该区域：检查 DT 中是否有重叠的 `reg`，或是否应改用 syscon。

## 10. 调试

| 方法 | 用途 |
|---|---|
| `CONFIG_DMA_API_DEBUG` | 检查未 unmap、方向错误、重复映射、栈内存映射、缺少 `dma_mapping_error` 检查、CPU 在设备所有期间访问 |
| `/sys/kernel/debug/dma-api/`（`error_count`、`dump`、`driver_filter`） | 限定只检查自己的驱动 |
| 启动参数 `swiotlb=force` | 强制走反弹缓冲：能暴露"sync 缺失"类问题（数据会明显出错） |
| IOMMU（若 SoC 有） | 设备越界访问直接报 IOMMU fault，并给出地址 |
| `/sys/kernel/debug/cma/`、`/proc/meminfo` 的 CmaFree | CMA 使用与泄漏 |
| `/sys/kernel/debug/dma_buf/bufinfo` | dma-buf 列表与引用 |

## 11. 常见错误速查

| 错误 | 现象 | 修正 |
|---|---|---|
| 用 `virt_to_phys()` 给设备编程 | 有 IOMMU 或 dma-ranges 时地址错误 | DMA API 返回的 `dma_addr_t` |
| 没有检查 `dma_mapping_error()` | DMA-API debug 报告；映射失败时写到错误地址 | 每次检查 |
| 方向错误 | 数据陈旧 | 按数据流向 |
| unmap 前读取接收缓冲区 | 数据陈旧 | 先 unmap 或 sync_for_cpu |
| DMA 缓冲区与其他字段共享 cache 行 | 数据偶尔被覆盖 | 单独分配或按 `ARCH_DMA_MINALIGN` 对齐 |
| 栈 / vmalloc 缓冲区用于 DMA | DMA-API 报告或数据错误 | kmalloc / DMA API 分配 |
| 写描述符后用 `writel_relaxed` 敲门铃 | 偶发处理旧描述符 | `dma_wmb()` + `writel()` |
| 超时后未停止 DMA 就释放缓冲区 | 随机内存踩踏（KASAN 检测不到） | terminate/复位 DMA 后再释放 |
| DMA 回调中睡眠 | sleeping in atomic | 回调只 complete/排 work |
| `dma_free_coherent` 参数与分配不一致 | 警告或内存损坏 | 保存分配时的 size 与地址 |
| 在 coherent 内存中放锁或原子变量 | 外部中止 | 放在普通内存 |
