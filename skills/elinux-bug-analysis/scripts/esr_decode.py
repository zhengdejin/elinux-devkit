#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""
esr_decode.py —— 解码 ARM64 ESR_ELx（异常综合征寄存器），并对故障地址（FAR）做分类

用法:
  esr_decode.py 0x96000005
  esr_decode.py 96000045 --far 0x0000000000000010
  esr_decode.py 0x0000000096000005 --json
  esr_decode.py --addr 0xdead000000000122           # 只做地址分类
  esr_decode.py --addr 0x00000100 --bits 32         # 32 位地址分类
  esr_decode.py --addr 0xfff0000000000000 --va-bits 52   # 按实际 VA_BITS 分类

说明:
  - 字段定义参考 Arm ARM（D17.2 ESR_EL1）。不同架构版本扩展的字段（FEAT_LPA2、FEAT_RAS、
    FEAT_MTE 等）已覆盖常见值；遇到 "未知" 时请对照对应版本的 Arm ARM。
  - 本文件也作为模块被 parse_kernel_log.py 导入（decode_esr / classify_address）。
"""
import argparse
import json
import sys


def _bits(v, hi, lo):
    return (v >> lo) & ((1 << (hi - lo + 1)) - 1)


# --------------------------------------------------------------------------- EC
EC_TABLE = {
    0x00: ("Unknown", "未知原因：最常见的是执行了未定义指令（代码被破坏、跳转到数据区、使用了 CPU 不支持的指令）"),
    0x01: ("WFI/WFE trap", "WFI/WFE 被捕获"),
    0x07: ("FP/SIMD access", "FP/SIMD 访问被捕获：例如内核态没有在 kernel_neon_begin()/end() 之间使用 NEON"),
    0x09: ("PAC trap", "指针认证指令被捕获"),
    0x0D: ("BTI", "BTI 异常：间接跳转的目标不是合法的 BTI 落点（函数指针被破坏，或汇编代码缺少 BTI 标记）"),
    0x0E: ("Illegal Execution State", "非法执行状态：异常返回时 SPSR 被破坏"),
    0x11: ("SVC (AArch32)", "32 位系统调用"),
    0x15: ("SVC (AArch64)", "64 位系统调用"),
    0x18: ("MSR/MRS/System instruction", "系统寄存器访问被捕获：在当前 EL 访问了无权限的系统寄存器"),
    0x19: ("SVE access", "SVE 访问被捕获"),
    0x1C: ("FPAC", "指针认证失败：返回地址或函数指针被篡改（栈破坏、ROP），或 PAC 密钥上下文错误"),
    0x20: ("Instruction Abort (lower EL)", "用户态取指异常"),
    0x21: ("Instruction Abort (current EL)", "内核取指异常：跳转到了非法地址（函数指针或回调被破坏、调用了已卸载模块的函数、栈上的返回地址被覆盖）"),
    0x22: ("PC alignment fault", "PC 未对齐：跳转目标被破坏"),
    0x24: ("Data Abort (lower EL)", "用户态数据访问异常（通常是正常的缺页，内核会处理）"),
    0x25: ("Data Abort (current EL)", "内核数据访问异常"),
    0x26: ("SP alignment fault", "SP 未对齐：栈指针被破坏"),
    0x28: ("FP exception (AArch32)", "32 位浮点异常"),
    0x2C: ("FP exception (AArch64)", "64 位浮点异常"),
    0x2F: ("SError", "异步系统错误（SError）：总线错误、ECC 错误等，PC 通常不精确"),
    0x30: ("Breakpoint (lower EL)", "用户态硬件断点"),
    0x31: ("Breakpoint (current EL)", "内核硬件断点"),
    0x32: ("Software Step (lower EL)", "用户态单步"),
    0x33: ("Software Step (current EL)", "内核单步"),
    0x34: ("Watchpoint (lower EL)", "用户态观察点"),
    0x35: ("Watchpoint (current EL)", "内核观察点（hw_breakpoint / KGDB）"),
    0x38: ("BKPT (AArch32)", "32 位 BKPT 指令"),
    0x3C: ("BRK (AArch64)", "BRK 指令：BUG()/WARN()、KASAN(SW_TAGS)、UBSAN trap、CFI、KGDB 等"),
}


# --------------------------------------------------------------------------- FSC
def fsc_info(fsc):
    """返回 (kind, 中文描述)。kind 用于生成提示。"""
    lvl = fsc & 0x3
    if 0x00 <= fsc <= 0x03:
        return "addr_size", f"地址大小错误（level {lvl}）"
    if fsc == 0x29:
        return "addr_size", "地址大小错误（level -1，FEAT_LPA2）"
    if 0x04 <= fsc <= 0x07:
        return "translation", f"转换错误（level {lvl}）：该虚拟地址没有有效映射"
    if fsc == 0x2B:
        return "translation", "转换错误（level -1，FEAT_LPA2）"
    if 0x08 <= fsc <= 0x0B:
        return "access_flag", f"访问标志错误（level {lvl}）"
    if 0x0C <= fsc <= 0x0F:
        return "permission", f"权限错误（level {lvl}）：有映射，但不允许本次访问"
    if fsc == 0x10:
        return "sea", "同步外部中止（非页表遍历）：总线返回错误"
    if fsc == 0x11:
        return "tag_check", "同步标签检查错误（MTE）"
    if fsc == 0x13:
        return "sea_walk", "页表遍历时同步外部中止（level -1）"
    if 0x14 <= fsc <= 0x17:
        return "sea_walk", f"页表遍历时同步外部中止（level {lvl}）"
    if fsc == 0x18:
        return "ecc", "内存访问时的同步奇偶校验/ECC 错误"
    if fsc == 0x1B:
        return "ecc_walk", "页表遍历时奇偶校验/ECC 错误（level -1）"
    if 0x1C <= fsc <= 0x1F:
        return "ecc_walk", f"页表遍历时奇偶校验/ECC 错误（level {lvl}）"
    if fsc == 0x21:
        return "alignment", "对齐错误"
    if fsc == 0x30:
        return "tlb_conflict", "TLB 冲突中止"
    if fsc == 0x31:
        return "atomic_hw_update", "不支持的硬件原子更新"
    if fsc == 0x34:
        return "impdef", "实现定义：lockdown"
    if fsc == 0x35:
        return "impdef", "实现定义：不支持的独占/原子访问（常见于对 Device 内存或非 cacheable 内存执行原子指令）"
    return "unknown", f"未知 FSC 0x{fsc:02x}（请对照 Arm ARM）"


# --------------------------------------------------------------------------- BRK
def brk_name(imm):
    """立即数含义以内核 arch/arm64/include/asm/brk-imm.h 为准。"""
    if imm == 0x100:
        return "FAULT_BRK_IMM：异常修复相关"
    if imm == 0x400:
        return "KGDB 动态断点"
    if imm == 0x401:
        return "KGDB 编译期断点"
    if imm == 0x800:
        return "BUG_BRK_IMM：BUG()/BUG_ON() 触发（WARN() 也使用该立即数，但 WARN 不会产生 Oops）"
    if (imm & ~0xFF) == 0x900:
        return "KASAN_BRK_IMM：KASAN（SW_TAGS 模式）检测到内存错误"
    if (imm & ~0xFF) == 0x5500:
        return f"UBSAN_BRK_IMM：UBSAN trap（检查类型 {imm & 0xFF}）"
    if imm >= 0x8000:
        return "CFI_BRK_IMM：Kernel CFI 检查失败（间接调用目标的函数类型与期望不符）"
    return "未知 BRK 立即数（请对照 brk-imm.h）"


# --------------------------------------------------------------------------- 地址分类
def _repeated_byte(addr, nbytes, byte, min_count):
    data = addr.to_bytes(nbytes, "big")
    return sum(1 for b in data if b == byte) >= min_count


def classify_address(addr, bits=None, va_bits=None, arch=None):
    """对故障地址分类，返回 dict(kind, desc, hint)。

    bits 为 32 或 64（机器字长）；为 None 时按数值大小推断。
    va_bits 为 ARM64 日志中的实际 VA 位数（常见 36/39/40/42/44/47/48/52）。
    arch 为日志判定的架构。ARM64 未给出实际 VA_BITS 时，无法区分用户/内核/
    非规范地址的一律返回 kind="unknown"，不再按固定的 52-bit 用户阈值或
    48-bit 内核布局猜测（同样一地址在 39/48/52-bit 配置下含义不同）。
    x86/riscv 没有提供 va_bits 时仍按旧的 48-bit 规范布局规则处理。
    """
    if bits is None:
        bits = 64 if addr > 0xFFFFFFFF else 32
    if isinstance(bits, int) and bits not in (32, 64):
        # 容错：把非 32/64 的位数直接当成 VA 位数（39/48/52 等），按 64 位地址处理
        if bits > 32 and va_bits is None:
            va_bits = bits
        bits = 64 if bits > 32 else 32
    r = {"addr": f"0x{addr:0{bits // 4}x}", "bits": bits}
    if va_bits is not None:
        r["va_bits"] = va_bits

    def ret(kind, desc, hint=""):
        r.update(kind=kind, desc=desc, hint=hint)
        return r

    if bits == 64:
        if addr < 0x10000:
            if addr == 0:
                return ret("null", "空指针本身被解引用", "检查该指针在何处应被赋值，是否存在初始化顺序问题或竞态")
            return ret("null_offset", f"NULL + 0x{addr:x}：访问空结构体指针的成员",
                       f"用 pahole -C <struct> 或 gdb 'ptype /o struct xxx' 查找偏移 0x{addr:x} 对应的成员；"
                       "注意 ERR_PTR 加成员偏移后也可能回绕成小地址")
        if addr >= (1 << 64) - 0x2000:
            errno = (1 << 64) - addr
            return ret("err_ptr", f"ERR_PTR 区域（约为 -{errno}，可能包含成员偏移）",
                       "调用方没有用 IS_ERR()/IS_ERR_OR_NULL() 检查返回值就直接使用")
        if (addr >> 48) == 0xDEAD:
            low = addr & 0xFFFFFFFFFFFF
            if low in (0x100, 0x108):
                return ret("list_poison1", "LIST_POISON1（0xdead000000000100）：list_del() 之后又通过 next 访问",
                           "节点已从链表删除，但仍被遍历或再次 list_del；检查遍历时是否持锁、是否使用了 _safe 遍历")
            if low in (0x122, 0x12A):
                return ret("list_poison2", "LIST_POISON2（0xdead000000000122）：list_del() 之后又通过 prev 访问",
                           "重复 list_del，或删除后再次操作；检查 list_del 与遍历的并发保护")
            return ret("poison", "POISON_POINTER_DELTA 区域（0xdead...）：访问了被毒化的指针",
                       "对照 include/linux/poison.h 判断具体是哪种毒化值")
        if _repeated_byte(addr, 8, 0x6B, 6):
            return ret("slab_free_poison", "slab 释放毒化值（0x6b，POISON_FREE）：释放后使用（UAF）",
                       "开启 KASAN 或 slub_debug=FZPU 获取分配和释放的调用栈")
        if _repeated_byte(addr, 8, 0x5A, 6):
            return ret("slab_inuse_poison", "slab 未初始化毒化值（0x5a，POISON_INUSE）：使用了未初始化的 kmalloc 内存",
                       "检查是否应使用 kzalloc，或者字段在使用前是否赋值")
        if _repeated_byte(addr, 8, 0xA5, 6):
            return ret("slab_end_poison", "slab 毒化结束标记（0xa5，POISON_END）", "疑似越界读写到对象尾部")

        if va_bits is not None:
            # ARM64 64-bit 布局：用户地址 < 2^VA_BITS；内核地址高 (64-VA_BITS) 位全 1，
            # 即 >= 2^64 - 2^VA_BITS。线性映射与 vmalloc/模块区以 PAGE_END 为界，
            # PAGE_END = 2^64 - 2^(min(VA_BITS, 48) - 1)（52-bit VA 时线性映射仍按
            # 48-bit 兼容边界，参见 arch/arm64/include/asm/memory.h）。
            if (not isinstance(va_bits, int) or isinstance(va_bits, bool)
                    or va_bits < 32 or va_bits > 52):
                return ret("unknown",
                           f"无法判定：不支持的 VA_BITS={va_bits!r}（ARM64 常见 36/39/40/42/44/47/48/52）",
                           "用 --va-bits 指定日志实际 VA_BITS；不要按 48-bit 布局猜测")
            user_limit = 1 << va_bits
            kernel_base = (1 << 64) - (1 << va_bits)
            if addr < user_limit:
                return ret("user", f"用户空间地址（VA_BITS={va_bits}，用户上限 2^{va_bits}）",
                           "内核直接解引用了用户指针（应使用 copy_from_user/get_user），"
                           "或者指针被破坏后恰好落在该范围")
            if addr >= kernel_base:
                page_end = (1 << 64) - (1 << (min(va_bits, 48) - 1))
                if addr < page_end:
                    region = f"线性映射区（kmalloc/页分配器内存；VA_BITS={va_bits}）"
                else:
                    region = f"vmalloc / 模块 / 内核镜像 / ioremap 区（VA_BITS={va_bits}）"
                return ret("kernel", f"内核地址：{region}",
                           "具体布局取决于 VA 位数和内核版本，参见 Documentation/arch/arm64/memory.rst；"
                           "若是 ioremap/vmalloc 区的转换错误，检查是否已 iounmap/vfree，或越过了映射范围")
            return ret("noncanonical",
                       f"非规范地址（VA_BITS={va_bits}：既不在用户范围 [0, 2^{va_bits})，"
                       f"也不在内核范围 [{kernel_base:#x}, 2^64)）",
                       "指针被破坏（内存踩踏、未初始化、位翻转）；与合法地址比较是否只差 1 bit，"
                       "若是需排查硬件；另请确认日志的 VA_BITS 是否与实际内核配置一致")

        if arch in ("x86", "riscv"):
            # 没有显式 VA_BITS 时的旧规则（48-bit 规范地址布局）。
            if addr < (1 << 52):
                return ret("user", "用户空间地址范围",
                           "内核直接解引用了用户指针（应使用 copy_from_user/get_user），"
                           "或者指针被破坏后恰好落在该范围")
            if (addr >> 48) == 0xFFFF:
                if addr < 0xFFFF800000000000:
                    region = "线性映射区（kmalloc/页分配器内存；48-bit VA 且内核 ≥5.4 时成立）"
                else:
                    region = "vmalloc / 模块 / 内核镜像 / ioremap 区（48-bit VA 且内核 ≥5.4 时成立）"
                return ret("kernel", f"内核地址：{region}",
                           "具体布局取决于 VA 位数和内核版本，参见 Documentation/arch/arm64/memory.rst；"
                           "若是 ioremap/vmalloc 区的转换错误，检查是否已 iounmap/vfree，或越过了映射范围")
            return ret("noncanonical", "非规范地址：高位既不全 0 也不全 1",
                       "指针被破坏（内存踩踏、未初始化、位翻转）；与合法地址比较是否只差 1 bit，若是需排查硬件")

        return ret("unknown",
                   f"无法判定 {r['addr']} 属于用户还是内核空间：ARM64 的实际 VA_BITS 未知"
                   "（39/48/52-bit 的布局不同）",
                   "从启动日志中的 VA_BITS / CONFIG_ARM64_VA_BITS（或 /proc/cpuinfo 的 virtual 位数）"
                   "确认实际值后用 --va-bits 指定；不要按 48-bit 布局猜测")

    # ---- 32 位
    if addr in (0x100, 0x122):
        name = "LIST_POISON1" if addr == 0x100 else "LIST_POISON2"
        return ret("list_poison", f"{name}（32 位下也落在 NULL+偏移范围）：list_del 后又访问，或 NULL+0x{addr:x}",
                   "两种可能都要考虑：链表节点删除后被访问，或空结构体指针访问偏移 0x%x 的成员" % addr)
    if addr < 0x10000:
        if addr == 0:
            return ret("null", "空指针本身被解引用", "检查该指针的赋值时机")
        return ret("null_offset", f"NULL + 0x{addr:x}：访问空结构体指针的成员",
                   f"用 pahole 查找偏移 0x{addr:x} 对应的成员")
    if addr >= 0xFFFFF001:
        return ret("err_ptr", f"ERR_PTR(-{(1 << 32) - addr})", "调用方没有用 IS_ERR() 检查返回值")
    if _repeated_byte(addr, 4, 0x6B, 3):
        return ret("slab_free_poison", "slab 释放毒化值（0x6b）：释放后使用（UAF）", "开启 KASAN 或 slub_debug=FZPU")
    if _repeated_byte(addr, 4, 0x5A, 3):
        return ret("slab_inuse_poison", "slab 未初始化毒化值（0x5a）", "检查是否应使用 kzalloc")
    if 0xBF000000 <= addr < 0xC0000000:
        return ret("module", "模块区（按常见的 3G/1G 划分：PAGE_OFFSET=0xC0000000）",
                   "访问模块代码或数据出错；如果是取指错误，检查回调是否指向已卸载的模块")
    if addr >= 0xC0000000:
        return ret("kernel", "内核地址（lowmem / vmalloc / ioremap，按 3G/1G 划分）",
                   "若在 vmalloc/ioremap 区，检查映射是否已被释放")
    return ret("user", "用户空间地址（按 3G/1G 划分；若 PAGE_OFFSET=0x80000000 需重新判断）",
               "内核直接访问了用户指针，或指针被破坏")


# --------------------------------------------------------------------------- 主解码
def decode_esr(esr, far=None, va_bits=None):
    ec = _bits(esr, 31, 26)
    il = _bits(esr, 25, 25)
    iss = _bits(esr, 24, 0)
    iss2 = _bits(esr, 55, 32)
    ec_name, ec_desc = EC_TABLE.get(ec, (f"EC 0x{ec:02x}", "未收录的异常类别，请对照 Arm ARM"))

    res = {
        "esr": f"0x{esr:016x}",
        "ec": f"0x{ec:02x}",
        "ec_name": ec_name,
        "ec_desc": ec_desc,
        "il": "32-bit 指令" if il else "16-bit 指令",
        "iss": f"0x{iss:07x}",
        "fields": [],
        "hints": [],
    }
    if iss2:
        res["iss2"] = f"0x{iss2:06x}"
    f = res["fields"]
    hints = res["hints"]

    far_cls = classify_address(far, 64, va_bits=va_bits) if far is not None else None
    if far_cls:
        res["far"] = far_cls

    if ec in (0x24, 0x25):   # Data Abort
        isv = _bits(iss, 24, 24)
        f.append(("ISV", isv, "指令综合信息有效" if isv else "指令综合信息无效（SAS/SRT 等不可用）"))
        if isv:
            sas = _bits(iss, 23, 22)
            f.append(("SAS", sas, f"访问大小 {1 << sas} 字节"))
            f.append(("SSE", _bits(iss, 21, 21), "符号扩展"))
            f.append(("SRT", _bits(iss, 20, 16), f"传输寄存器 x{_bits(iss, 20, 16)}"))
            f.append(("SF", _bits(iss, 15, 15), "64 位寄存器" if _bits(iss, 15, 15) else "32 位寄存器"))
            f.append(("AR", _bits(iss, 14, 14), "acquire/release 语义"))
        f.append(("VNCR", _bits(iss, 13, 13), ""))
        f.append(("SET", _bits(iss, 12, 11), "同步错误类型（FEAT_RAS）"))
        fnv = _bits(iss, 10, 10)
        f.append(("FnV", fnv, "FAR 无效" if fnv else "FAR 有效"))
        ea = _bits(iss, 9, 9)
        f.append(("EA", ea, "外部中止" if ea else ""))
        cm = _bits(iss, 8, 8)
        f.append(("CM", cm, "由 cache 维护指令触发" if cm else ""))
        f.append(("S1PTW", _bits(iss, 7, 7), "stage-2 页表遍历时出错" if _bits(iss, 7, 7) else ""))
        wnr = _bits(iss, 6, 6)
        f.append(("WnR", wnr, "写访问" if wnr else "读访问"))
        dfsc = _bits(iss, 5, 0)
        kind, fdesc = fsc_info(dfsc)
        f.append(("DFSC", f"0x{dfsc:02x}", fdesc))
        res["fsc_kind"] = kind
        res["summary"] = f"{ec_name}：{'写' if wnr else '读'}访问，{fdesc}"

        if fnv:
            hints.append("FnV=1：FAR 不可信，不要依据 FAR 判断出错地址")
        if cm:
            hints.append("CM=1：出错的是 cache 维护操作（dma_sync_*、flush_dcache 等）作用的地址，检查 DMA 缓冲区是否已释放或越界")
        if kind == "translation":
            if far_cls and far_cls["kind"] in ("null", "null_offset", "list_poison"):
                hints.append(f"空指针类访问：{far_cls['desc']}")
            elif far_cls and far_cls["kind"] == "user":
                hints.append("内核访问了用户地址且无映射：检查是否直接解引用了 __user 指针")
            else:
                hints.append("访问了没有映射的地址：野指针、已 vfree/iounmap 的区域、越过映射末尾，或栈溢出触及 guard page")
        elif kind == "permission":
            if wnr:
                hints.append("向只读内存写：const 数据、rodata、代码段（STRICT_KERNEL_RWX 生效），或写了只读映射的 DMA/共享内存")
            else:
                hints.append("读取了无权限的内存：常见于 PAN 开启时内核直接读用户地址（应使用 copy_from_user）")
        elif kind in ("sea", "sea_walk"):
            hints.append("同步外部中止：访问的外设可能未上电、时钟未开、处于复位状态，或地址落在总线空洞；"
                         "检查 clk_prepare_enable/pm_runtime_get 是否在寄存器访问之前完成")
        elif kind in ("ecc", "ecc_walk"):
            hints.append("ECC/奇偶校验错误：优先排查硬件（DDR 稳定性、电压、温度）")
        elif kind == "alignment":
            hints.append("非对齐访问：通常是对 Device 内存（ioremap 区）做了非对齐或成组访问，例如对 __iomem 使用 memcpy、"
                         "直接解引用 __iomem 结构体；应使用 readl/writel、memcpy_fromio/memcpy_toio")
        elif kind == "tag_check":
            hints.append("MTE 标签不匹配：越界或释放后使用，处理方式与 KASAN 报告类似")
        elif kind == "impdef" and dfsc == 0x35:
            hints.append("对不支持原子操作的内存执行了独占/原子指令：检查是否在 Device 或非 cacheable 内存上使用 atomic_* 或 spinlock")

    elif ec in (0x20, 0x21):   # Instruction Abort
        f.append(("SET", _bits(iss, 12, 11), "同步错误类型（FEAT_RAS）"))
        fnv = _bits(iss, 10, 10)
        f.append(("FnV", fnv, "FAR 无效" if fnv else "FAR 有效"))
        f.append(("EA", _bits(iss, 9, 9), "外部中止" if _bits(iss, 9, 9) else ""))
        f.append(("S1PTW", _bits(iss, 7, 7), ""))
        ifsc = _bits(iss, 5, 0)
        kind, fdesc = fsc_info(ifsc)
        f.append(("IFSC", f"0x{ifsc:02x}", fdesc))
        res["fsc_kind"] = kind
        res["summary"] = f"{ec_name}：{fdesc}"
        if ec == 0x21:
            hints.append("内核跳转到了非法地址：查看 lr 确定是谁发起的跳转；重点检查函数指针、ops 回调、"
                         "已卸载模块注册的回调（定时器、工作队列、通知链）")
            if kind == "permission":
                hints.append("取指权限错误：试图执行不可执行的内存（数据区、栈、已释放的模块内存）")

    elif ec == 0x2F:   # SError
        ids = _bits(iss, 24, 24)
        f.append(("IDS", ids, "实现定义的综合信息" if ids else "架构定义的综合信息"))
        if not ids:
            f.append(("IESB", _bits(iss, 13, 13), "在错误同步屏障处同步"))
            aet = _bits(iss, 12, 10)
            aet_map = {0: "UC 不可遏制", 1: "UEU 不可恢复", 2: "UEO 可重启", 3: "UER 可恢复", 6: "CE 已纠正"}
            f.append(("AET", aet, aet_map.get(aet, "保留")))
            f.append(("EA", _bits(iss, 9, 9), ""))
            dfsc = _bits(iss, 5, 0)
            f.append(("DFSC", f"0x{dfsc:02x}", "未分类" if dfsc == 0 else ("异步 SError" if dfsc == 0x11 else "其他")))
        res["summary"] = "SError：异步系统错误"
        hints.append("SError 是异步的，日志中的 pc 通常不是真正的出错指令；需要检查出错时间点前后的外设访问")
        hints.append("常见原因：访问未上电或时钟未开的外设、写只读寄存器导致总线报错、DMA 访问非法地址、DDR 不稳定")
        hints.append("可以在可疑的寄存器访问后加 dsb(sy) 或 isb()，让 SError 尽早暴露，以缩小范围（仅用于调试）")

    elif ec == 0x3C:   # BRK
        imm = _bits(iss, 15, 0)
        f.append(("Comment", f"0x{imm:04x}", brk_name(imm)))
        res["summary"] = f"BRK #{imm:#x}：{brk_name(imm)}"
        if imm == 0x800:
            hints.append("BUG() 触发：日志中通常有 'kernel BUG at file:line'，直接查看该行的断言条件")

    elif ec == 0x00:
        res["summary"] = "未定义指令（EC=0）"
        hints.append("执行了未定义指令：代码段被覆盖、跳转到数据区，或使用了 CPU 不支持的扩展指令（检查编译选项 -march）")

    else:
        res["summary"] = f"{ec_name}"

    return res


def format_text(res):
    out = [f"ESR  = {res['esr']}",
           f"  EC  = {res['ec']}  {res['ec_name']}",
           f"        {res['ec_desc']}",
           f"  IL  = {res['il']}",
           f"  ISS = {res['iss']}"]
    if "iss2" in res:
        out.append(f"  ISS2= {res['iss2']}")
    for name, val, desc in res["fields"]:
        out.append(f"    {name:<6}= {val!s:<6} {desc}")
    out.append(f"摘要：{res.get('summary', '')}")
    if "far" in res:
        far = res["far"]
        out.append(f"FAR  = {far['addr']}  → {far['desc']}")
        if far.get("hint"):
            out.append(f"       {far['hint']}")
    if res["hints"]:
        out.append("提示：")
        for h in res["hints"]:
            out.append(f"  - {h}")
    return "\n".join(out)


def _parse_int(s):
    s = s.strip().lower()
    if s.startswith("0x"):
        s = s[2:]
    return int(s, 16)


def main():
    ap = argparse.ArgumentParser(description="解码 ARM64 ESR_ELx 并对故障地址分类")
    ap.add_argument("esr", nargs="?", help="ESR 值（十六进制，可带 0x，可带前导 0）")
    ap.add_argument("--far", help="故障地址（FAR 或日志中的 virtual address）")
    ap.add_argument("--addr", help="只做地址分类")
    ap.add_argument("--bits", type=int,
                    help="32/64 为机器字长；也可直接给实际 VA 位数（39/48/52 等，等价于 --va-bits）")
    ap.add_argument("--va-bits", type=int,
                    help="ARM64 的实际 VA_BITS（如 39/48/52）；缺省时无法判定用户/内核的地址标 unknown")
    ap.add_argument("--arch", choices=("arm64", "arm32", "x86", "riscv"),
                    help="日志架构（配合 --addr 使用；x86/riscv 可沿用 48-bit 规则）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    a = ap.parse_args()

    try:
        if a.addr:
            res = classify_address(_parse_int(a.addr), a.bits, va_bits=a.va_bits, arch=a.arch)
            if a.json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(f"{res['addr']} → {res['desc']}")
                if res.get("hint"):
                    print(f"  {res['hint']}")
            return 0
        if not a.esr:
            ap.print_help()
            return 1
        far = _parse_int(a.far) if a.far else None
        res = decode_esr(_parse_int(a.esr), far, va_bits=a.va_bits)
    except ValueError as e:
        print(f"参数不是合法的十六进制数：{e}", file=sys.stderr)
        return 1

    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(format_text(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
