# Kernel 审查要点
- checkpatch：只报告与本次改动相关的 ERROR / WARNING
- 原子上下文中睡眠：在 spinlock 或中断上下文中使用 GFP_KERNEL、mutex、msleep 等
- 引用计数 get/put 是否配对；错误路径是否按申请的逆序释放（检查 goto 标签顺序）
- `__user` 指针是否只通过 copy_{from,to}_user / get_user / put_user 访问
- 内存屏障、READ_ONCE / WRITE_ONCE、RCU 读写侧是否配对
- EXPORT_SYMBOL 与 EXPORT_SYMBOL_GPL 的选择
- Kconfig 的 depends / select
- DT binding 与驱动的 compatible 是否一致
- 是否有 Signed-off-by
