#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# symbolize.sh —— 把内核日志中的 "函数+偏移/大小 [模块]" 解析为源码文件和行号
#
# 用法:
#   symbolize.sh -e VMLINUX [-m MODDIR] [-k KDIR] [-c CROSS_COMPILE] [-F] [LOG]
#
#   -e VMLINUX   带调试信息的 vmlinux（必需）
#   -m MODDIR    外部模块 .ko 所在目录（递归查找）
#   -k KDIR      内核源码目录（用于 decode_stacktrace.sh / faddr2line）
#   -c PREFIX    交叉工具链前缀，如 aarch64-linux-gnu-（缺省读取环境变量 CROSS_COMPILE）
#   -F           不使用 decode_stacktrace.sh，强制逐帧解析
#   LOG          日志文件，缺省从标准输入读取
#
# 策略:
#   1. 优先调用内核自带的 scripts/decode_stacktrace.sh（结果最准确，支持内联函数展开）
#   2. 失败或不可用时，逐帧解析：faddr2line > gdb > addr2line
#      除 PC 外，调用栈中的帧都是返回地址，解析时使用 "偏移 - 1"

set -uo pipefail

VMLINUX=""; MODDIR=""; KDIR=""; CROSS="${CROSS_COMPILE:-}"; FORCE_FALLBACK=0
log() { echo "[symbolize] $*" >&2; }
die() { echo "[symbolize] 错误: $*" >&2; exit 1; }
usage() { awk 'NR>2 && /^#/{sub(/^# ?/,""); print; next} NR>2{exit}' "$0"; }

while getopts "e:m:k:c:Fh" opt; do
    case "$opt" in
        e) VMLINUX="$OPTARG" ;;
        m) MODDIR="$OPTARG" ;;
        k) KDIR="$OPTARG" ;;
        c) CROSS="$OPTARG" ;;
        F) FORCE_FALLBACK=1 ;;
        h) usage; exit 0 ;;
        *) usage; exit 1 ;;
    esac
done
shift $((OPTIND - 1))
LOG="${1:--}"

[[ -n "$VMLINUX" ]] || { usage; die "必须用 -e 指定 vmlinux"; }
[[ -f "$VMLINUX" ]] || die "vmlinux 不存在: $VMLINUX"
[[ -z "$MODDIR" || -d "$MODDIR" ]] || die "模块目录不存在: $MODDIR"
[[ -z "$KDIR" || -d "$KDIR" ]] || die "内核源码目录不存在: $KDIR"

TMP="$(mktemp)"; trap 'rm -f "$TMP"' EXIT
if [[ "$LOG" == "-" ]]; then cat > "$TMP"; else cat "$LOG" > "$TMP" || die "无法读取 $LOG"; fi

if command -v file >/dev/null 2>&1; then
    file_desc="$(file -L "$VMLINUX" 2>/dev/null || true)"
    if [[ "$file_desc" != *"with debug_info"* ]]; then
        log "警告: $VMLINUX 似乎不含调试信息（需要 CONFIG_DEBUG_INFO），只能解析到函数级"
    fi
fi

export CROSS_COMPILE="$CROSS"

# ------------------------------------------------------------ 1. decode_stacktrace.sh
if [[ $FORCE_FALLBACK -eq 0 && -n "$KDIR" && -x "$KDIR/scripts/decode_stacktrace.sh" ]]; then
    log "使用 $KDIR/scripts/decode_stacktrace.sh"
    args=("$VMLINUX" "$KDIR")
    [[ -n "$MODDIR" ]] && args+=("$MODDIR")
    if "$KDIR/scripts/decode_stacktrace.sh" "${args[@]}" < "$TMP"; then
        exit 0
    fi
    log "decode_stacktrace.sh 执行失败，回退到逐帧解析"
fi

# ------------------------------------------------------------ 2. 逐帧解析
FADDR2LINE=""
[[ -n "$KDIR" && -x "$KDIR/scripts/faddr2line" ]] && FADDR2LINE="$KDIR/scripts/faddr2line"
GDB=""
for g in gdb-multiarch "${CROSS}gdb" gdb; do
    if command -v "$g" >/dev/null 2>&1; then GDB="$g"; break; fi
done
ADDR2LINE=""
for a in "${CROSS}addr2line" llvm-addr2line addr2line; do
    if command -v "$a" >/dev/null 2>&1; then ADDR2LINE="$a"; break; fi
done
NM=""
for n in "${CROSS}nm" llvm-nm nm; do
    if command -v "$n" >/dev/null 2>&1; then NM="$n"; break; fi
done
[[ -n "$FADDR2LINE$GDB$ADDR2LINE" ]] || die "faddr2line、gdb、addr2line 均不可用"
log "逐帧解析工具: ${FADDR2LINE:+faddr2line }${GDB:+$GDB }${ADDR2LINE:+$ADDR2LINE}"

declare -A MOD_CACHE=()
find_module() {
    local mod="$1" alt f
    [[ -n "$MODDIR" ]] || return 1
    if [[ -n "${MOD_CACHE[$mod]+x}" ]]; then
        [[ -n "${MOD_CACHE[$mod]}" ]] && { echo "${MOD_CACHE[$mod]}"; return 0; }
        return 1
    fi
    alt="${mod//_/-}"
    f="$(find "$MODDIR" -type f \( -name "${mod}.ko" -o -name "${alt}.ko" \) 2>/dev/null | head -n1)"
    MOD_CACHE[$mod]="$f"
    [[ -n "$f" ]] && { echo "$f"; return 0; }
    return 1
}

resolve() {
    # resolve OBJ FUNC OFFSET(十进制)
    local obj="$1" func="$2" off="$3" out="" base addr
    local hexoff; hexoff="$(printf '0x%x' "$off")"
    if [[ -n "$FADDR2LINE" ]]; then
        out="$("$FADDR2LINE" "$obj" "${func}+${hexoff}" 2>/dev/null | grep -v "^${func}+" | sed 's/^/ /' | tr '\n' ' ')"
    fi
    if [[ -z "${out// }" && -n "$GDB" ]]; then
        out="$("$GDB" -batch -ex "info line *(${func}+${off})" "$obj" 2>/dev/null | grep -m1 -E '^Line [0-9]+' \
               | sed -E 's/^Line ([0-9]+) of "([^"]+)".*/ \2:\1/')"
    fi
    if [[ -z "${out// }" && -n "$ADDR2LINE" && -n "$NM" ]]; then
        base="$("$NM" "$obj" 2>/dev/null | awk -v f="$func" '$3==f && ($2=="t"||$2=="T"){print $1; exit}')"
        if [[ -n "$base" ]]; then
            addr="$(printf '0x%x' $((16#$base + off)))"
            out=" $("$ADDR2LINE" -fip -e "$obj" "$addr" 2>/dev/null | tr '\n' ' ')"
        fi
    fi
    echo "$out"
}

FRAME_RX='([A-Za-z_][A-Za-z0-9_.$]*)\+0x([0-9a-f]+)/0x[0-9a-f]+( \[([A-Za-z0-9_-]+)\])?'
in_trace=0; first_in_trace=0
# 当前报告的架构与类型：只有 ARM64 Oops 的调用栈首帧才是 PC；x86/ARM32/RISC-V 的
# 首帧仍是返回地址，KASAN/WARN 的 trace 也不能免减一。
report_arch=""; report_is_oops=0

while IFS= read -r line || [[ -n "$line" ]]; do
    printf '%s\n' "$line"

    # 新报告头 / 报告结束：重置上下文（避免把上一条 Oops 的架构/类型带到下一条 WARN/KASAN）
    if [[ "$line" == *"------------[ cut here ]------------"* || "$line" == *"WARNING:"* \
          || "$line" == *"BUG:"* || "$line" == *"UBSAN:"* \
          || "$line" == *"Unable to handle kernel"* || "$line" == *"Internal error: Oops"* \
          || "$line" == *"kernel BUG at"* || "$line" == *"general protection fault"* \
          || "$line" == *"Kernel panic"* || "$line" == *"---[ end trace"* \
          || "$line" == *"INFO: task"* || "$line" == *"rcu: INFO"* ]]; then
        report_arch=""; report_is_oops=0; in_trace=0; first_in_trace=0
    fi
    if [[ "$line" == *"Internal error: Oops"* ]]; then
        report_is_oops=1
    fi

    # 识别本报告的架构（在遇到 Call trace 之前，pc/pstate/ESR 等行已经出现）
    if [[ "$line" == *"pstate:"* || "$line" == *"ESR = "* \
          || "$line" == *"RIP:"* || "$line" == *"PC is at"* || "$line" == *"psr:"* \
          || "$line" == *"epc :"* || "$line" == *"pc :"* ]]; then
        if [[ "$line" == *"RIP:"* ]]; then
            report_arch="x86"
        elif [[ "$line" == *"PC is at"* || "$line" == *"psr:"* ]]; then
            report_arch="arm32"
        elif [[ "$line" == *"epc :"* ]]; then
            report_arch="riscv"
        else
            report_arch="arm64"
        fi
    fi

    if [[ "$line" =~ (Call\ trace|Call\ Trace|Backtrace) ]]; then
        in_trace=1; first_in_trace=1; continue
    fi
    if [[ "$line" =~ (Code:|---\[\ ?end|Kernel\ panic) ]]; then
        in_trace=0
    fi

    [[ "$line" =~ $FRAME_RX ]] || continue
    func="${BASH_REMATCH[1]}"; off=$((16#${BASH_REMATCH[2]})); mod="${BASH_REMATCH[4]:-}"

    # 判断是否为 PC 帧：只有真正的 pc/PC is at/RIP/epc 行，或 ARM64 Oops 的调用栈首帧
    is_pc=0
    if [[ "$line" =~ (^|[^a-z])(pc\ :|PC\ is\ at|RIP:|epc\ :) ]]; then
        is_pc=1
    elif [[ $in_trace -eq 1 && $first_in_trace -eq 1 && "$report_arch" == "arm64" && $report_is_oops -eq 1 ]]; then
        is_pc=1
    fi
    [[ $in_trace -eq 1 ]] && first_in_trace=0
    # lr/LR is at 行不属于调用栈，但同样是返回地址
    if [[ $is_pc -eq 0 && $in_trace -eq 0 && ! "$line" =~ (lr\ :|LR\ is\ at|ra\ :) ]]; then
        continue   # 普通文本中的 func+off（如 WARNING 行）按 PC 处理可能不准，这里跳过
    fi
    [[ $is_pc -eq 0 && $off -gt 0 ]] && off=$((off - 1))

    if [[ -n "$mod" ]]; then
        obj="$(find_module "$mod")" || { printf '    → [%s] 未找到 %s.ko（用 -m 指定模块目录）\n' "$mod" "$mod"; continue; }
    else
        obj="$VMLINUX"
    fi
    res="$(resolve "$obj" "$func" "$off")"
    if [[ -n "${res// }" ]]; then
        printf '    →%s\n' "$res"
    else
        printf '    → 无法解析（符号不存在或缺少调试信息）\n'
    fi
done < "$TMP"
