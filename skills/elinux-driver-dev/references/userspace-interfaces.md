# 用户态接口：sysfs、字符设备、ioctl、mmap、debugfs

## 1. 接口选型

| 需求 | 接口 | 说明 |
|---|---|---|
| 接入标准子系统（IIO/hwmon/input/leds…） | **子系统自带的 uapi** | 首选。生命周期、并发、用户态工具链全部由子系统解决，本文其余部分大多不需要 |
| 单个标量配置/状态 | sysfs 属性 | 一个文件一个值 |
| 自定义控制命令、结构化参数 | ioctl（misc 或 cdev） | 控制面 |
| 大块数据高速传输 | mmap（dma-buf 或自有缓冲） | 数据面；配合 ioctl 做控制 |
| 事件通知 | poll/read + 等待队列 | 中断 → 唤醒 |
| 调试观测 | debugfs | 不是 uapi，随时可改 |

自建字符设备是**最后手段**（SKILL.md 原则 1）。控制面 ioctl + 数据面 mmap 的组合见 `dma-and-memory.md`。

## 2. sysfs

| 规则 | 说明 |
|---|---|
| 一个文件一个值 | 多字段结构体用 ioctl，不要塞进一个 sysfs 文件 |
| show 用 `sysfs_emit()`（5.10+） | 保证不越过 PAGE_SIZE；旧版本 `scnprintf(buf, PAGE_SIZE, ...)` |
| store 用 `kstrtoint`/`kstrtobool` 等 | 不用 sscanf；校验取值范围后再写硬件 |
| 权限最小化 | 只读 0444，可写 0644；危险操作不要暴露成 sysfs |
| 创建方式 | `driver.dev_groups` 或子系统 groups（见 `driver-model-and-devm.md` 第 7 节），不要 probe 中散建 |
| 回调中的并发 | show/store 与其他路径并发执行；访问共享数据按"执行上下文与锁"表加锁；访问硬件前确认 runtime PM 引用 |

```c
static ssize_t temp_show(struct device *dev,
			 struct device_attribute *attr, char *buf)
{
	struct foo_priv *priv = dev_get_drvdata(dev);
	int val, ret;

	ret = pm_runtime_resume_and_get(dev);
	if (ret)
		return ret;
	val = foo_read_temp(priv);	/* 内部按需加锁 */
	pm_runtime_mark_last_busy(dev);
	pm_runtime_put_autosuspend(dev);

	return sysfs_emit(buf, "%d\n", val);
}
static DEVICE_ATTR_RO(temp);
```

## 3. 字符设备的生命周期（核心问题）

**fd 的寿命独立于设备**：用户态打开设备后，随时可能发生 unbind/rmmod/父总线拔出。fops 回调访问的对象若用 devm 分配，解绑即释放 → UAF（`driver-model-and-devm.md` 4.5）。

两条铁律：

1. **fops 引用的对象不用 devm**，用内嵌 `struct device` 的引用计数管理，只在 release 回调中、最后一个引用消失时释放
2. **解绑后所有 fops 返回 -ENODEV**，用 `dead` 标志 + 锁保证判断与硬件访问的原子性

注意：`fops.owner = THIS_MODULE` 只阻止 **rmmod**（模块引用计数），**不阻止 sysfs unbind**。unbind 防护必须自己做。

### 3.1 标准模式（内嵌 device + release 释放 + dead 标志）

释放点必须是**内嵌 `struct device` 的 release 回调**，不能是裸 kref：`cdev_del()` 不等待已进入 `chrdev_open()` 的在途 open，inode 也可能缓存着 `i_cdev`。device 的 kobject 引用计数覆盖这些引用（chrdev_open 持有 cdev kobj 的引用，其 parent 就是这个 device），release 在最后一个引用消失时才被调用。

```c
struct foo_dev {
	struct device	dev;		/* 内嵌；release 是唯一释放点 */
	struct cdev	cdev;
	struct mutex	lock;
	bool		dead;
	void __iomem	*base;
};

static void foo_dev_release(struct device *dev)
{
	struct foo_dev *fdev = container_of(dev, struct foo_dev, dev);

	kfree(fdev);		/* 最后一个引用消失：无 fd、无在途 open */
}

static int foo_open(struct inode *inode, struct file *filp)
{
	struct foo_dev *fdev = container_of(inode->i_cdev,
					    struct foo_dev, cdev);

	get_device(&fdev->dev);		/* fd 持有一个引用 */
	filp->private_data = fdev;
	return 0;
}

static int foo_release(struct inode *inode, struct file *filp)
{
	struct foo_dev *fdev = filp->private_data;

	put_device(&fdev->dev);
	return 0;
}

static long foo_ioctl(struct file *filp, unsigned int cmd, unsigned long arg)
{
	struct foo_dev *fdev = filp->private_data;
	int ret = 0;

	mutex_lock(&fdev->lock);
	if (fdev->dead) {
		ret = -ENODEV;
		goto out;
	}
	/* ... 校验参数、访问硬件 ... */
out:
	mutex_unlock(&fdev->lock);
	return ret;
}
```

probe 末尾（所有资源就绪后）：

```c
fdev = kzalloc(sizeof(*fdev), GFP_KERNEL);	/* 不是 devm！ */
device_initialize(&fdev->dev);
fdev->dev.release = foo_dev_release;
fdev->dev.class = foo_class;		/* class_create() 在模块初始化时创建 */
fdev->dev.devt = devt;			/* alloc_chrdev_region + IDA 分配 minor */
dev_set_name(&fdev->dev, "foo%d", id);
mutex_init(&fdev->lock);
cdev_init(&fdev->cdev, &foo_fops);
fdev->cdev.owner = THIS_MODULE;
ret = cdev_device_add(&fdev->cdev, &fdev->dev);	/* 最后一步 */
if (ret) {
	put_device(&fdev->dev);		/* 触发 release，释放 fdev */
	return ret;
}
```

remove（或 devm action）最前：

```c
mutex_lock(&fdev->lock);
fdev->dead = true;		/* 正在执行的 ioctl 会在锁内看到 */
mutex_unlock(&fdev->lock);

/* 停止中断、DMA、work（它们不经过 fops，必须单独停） */

cdev_device_del(&fdev->cdev, &fdev->dev);	/* 新的 open 再也找不到 */
put_device(&fdev->dev);				/* 放下 probe 持有的引用 */
```

要点：

- `dead` 判断与硬件访问在**同一把锁**内，否则判断后、访问前设备被解绑仍会 UAF
- 阻塞中的 read/poll 要在置 dead 后**唤醒等待队列**，让它们返回 -ENODEV，否则解绑流程或用户态进程卡死
- mmap 已建立的映射不经过 fops，需要 vm_ops 的 open/close 另计引用（第 5 节）
- misc 设备更简单（`misc_register`/`misc_deregister`），但生命周期问题完全相同：`misc_deregister` 不等待已打开的 fd，同样需要 dead 标志与延迟释放

### 3.2 多实例

每个实例一个 `foo_dev`，minor 用 IDA 分配（`ida_alloc`/`ida_free`）或 `alloc_chrdev_region` 动态申请。**禁止全局单例状态**。设备节点由 udev/mdev 根据 class 创建，或交付说明中给出 `mknod` 命令。

## 4. ioctl

| 规则 | 说明 |
|---|---|
| 命令号用 `_IO/_IOR/_IOW/_IOWR` 宏 | 含方向、大小、幻数；幻数查 `Documentation/userspace-api/ioctl/ioctl-number.rst` 避免冲突 |
| 参数结构用定宽类型 | `__u32`/`__u64`，不用 long/指针/枚举；显式补齐 padding， reserved 字段要求传 0 |
| 32 位用户态 + 64 位内核 | 结构布局不一致时实现 `compat_ioctl`；布局设计成天然一致（定宽+显式 padding）可直接复用 `unlocked_ioctl` |
| 拷贝用 `copy_from_user`/`copy_to_user` | 检查返回值（未拷贝字节数），不直接解引用 `__user` 指针 |
| 校验一切来自用户态的值 | 长度、索引、偏移、枚举值；先校验后使用，防止整数溢出（`check_add_overflow` 等） |
| 特权操作 | `capable(CAP_SYS_ADMIN)` 等按最小权限选择；不要默认人人可写寄存器 |
| 锁 | `unlocked_ioctl` 不持任何内核锁，并发由驱动自己保证（第 3 节的 lock + dead） |

```c
#define FOO_IOC_MAGIC	'F'
struct foo_xfer {
	__u32 len;
	__u32 flags;
	__u64 buf;		/* 用户态指针用 __u64 承载，compat 天然一致 */
};
#define FOO_IOC_XFER	_IOWR(FOO_IOC_MAGIC, 1, struct foo_xfer)
```

uapi 头文件随驱动交付（`include/uapi/` 或模块附带），用户态与内核共用同一份定义。

## 5. mmap

缓冲区的 DMA 属性、cache 一致性、分配方式见 `dma-and-memory.md`。本节只讲生命周期与映射安全：

| 规则 | 说明 |
|---|---|
| 映射寿命独立于设备和 fd | close(fd) 不解除映射；设备解绑后映射仍可能被访问 |
| 用 `vm_ops->open/close` 计引用 | open 时 `get_device`，close 时 `put_device`；缓冲区在最后一个映射消失前不能释放 |
| 校验 `vm_pgoff` 与长度 | 映射范围不得超出缓冲区；防止用户态映射到任意物理地址 |
| 设置 vm_flags | `vm_flags_set(vma, VM_IO | VM_DONTEXPAND | VM_DONTDUMP)`（6.3+；旧版本直接赋值 `vma->vm_flags`） |
| MMIO 映射 | `remap_pfn_range()` + `pgprot_noncached()`（或设备属性要求的属性）；`__iomem` 不得用 memcpy |
| 内存映射 | 页对齐缓冲用 `vm_insert_page()`/`remap_pfn_range(virt_to_phys(page) >> PAGE_SHIFT)`；kmalloc 缓冲不能按任意字节偏移映射 |
| 解绑时 | 无法强制撤销用户态映射；靠引用计数保证内存不释放，硬件访问路径靠 dead 标志拒绝新请求；已映射的 DMA 缓冲必须先停 DMA 再谈释放 |

## 6. 阻塞 read 与 poll

```c
static __poll_t foo_poll(struct file *filp, poll_table *wait)
{
	struct foo_dev *fdev = filp->private_data;
	__poll_t mask = 0;

	poll_wait(filp, &fdev->wq, wait);
	mutex_lock(&fdev->lock);
	if (fdev->dead)
		mask = EPOLLERR;
	else if (fdev->data_ready)
		mask = EPOLLIN | EPOLLRDNORM;
	mutex_unlock(&fdev->lock);
	return mask;
}
```

- 中断处理函数只置标志 + `wake_up_interruptible()`；数据拷贝在 read 的进程上下文完成
- read 用 `wait_event_interruptible()`，被信号打断返回 `-ERESTARTSYS`；dead 置位后唤醒并返回 `-ENODEV`
- 不要在中断上下文调用 `copy_to_user`（可能缺页睡眠）

## 7. debugfs

| 规则 | 说明 |
|---|---|
| 不是 uapi | 文件名、格式随时可改；产品功能不得依赖 debugfs |
| 不检查返回值 | `debugfs_create_*` 失败只影响调试，驱动必须照常工作；不要因 debugfs 失败而 probe 失败 |
| 删除 | `debugfs_remove_recursive(priv->dbgdir)`；需要随解绑自动清理时用 `devm_add_action_or_reset()` 登记该函数（主线没有 devm_debugfs_* 接口） |
| 内容 | 寄存器 dump、内部状态、统计计数；用 `DEFINE_SHOW_ATTRIBUTE()` 快速建 seq_file |
| 安全 | debugfs 默认仅 root 可访问，但仍不要暴露密钥/隐私数据 |

## 8. 常见错误

| 错误 | 后果 | 正确做法 |
|---|---|---|
| fops 访问 devm 分配的 priv | 持 fd 解绑 → UAF | 第 3 节 device release 模式 |
| cdev 内嵌于结构体，用裸 kref 归零即 kfree | 与在途 open、缓存 inode 的 i_cdev 竞态 → UAF | 内嵌 device，`cdev_device_add`，release 中释放 |
| 只靠 `.owner = THIS_MODULE` 防解绑 | unbind 不受模块引用计数保护 | dead 标志 + 锁 |
| dead 判断在锁外 | 判断与访问之间被解绑 | 同一把锁内 |
| ioctl 直接解引用用户指针 | 任意地址读写漏洞 | copy_*_user + 校验 |
| sysfs 一个文件输出结构体 | 违反 ABI 约定，工具无法解析 | 一文件一值，或改 ioctl |
| mmap 不校验 pgoff/长度 | 用户态映射任意物理内存 | 范围校验 |
| 解绑时不唤醒阻塞的 read/poll | 进程永久卡死 | 置 dead 后 wake_up |
| probe 中途创建用户态接口 | 资源未就绪即被访问 | 永远最后一步（SKILL.md 原则 3） |

## 9. 检查清单

- [ ] 优先使用子系统 uapi；自建接口有选型理由
- [ ] fops 引用的对象非 devm，经内嵌 device 的 release 释放，cdev_device_add/del 配对
- [ ] dead 标志与硬件访问同锁；解绑唤醒所有等待者
- [ ] ioctl 命令号规范、定宽结构、compat 处理、全部用户输入校验
- [ ] mmap 有 vm_ops 引用计数与范围校验
- [ ] sysfs 用 dev_groups + sysfs_emit + kstrto*
- [ ] 测试覆盖：fd 打开时 unbind、rmmod/insmod 循环、32 位用户态（如适用）——见 SKILL.md 第 7 步