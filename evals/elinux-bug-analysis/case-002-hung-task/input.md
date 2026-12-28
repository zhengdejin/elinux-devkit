系统运行几天后偶发卡顿，日志里有这个，帮我分析方向。内核 5.10，ARM64。

```
[234567.890123] INFO: task sensor_app:1234 blocked for more than 120 seconds.
[234567.890124]       Not tainted 5.10.110 #1
[234567.890125] "echo 0 > /proc/sys/kernel/hung_task_timeout_secs" disables this message.
[234567.890126] sensor_app      D    0  1234    987 0x00000000
[234567.890127] Call trace:
[234567.890128]  __switch_to+0xb0/0x100
[234567.890129]  __schedule+0x2a0/0x680
[234567.890130]  schedule+0x40/0xe0
[234567.890131]  __mutex_lock_slowpath+0x1a0/0x380
[234567.890132]  mutex_lock+0x30/0x50
[234567.890133]  foo_read+0x58/0x120 [foo_driver]
[234567.890134]  vfs_read+0xa0/0x180
```