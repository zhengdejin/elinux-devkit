# 安全检查模式库（审查用）

> 威胁模型：本地用户态进程（含恶意/被攻陷进程）通过 sysfs/ioctl/mmap/read/write 攻击内核；以及硬件/固件返回异常数据。所有来自这两个边界的数据都不可信。

## 1. 用户态拷贝

| 检查项 | 错误形态 | 正确形态 |
|---|---|---|
| 返回值检查 | `copy_from_user(&k, u, sizeof(k));` 直接用 k | `if (copy_from_user(...)) return -EFAULT;` |
| 直接解引用 | `val = *(u32 __user *)arg;` | copy_from_user / get_user |
| 注解消除 | `(void __force *)arg` 强转掉 `__user` | 保留注解，sparse 告警必须修 |
| 拷贝长度来自用户 | `copy_from_user(kbuf, ubuf, user_len)` 且 kbuf 定长 | 先校验 `user_len <= sizeof(kbuf)` |
| 字符串 | `strcpy`/`sprintf` 处理用户字符串 | `strscpy`/`snprintf` + 长度校验 |

**double fetch（TOCTOU）**：同一用户态地址拷贝两次，第一次校验、第二次使用——两次之间用户态可改值。

```c
/* 错误 */
if (get_user(len, &uarg->len) || len > MAX)
	return -EINVAL;
...
copy_from_user(&karg, uarg, sizeof(karg));	/* karg.len 可能已不是校验过的值 */

/* 正确：只拷贝一次，校验内核副本 */
if (copy_from_user(&karg, uarg, sizeof(karg)))
	return -EFAULT;
if (karg.len > MAX)
	return -EINVAL;
```

## 2. 整数溢出与边界

| 检查项 | 怎么查 |
|---|---|
| 长度相加/相乘 | `len + off`、`count * size` 用 `check_add_overflow`/`check_mul_overflow`/`array_size`/`struct_size` |
| 有符号/无符号混算 | `int len` 与 `size_t` 比较：负值变巨大正数；用户传入的长度一律先判 `<= 0`/上界 |
| 索引校验 | 数组下标来自用户/硬件：`if (idx >= ARRAY_SIZE(arr)) return -EINVAL;` 注意 `>=` |
| 截断 | `u64` 用户值赋给 `u32`/`int` 前校验范围 |
| 除法 | 除数来自用户/硬件时判 0 |

```c
/* 错误：count * sizeof 可溢出回绕，kmalloc 小缓冲 + 后续大拷贝 */
buf = kmalloc(count * sizeof(*buf), GFP_KERNEL);

/* 正确 */
buf = kmalloc_array(count, sizeof(*buf), GFP_KERNEL);	/* 内部查溢出 */
```

## 3. ioctl

| 检查项 | 说明 |
|---|---|
| 命令号校验 | `_IOC_TYPE(cmd) != FOO_IOC_MAGIC` → `-ENOTTY`；未知 cmd 返回 `-ENOTTY` 而非 0 |
| 结构定宽 | `__u32`/`__u64`，显式 padding；含指针/long 的结构必须 compat_ioctl |
| reserved 字段 | 校验为 0，否则 `-EINVAL`（为将来扩展留 ABI） |
| 方向一致 | `_IOW` 命令却 copy_to_user（或反之）→ 语义错误 |
| 权限 | 写寄存器/改配置/触发 DMA 的命令按最小权限 `capable()`；只读查询可放开 |
| 并发 | unlocked_ioctl 无内核锁，驱动自己加锁 + dead 检查（userspace-interfaces.md 第 3 节） |

## 4. 信息泄漏

| 泄漏源 | 检查 | 修复 |
|---|---|---|
| 结构体 padding | 拷向用户态的结构体有未初始化 padding | 定义时 `memset(&k, 0, sizeof(k))` 或逐字段赋值后整体清零 |
| 栈缓冲 | 定长栈数组部分填充后整体 copy_to_user | 同上 |
| 内核指针 | `%px` 打印、sysfs 输出地址 | 一律 `%p`（哈希）；确需地址的调试接口放 debugfs（root） |
| 未初始化内存 | kmalloc 后未写满就导出 | kzalloc 或确保写满 |

## 5. mmap

| 检查项 | 说明 |
|---|---|
| 范围校验 | `vm_pgoff`、`vma->vm_end - vm_start` 不得超出缓冲区；防映射任意物理地址 |
| vm_flags | `VM_IO | VM_DONTEXPAND | VM_DONTDUMP`（vm_flags_set，6.3+） |
| 生命周期 | vm_ops open/close 计引用；解绑后内存不释放（userspace-interfaces.md 第 5 节） |
| 属性 | MMIO 用 pgprot_noncached 或设备要求属性；不一致属性映射同一物理页被拒 |
| 可写映射 | 用户可写 DMA 缓冲时，驱动不得信任其中内容（按不可信输入校验） |

## 6. sysfs / debugfs 权限

| 检查项 | 说明 |
|---|---|
| 可写属性 | 0644 意味着任何用户可写？危险配置应 0600/0200 + capable，或只放 debugfs |
| store 解析 | kstrto* 校验范围；写硬件前确认 PM 引用与锁 |
| debugfs | 不是安全边界但默认 root；不暴露密钥、隐私、可被用来攻击硬件的裸寄存器写 |

## 7. 硬件/固件输入

| 检查项 | 说明 |
|---|---|
| 硬件返回的长度/索引 | FIFO 水位、DMA 描述符回写长度同样不可信（恶意/故障设备），校验后再用 |
| firmware 解析 | request_firmware 后的 blob 解析按不可信输入处理（长度字段、偏移） |
| 中断风暴 | 电平中断未清源 → 中断风暴；处理函数识别异常状态并屏蔽（watchdog/bug-pattern-library 有案例） |

## 8. 审查输出要求

- 安全类 Critical 必须给出**攻击路径**：哪个接口、什么输入、到达哪个越界/UAF 点
- 给不出完整路径但校验确实缺失的，定 Major 并写明"未构造完整触发路径"
- 修复建议给出校验代码，不只说"加校验"
- 建议验证手段：syzkaller 思路的边界输入测试、KASAN、sparse（`__user` 注解）、32 位 compat 测试