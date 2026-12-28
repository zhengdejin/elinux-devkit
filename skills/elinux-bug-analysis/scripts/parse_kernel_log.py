#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""
parse_kernel_log.py —— 内核日志结构化解析

用法:
  parse_kernel_log.py LOG [--json] [--all]
  dmesg | parse_kernel_log.py -

功能:
  - 识别异常事件，把同一报告内相邻的同类事件合并为"事故"（incident），按出现顺序排列；
    新的报告头（例如第二条独立的 WARNING）或 `---[ end trace ... ]---` 之后强制拆分
  - 对每个事故提取：PC/LR、故障地址及分类、ESR/FSR、调用栈、执行上下文（启发式）、
    中断屏蔽状态、CPU/PID/Comm、Tainted、内核版本、Code 行等
  - 给出首个异常、提示，以及建议阅读的 references 文档

支持的日志格式: dmesg、dmesg -x、串口日志（带/不带时间戳）、syslog/journal、pstore/ramoops、
               带 [T123]/[C1] caller 信息的 printk。
依赖: 同目录下的 esr_decode.py
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from esr_decode import classify_address, decode_esr  # noqa: E402

# --------------------------------------------------------------------------- 行预处理
SYSLOG_RE = re.compile(r"^.*?\bkernel:\s?")
DMESG_X_RE = re.compile(r"^\s*(kern|user|daemon|syslog)\s*:\s*(emerg|alert|crit|err|warn|notice|info|debug)\s*:\s?")
TS_RE = re.compile(r"^\s*(?:<\d+>)?\s*\[\s*(\d+\.\d+)\]\s?(?:\[\s*[TC]\d+\]\s?)?")
LEVEL_RE = re.compile(r"^\s*<\d+>")


def normalize(line):
    line = line.rstrip("\r\n")
    if " kernel:" in line:
        line = SYSLOG_RE.sub("", line, count=1)
    line = DMESG_X_RE.sub("", line, count=1)
    ts = None
    m = TS_RE.match(line)
    if m:
        ts = float(m.group(1))
        line = line[m.end():]
    else:
        line = LEVEL_RE.sub("", line, count=1)
    return ts, line


# --------------------------------------------------------------------------- 事件规则
# (key, category, regex)；同一行只匹配第一条规则，所以具体规则要放在通用规则之前
RULES = [
    # 锁 / 原子上下文（放在 WARNING 通用规则之前）
    ("lockdep_circular", "lock", r"WARNING: possible circular locking dependency"),
    ("lockdep_recursive", "lock", r"WARNING: possible recursive locking detected"),
    ("lockdep_inconsistent", "lock", r"WARNING: inconsistent lock state"),
    ("lockdep_irq_order", "lock", r"WARNING: (HARD|SOFT)IRQ-\S+ -> (HARD|SOFT)IRQ-\S+ lock order detected"),
    ("lockdep_other", "lock", r"WARNING: (bad unlock balance detected|held lock freed|suspicious RCU usage|"
                              r"lock held when returning to user space|possible irq lock inversion)"),
    ("sleep_in_atomic", "lock", r"BUG: sleeping function called from invalid context"),
    ("sched_atomic", "lock", r"BUG: scheduling while atomic"),
    ("spinlock_bug", "lock", r"BUG: spinlock (lockup|recursion|wrong owner|already unlocked|bad magic|wrong CPU)"),
    # 内存检测
    ("kasan", "memory", r"BUG: KASAN: [\w-]+"),
    ("kfence", "memory", r"BUG: KFENCE: [\w-]+"),
    ("ubsan", "memory", r"UBSAN: [\w-]+"),
    ("bad_page", "memory", r"BUG: Bad page (state|map)"),
    ("list_corrupt", "memory", r"list_(add|del) corruption|list_add double add"),
    ("slub_debug", "memory", r"^BUG [\w-]+ \(.*\): "),
    ("refcount", "memory", r"refcount_t: (underflow|overflow|addition on 0|saturated|decrement hit 0)"),
    # 挂起 / 锁死 / RCU
    ("hung_task", "hung", r"INFO: task \S+:\d+ blocked for more than \d+ seconds"),
    ("wq_lockup", "hung", r"BUG: workqueue lockup"),
    ("rcu_stall", "rcu", r"rcu: INFO: rcu_\w+ (self-)?detected stalls?|INFO: rcu_\w+ (self-)?detected stalls?"),
    ("rcu_kthread_starved", "rcu", r"rcu_\w+ kthread (starved|timer wakeup didn't happen)"),
    ("soft_lockup", "lockup", r"BUG: soft lockup - CPU#\d+ stuck for \d+s"),
    ("hard_lockup", "lockup", r"Watchdog detected hard LOCKUP on cpu \d+|NMI watchdog: .*hard LOCKUP"),
    # 内存不足
    ("oom", "oom", r"invoked oom-killer"),
    ("oom_kill", "oom", r"Out of memory"),
    ("alloc_fail", "oom", r"page allocation failure: order:\d+"),
    # Oops 类
    ("null_deref", "oops", r"Unable to handle kernel NULL pointer dereference"),
    ("paging_request", "oops", r"Unable to handle kernel (paging request|access to user memory|"
                               r"write to read-only memory|execute from non-executable memory)"),
    ("x86_fault", "oops", r"BUG: (unable to handle page fault|kernel NULL pointer dereference)"),
    ("gpf", "oops", r"general protection fault"),
    ("arm32_unhandled", "oops", r"Unhandled fault: .* at 0x[0-9a-f]+"),
    ("kernel_bug", "oops", r"kernel BUG at \S+"),
    ("serror", "oops", r"SError Interrupt|Asynchronous SError"),
    ("stack_overflow", "oops", r"Kernel stack overflow|stack-protector: Kernel stack is corrupted|kernel stack overflow"),
    ("oops", "oops", r"Internal error: Oops"),
    ("bad_mode", "oops", r"Bad mode in .* handler|Unexpected kernel BRK exception"),
    # 启动
    ("rootfs_fail", "boot", r"VFS: Unable to mount root fs|VFS: Cannot open root device"),
    ("no_init", "boot", r"No working init found|Requested init \S+ failed|Attempted to kill init"),
    # 通用 WARNING（放在最后）
    ("warning", "warn", r"WARNING: CPU: \d+ PID: \d+ at \S+"),
    # panic（通常是结果）
    ("panic", "panic", r"Kernel panic - not syncing"),
]
RULES = [(k, c, re.compile(r)) for k, c, r in RULES]

CAT_NAME = {
    "oops": "内核异常（Oops）", "warn": "WARNING", "memory": "内存错误检测", "lock": "锁 / 原子上下文",
    "hung": "任务挂起", "rcu": "RCU stall", "lockup": "CPU 锁死", "oom": "内存不足", "boot": "启动失败",
    "panic": "panic",
}
CAT_REFS = {
    "oops": ["oops-anatomy-{arch}.md", "bug-pattern-library.md"],
    "warn": ["bug-pattern-library.md"],
    "memory": ["kasan-kfence.md", "bug-pattern-library.md"],
    "lock": ["lockdep.md", "bug-pattern-library.md"],
    "hung": ["hung-task.md", "lockdep.md"],
    "rcu": ["rcu-stall.md", "watchdog.md"],
    "lockup": ["watchdog.md", "rcu-stall.md"],
    "oom": ["oom.md"],
    "boot": ["boot-failure.md"],
    "panic": ["log-taxonomy.md"],
}
SECONDARY = {"panic"}

# --------------------------------------------------------------------------- 字段提取
FRAME_RE = re.compile(r"(\?\s+)?([A-Za-z_][\w.$]*)\+0x([0-9a-f]+)/0x([0-9a-f]+)(?:\s+\[([\w-]+)\])?")
TRACE_HDR_RE = re.compile(r"^\s*(Call trace|Call Trace|Backtrace)\s*:?")
TRACE_SKIP_RE = re.compile(r"^\s*(</?(IRQ|TASK|NMI|SOFTIRQ)>|Exception stack|\(ptrval\)|\s*$)")
TRACE_END_RE = re.compile(r"^\s*(Code:|---\[ ?end|Kernel panic|Modules linked in|SMP: stopping|irq event stamp|"
                          r"RIP:|pc :|Mem-Info|INFO:|BUG:|WARNING:)")

PC_RES = [
    ("arm64", re.compile(r"^\s*pc\s*:\s*(.+?)\s*$")),
    ("arm32", re.compile(r"PC is at (.+?)\s*$")),
    ("x86", re.compile(r"RIP: \w+:(\S+)")),
    ("riscv", re.compile(r"^\s*epc\s*:\s*(.+?)\s*$")),
]
LR_RES = [re.compile(r"^\s*lr\s*:\s*(.+?)\s*$"), re.compile(r"LR is at (.+?)\s*$"), re.compile(r"^\s*ra\s*:\s*(.+?)\s*$")]
ADDR_RES = [
    re.compile(r"at virtual address ([0-9a-fA-F]+)"),
    re.compile(r"for address: (?:0x)?([0-9a-f]+)"),
    re.compile(r"\baddress:\s*(?:0x)?([0-9a-fA-F]+)\b"),   # x86: BUG: kernel NULL pointer dereference, address: ...
    re.compile(r"\bCR2:\s*(?:0x)?([0-9a-fA-F]+)\b"),
    re.compile(r"Unhandled fault: .* at 0x([0-9a-f]+)"),
    re.compile(r"(?:Read|Write) of size \d+ at addr ([0-9a-f]+)"),
    re.compile(r"(?:read|write|free) at 0x([0-9a-f]+)"),
]
ESR_RE = re.compile(r"ESR = (0x[0-9a-f]+)")
FAR_RE = re.compile(r"FAR = (0x[0-9a-f]+)")
OOPS_CODE_RE = re.compile(r"Internal error: Oops[^:]*: ([0-9a-f]+) \[#(\d+)\]")
CPU_RE = re.compile(r"CPU: (\d+) (?:UID: \d+ )?PID: (\d+) Comm: (.+?) (Not tainted|Tainted: [A-Z ]+?)\s+(\d+\.\d+\S*)")
MOD_RE = re.compile(r"Modules linked in:(.*)")
HW_RE = re.compile(r"Hardware name: (.+)")
CODE_RE = re.compile(r"^\s*Code: (.+)")
PSTATE_RE = re.compile(r"pstate: ([0-9a-f]+) \(([^)]*)\)")
ARM32_FLAGS_RE = re.compile(r"Flags: .*IRQs (on|off)")
KASAN_RE = re.compile(r"BUG: KASAN: ([\w-]+) in (\S+)")
KASAN_ACC_RE = re.compile(r"(Read|Write) of size (\d+) at addr ([0-9a-f]+) by task (.+)")
WARN_AT_RE = re.compile(r"WARNING: CPU: \d+ PID: \d+ at (\S+) (\S+)")
BUG_AT_RE = re.compile(r"kernel BUG at (\S+)")
HUNG_RE = re.compile(r"INFO: task (\S+):(\d+) blocked for more than (\d+) seconds")
SOFTLOCK_RE = re.compile(r"stuck for (\d+)s! \[(.*?):(\d+)\]")
OOM_KILL_RE = re.compile(r"Killed process (\d+) \((.*?)\)")

CTX_RULES = [
    (r"^(gic_handle_irq|handle_irq_event|__handle_irq_event_percpu|handle_irq_event_percpu|generic_handle_irq|"
     r"generic_handle_domain_irq|handle_level_irq|handle_edge_irq|handle_fasteoi_irq|el1_irq|el1_interrupt|"
     r"el0_irq|__irq_svc|__irq_usr|asm_common_interrupt|common_interrupt|hrtimer_interrupt|"
     r"__hrtimer_run_queues|arch_timer_handler_\w+)$", "hardirq"),
    (r"^(__do_softirq|handle_softirqs|do_softirq|irq_exit|irq_exit_rcu|run_ksoftirqd|tasklet_action_common|"
     r"tasklet_action|tasklet_hi_action|net_rx_action|blk_done_softirq|rcu_core|rcu_do_batch|rcu_core_si|"
     r"run_timer_softirq|call_timer_fn|__run_timers|hrtimer_run_softirq)$", "softirq"),
    (r"^(irq_thread|irq_thread_fn|irq_forced_thread_fn)$", "threaded_irq"),
    (r"^(process_one_work|worker_thread)$", "workqueue"),
    (r"^(el0_svc|el0_svc_common|do_el0_svc|invoke_syscall|ret_fast_syscall|do_syscall_64|"
     r"entry_SYSCALL_64_after_hwframe|vector_swi|__arm64_sys_\w+|__se_sys_\w+|__do_sys_\w+|__x64_sys_\w+)$",
     "syscall"),
    (r"^(do_idle|cpu_startup_entry|arch_cpu_idle|default_idle_call|cpuidle_enter_state)$", "idle"),
    (r"^(kthread|ret_from_fork)$", "kthread"),
    (r"^(really_probe|driver_probe_device|__driver_probe_device|platform_probe|i2c_device_probe|spi_probe|"
     r"deferred_probe_work_func)$", "probe"),
    (r"^(do_init_module|load_module|__do_sys_finit_module|__do_sys_init_module)$", "module_load"),
    (r"^(device_release_driver_internal|__device_release_driver|platform_remove|i2c_device_remove|"
     r"delete_module|__do_sys_delete_module|free_module)$", "unbind_or_rmmod"),
    (r"^(pm_suspend|suspend_devices_and_enter|dpm_suspend\w*|dpm_resume\w*|device_suspend\w*|device_resume\w*|"
     r"rpm_suspend|rpm_resume|pm_runtime_work)$", "power_mgmt"),
]
CTX_RULES = [(re.compile(r), lab) for r, lab in CTX_RULES]
CTX_DESC = {
    "hardirq": "硬中断上下文（不可睡眠）", "softirq": "软中断上下文（不可睡眠）",
    "threaded_irq": "线程化中断（进程上下文，可睡眠）", "workqueue": "workqueue（进程上下文，可睡眠）",
    "syscall": "系统调用（用户进程触发）", "idle": "被中断的是 idle 任务", "kthread": "内核线程",
    "probe": "驱动 probe 过程中", "module_load": "模块加载过程中", "unbind_or_rmmod": "驱动解绑或模块卸载过程中",
    "power_mgmt": "电源管理（suspend/resume/runtime PM）过程中",
}


def parse_frame(text):
    m = FRAME_RE.search(text)
    if not m:
        return None
    return {"func": m.group(2), "off": "0x" + m.group(3), "size": "0x" + m.group(4),
            "module": m.group(5), "unreliable": bool(m.group(1)), "raw": text.strip()}


def detect_arch(blk):
    joined = "\n".join(blk)
    if "pstate:" in joined or "ESR = " in joined or re.search(r"^\s*x29:", joined, re.M):
        return "arm64"
    if "PC is at" in joined or "psr:" in joined:
        return "arm32"
    if "RIP:" in joined:
        return "x86"
    if re.search(r"^\s*epc\s*:", joined, re.M):
        return "riscv"
    return None


# ARM64 的实际 VA 位数。日志/配置里出现过的形式（大小写不敏感）都接受；
# 找不到就返回 None，让地址分类标 unknown 而不是按 48-bit 猜。
VA_BITS_RES = [
    re.compile(r"\bVA_BITS\b\s*[=:]\s*(\d+)\b", re.I),
    re.compile(r"\bCONFIG_ARM64_VA_BITS\s*[=:]\s*(\d+)\b", re.I),
    re.compile(r"\bCONFIG_ARM64_VA_BITS_(\d+)\s*=\s*y\b", re.I),
    re.compile(r"\b(\d+)\s*-?\s*bit\s+VA\b", re.I),
    re.compile(r"\baddress sizes\s*:.*?(\d+)\s+bits\s+virtual", re.I),
]


def detect_va_bits(texts):
    """从日志中提取 ARM64 实际 VA_BITS；没有明确依据时返回 None。"""
    for t in texts:
        for rx in VA_BITS_RES:
            m = rx.search(t)
            if not m:
                continue
            try:
                v = int(m.group(1))
            except ValueError:
                continue
            if 8 <= v <= 64:      # 明显的垃圾值不采用；越界值会由 classify_address 标 unknown
                return v
    return None


def collect_trace(blk):
    frames = []
    i = 0
    while i < len(blk):
        if TRACE_HDR_RE.match(blk[i]):
            j = i + 1
            misses = 0
            while j < len(blk) and len(frames) < 64:
                t = blk[j]
                if TRACE_END_RE.match(t):
                    break
                fr = parse_frame(t)
                if fr:
                    frames.append(fr)
                    misses = 0
                elif TRACE_SKIP_RE.match(t):
                    pass
                else:
                    misses += 1
                    if misses > 2:
                        break
                j += 1
            if frames:
                return frames
            i = j
        i += 1
    return frames


def infer_context(frames, comm, irqs_masked):
    labels = []
    for fr in frames:
        for rx, lab in CTX_RULES:
            if rx.match(fr["func"]) and lab not in labels:
                labels.append(lab)
    primary = None
    for lab in labels:   # 调用栈从内到外，最先出现的执行上下文最贴近出错点
        if lab in ("hardirq", "softirq", "threaded_irq", "workqueue", "syscall", "kthread"):
            primary = lab
            break
    if comm:
        if primary is None and comm.startswith("irq/"):
            primary = "threaded_irq"
        elif primary is None and comm.startswith("kworker/"):
            primary = "workqueue"
    result = {"primary": primary, "primary_desc": CTX_DESC.get(primary, "未能判断"),
              "labels": labels, "irqs_masked": irqs_masked}
    return result


REPORT_END_RE = re.compile(r"---\[ ?end (?:trace|Kernel panic)")


def _report_ended_between(inc, ev, texts):
    last_idx = inc["events"][-1]["idx"]
    return any(REPORT_END_RE.search(texts[k]) for k in range(last_idx + 1, ev["idx"]))


def group_incidents(events, texts):
    incs = []
    for ev in events:
        last = incs[-1] if incs else None
        if last and ev["cat"] == last["cat"] and ev["idx"] - last["start"] <= 40:
            keys = {e["key"] for e in last["events"]}
            # 同一个报告头再次出现 => 新报告（两条独立 WARNING/KASAN 等），无论行距多近。
            # 不同 key 但同类别（ARM64 的 "Unable to handle..."→"Internal error: Oops"、
            # OOM 的 "invoked oom-killer"→"Out of memory"）仍是同一报告的分节。
            repeated_header = ev["key"] in keys and last["cat"] != "hung"
            # 上一报告已经以 ---[ end trace ... ]--- 收尾：后面的事件一定属于新报告。
            ended = _report_ended_between(last, ev, texts)
            if not repeated_header and not ended:
                last["events"].append(ev)
                continue
        incs.append({"start": ev["idx"], "cat": ev["cat"], "events": [ev]})
    return incs


def extract(inc, texts, end, va_bits=None):
    blk = texts[inc["start"]:end]
    arch = detect_arch(blk)
    info = {"arch": arch}
    for t in blk:
        if "pc" not in info:
            for a, rx in PC_RES:
                m = rx.search(t)
                if m:
                    info["pc"] = parse_frame(m.group(1)) or {"raw": m.group(1)}
                    info.setdefault("arch", a)
                    break
        if "lr" not in info:
            for rx in LR_RES:
                m = rx.search(t)
                if m:
                    info["lr"] = parse_frame(m.group(1)) or {"raw": m.group(1)}
                    break
        if "fault_addr" not in info:
            for rx in ADDR_RES:
                m = rx.search(t)
                if m:
                    info["fault_addr"] = int(m.group(1), 16)
                    break
        m = ESR_RE.search(t)
        if m and "esr" not in info:
            info["esr"] = int(m.group(1), 16)
        m = FAR_RE.search(t)
        if m and "far" not in info:
            info["far"] = int(m.group(1), 16)
        m = OOPS_CODE_RE.search(t)
        if m and "oops_code" not in info:
            info["oops_code"] = int(m.group(1), 16)
            info["oops_count"] = int(m.group(2))
        m = CPU_RE.search(t)
        if m and "cpu" not in info:
            info.update(cpu=int(m.group(1)), pid=int(m.group(2)), comm=m.group(3).strip(),
                        tainted=m.group(4).replace("Tainted:", "").strip(), kernel=m.group(5))
        m = MOD_RE.search(t)
        if m and "modules" not in info:
            info["modules"] = m.group(1).split()
        m = HW_RE.search(t)
        if m and "hardware" not in info:
            info["hardware"] = m.group(1).strip()
        m = CODE_RE.match(t)
        if m and "code" not in info:
            info["code"] = m.group(1).strip()
        m = PSTATE_RE.search(t)
        if m and "irqs_masked" not in info:
            flags = m.group(2)
            dm = re.search(r"\b([dD][aA][iI][fF])\b", flags)
            if dm:
                info["irqs_masked"] = dm.group(1)[2] == "I"
            info["pstate"] = m.group(1)
        m = ARM32_FLAGS_RE.search(t)
        if m and "irqs_masked" not in info:
            info["irqs_masked"] = m.group(1) == "off"
        for key, rx in (("kasan", KASAN_RE), ("kasan_access", KASAN_ACC_RE), ("warn_at", WARN_AT_RE),
                        ("bug_at", BUG_AT_RE), ("hung", HUNG_RE), ("softlockup", SOFTLOCK_RE),
                        ("oom_killed", OOM_KILL_RE)):
            if key not in info:
                m = rx.search(t)
                if m:
                    info[key] = list(m.groups())

    info["trace"] = collect_trace(blk)
    if "pc" not in info and info["trace"]:
        info["pc_from_trace"] = info["trace"][0]

    bits = 32 if info.get("arch") == "arm32" else 64
    addr = info.get("far", info.get("fault_addr"))
    if info.get("arch") == "arm64" and va_bits is not None:
        info["va_bits"] = va_bits
    if addr is not None:
        info["fault_addr_class"] = classify_address(
            addr, bits,
            va_bits=va_bits if info.get("arch") in (None, "arm64") else None,
            arch=info.get("arch"),
        )
    if info.get("arch") == "arm64":
        esr = info.get("esr", info.get("oops_code"))
        if esr is not None:
            info["esr_decoded"] = decode_esr(esr, addr, va_bits=va_bits)
    elif info.get("arch") == "arm32" and "oops_code" in info:
        info["arm32_fsr"] = f"0x{info['oops_code']:x}"
    info["context"] = infer_context(info["trace"], info.get("comm"), info.get("irqs_masked"))
    return info


def build_hints(inc):
    info = inc["info"]
    hints = []
    tainted = info.get("tainted", "")
    if "D" in tainted.split():
        hints.append("Tainted 含 D：在此之前已经发生过 Oops，往前查找更早的异常")
    if "W" in tainted.split():
        hints.append("Tainted 含 W：在此之前出现过 WARNING，它可能就是首个异常")
    if "O" in tainted.split() or "P" in tainted.split():
        hints.append("加载了外部/专有模块，优先检查这些模块是否位于调用栈中")
    ctx = info["context"]
    if ctx["primary"] in ("hardirq", "softirq"):
        hints.append(f"出错发生在{CTX_DESC[ctx['primary']]}：重点检查中断注册与资源初始化的顺序，以及与进程上下文的并发保护")
    if "probe" in ctx["labels"]:
        hints.append("出错发生在 probe 过程中：检查资源获取顺序、-EPROBE_DEFER 处理、devm 资源与手动资源的混用")
    if "unbind_or_rmmod" in ctx["labels"]:
        hints.append("出错发生在卸载或解绑过程中：检查中断、定时器、工作队列是否在释放资源之前停止")
    if "power_mgmt" in ctx["labels"]:
        hints.append("出错发生在电源管理流程中：检查 suspend 后是否仍有寄存器访问，以及 resume 时的初始化顺序")
    cls = info.get("fault_addr_class")
    if cls:
        hints.append(f"故障地址 {cls['addr']}：{cls['desc']}")
    esr = info.get("esr_decoded")
    if esr:
        hints.extend(esr.get("hints", []))
    if inc["cat"] == "oops" and any(fr.get("unreliable") for fr in info["trace"]):
        hints.append("调用栈中有 '?' 开头的帧，它们不可靠，只作参考")
    return hints


def analyze(lines, va_bits=None):
    norm = [normalize(l) for l in lines]
    texts = [t for _, t in norm]
    if va_bits is None:
        va_bits = detect_va_bits(texts)
    events = []
    for i, t in enumerate(texts):
        for key, cat, rx in RULES:
            if rx.search(t):
                events.append({"idx": i, "line": i + 1, "ts": norm[i][0], "key": key, "cat": cat, "text": t.strip()[:200]})
                break
    incs = group_incidents(events, texts)
    for n, inc in enumerate(incs):
        end = incs[n + 1]["start"] if n + 1 < len(incs) else len(texts)
        end = min(end, inc["start"] + 300)
        for k in range(inc["start"], end):
            if re.search(r"---\[ ?end (Kernel panic|trace)", texts[k]):
                end = k + 1
                break
        # 有些格式（如 KASAN、hung task）把关键信息放在首行之前几行，向前多取 2 行
        inc["info"] = extract(inc, texts, end, va_bits)
        inc["secondary"] = inc["cat"] in SECONDARY
        inc["hints"] = build_hints(inc)
        arch = inc["info"].get("arch")
        refs = []
        for r in CAT_REFS[inc["cat"]]:
            if "{arch}" in r:
                # 只有确实识别为 ARM64/ARM32 时才参考对应架构解剖；x86/RISC-V/未知
                # 架构绝不能回退到 ARM64 文档（寄存器语义不同）。
                if arch in ("arm64", "arm32"):
                    refs.append(r.format(arch=arch))
            else:
                refs.append(r)
        inc["refs"] = refs
    primary = [i for i in incs if not i["secondary"]]
    first = primary[0] if primary else (incs[0] if incs else None)
    return {"total_lines": len(lines), "incident_count": len(incs), "incidents": incs, "first": first}


# --------------------------------------------------------------------------- 输出
def fmt_frame(fr):
    if not fr:
        return "-"
    if "func" not in fr:
        return fr.get("raw", "-")
    s = f"{fr['func']}+{fr['off']}/{fr['size']}"
    if fr.get("module"):
        s += f" [{fr['module']}]"
    if fr.get("unreliable"):
        s = "? " + s
    return s


def print_incident(inc, title):
    info = inc["info"]
    ev0 = inc["events"][0]
    ts = f"[{ev0['ts']:.6f}] " if ev0["ts"] is not None else ""
    print(f"\n==== {title}：{CAT_NAME[inc['cat']]}（第 {ev0['line']} 行）====")
    print(f"  首行      : {ts}{ev0['text']}")
    if len(inc["events"]) > 1:
        print(f"  同组事件  : {', '.join(e['key'] for e in inc['events'])}")
    if "kernel" in info:
        print(f"  内核/CPU  : {info['kernel']}  CPU{info['cpu']}  PID {info['pid']}  Comm {info['comm']}")
        print(f"  Tainted   : {info['tainted'] or '无'}")
    if "hardware" in info:
        print(f"  硬件      : {info['hardware']}")
    if info.get("arch"):
        print(f"  架构      : {info['arch']}")
    if info.get("va_bits"):
        print(f"  VA_BITS   : {info['va_bits']}")
    print(f"  PC        : {fmt_frame(info.get('pc') or info.get('pc_from_trace'))}")
    if info.get("lr"):
        print(f"  LR        : {fmt_frame(info['lr'])}")
    cls = info.get("fault_addr_class")
    if cls:
        print(f"  故障地址  : {cls['addr']} → {cls['desc']}")
    esr = info.get("esr_decoded")
    if esr:
        print(f"  ESR       : {esr['esr']} → {esr.get('summary', '')}")
    if info.get("arm32_fsr"):
        print(f"  FSR       : {info['arm32_fsr']}（解读见 oops-anatomy-arm32.md 第 3 节）")
    for key, label in (("kasan", "KASAN"), ("kasan_access", "访问"), ("warn_at", "WARN 位置"),
                       ("bug_at", "BUG 位置"), ("hung", "挂起任务"), ("softlockup", "锁死任务"),
                       ("oom_killed", "被杀进程")):
        if key in info:
            print(f"  {label:<9} : {' '.join(str(x) for x in info[key])}")
    ctx = info["context"]
    masked = {True: "已屏蔽", False: "未屏蔽", None: "未知"}[ctx["irqs_masked"]]
    print(f"  执行上下文: {ctx['primary_desc']}  (IRQ {masked}；栈特征: {', '.join(ctx['labels']) or '无'})")
    if info.get("code"):
        print(f"  Code      : {info['code']}")
    if info["trace"]:
        print("  调用栈    :")
        for fr in info["trace"][:20]:
            print(f"      {fmt_frame(fr)}")
        if len(info["trace"]) > 20:
            print(f"      ...（共 {len(info['trace'])} 帧）")
    if inc["hints"]:
        print("  提示      :")
        for h in inc["hints"]:
            print(f"    - {h}")
    print(f"  参考文档  : {', '.join('references/' + r for r in inc['refs'])}")


def main():
    ap = argparse.ArgumentParser(description="结构化解析内核日志")
    ap.add_argument("log", help="日志文件路径，'-' 表示从标准输入读取")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--all", action="store_true", help="展开所有事故（默认只展开首个异常）")
    ap.add_argument("--va-bits", type=int,
                    help="ARM64 实际 VA_BITS（39/48/52 等）；缺省时从日志提取，提取不到则地址分类标 unknown")
    a = ap.parse_args()

    if a.log == "-":
        lines = sys.stdin.read().splitlines()
    else:
        with open(a.log, "r", encoding="utf-8", errors="replace") as fp:
            lines = fp.read().splitlines()

    res = analyze(lines, va_bits=a.va_bits)

    if a.json:
        def clean(o):
            if isinstance(o, dict):
                return {k: clean(v) for k, v in o.items() if k != "idx"}
            if isinstance(o, list):
                return [clean(x) for x in o]
            if isinstance(o, tuple):
                return [clean(x) for x in o]
            return o
        out = clean({"total_lines": res["total_lines"], "incident_count": res["incident_count"],
                     "first_incident_line": res["first"]["events"][0]["line"] if res["first"] else None,
                     "incidents": res["incidents"]})
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    print(f"共 {res['total_lines']} 行，识别到 {res['incident_count']} 个事故")
    if not res["incidents"]:
        print("未识别到已知的异常特征。建议：确认日志是否完整（是否包含异常前后的内容），"
              "或参考 references/log-taxonomy.md 人工检查；启动卡死参考 boot-failure.md")
        return 0
    print("\n事故时间线：")
    for inc in res["incidents"]:
        ev = inc["events"][0]
        ts = f"{ev['ts']:.6f}" if ev["ts"] is not None else "-"
        mark = "  ← 首个异常" if inc is res["first"] else ("  （通常是结果）" if inc["secondary"] else "")
        print(f"  L{ev['line']:<6} [{ts:>14}] {CAT_NAME[inc['cat']]:<14} {ev['text'][:90]}{mark}")

    print_incident(res["first"], "首个异常")
    if a.all:
        for n, inc in enumerate(res["incidents"]):
            if inc is not res["first"]:
                print_incident(inc, f"事故 #{n + 1}")
    elif res["incident_count"] > 1:
        print("\n（还有其他事故，使用 --all 展开）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
