#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# detect_env.sh —— 探测嵌入式 Linux 项目环境，输出 .embedded-kit.yaml 格式的 YAML
#
# 用法:
#   detect_env.sh [选项]
#
#   -k, --kernel DIR      内核源码目录（缺省自动查找）
#   -b, --build-dir DIR   内核 O= 构建目录（含 .config/vmlinux，缺省同源码目录）
#   -p, --project DIR     项目根目录（缺省为 git 顶层目录或当前目录）
#   -o, --output FILE     输出到指定文件（缺省输出到 stdout）
#   -w, --write           写入 <项目根>/.embedded-kit.yaml
#   -f, --force           与 -w/-o 合用，覆盖已存在的文件
#   -t, --target          在开发板上运行：从 /proc、/sys 读取运行时信息
#   -h, --help            显示帮助

set -uo pipefail

KDIR=""; BDIR=""; PROJECT_ROOT=""; OUT=""
WRITE=0; FORCE=0; MODE="host"
CONFIG_FILE=""; TMP_CONFIG=""
KVER=""; ARCH="unknown"; VMLINUX=""; CROSS=""; CC_TEXT=""; LLVM="false"
BUILD_SYS="custom"; DT_MODEL=""; DT_COMPAT=""; SOC=""

log()   { echo "[detect_env] $*" >&2; }
die()   { echo "[detect_env] 错误: $*" >&2; exit 1; }
usage() { awk 'NR>2 && /^#/{sub(/^# ?/,""); print; next} NR>2{exit}' "$0"; }

cleanup() { if [[ -n "$TMP_CONFIG" && -f "$TMP_CONFIG" ]]; then rm -f "$TMP_CONFIG"; fi; }
trap cleanup EXIT

# ---------------------------------------------------------------- 参数解析
need_arg() { [[ $# -ge 2 && -n "$2" ]] || die "$1 需要参数"; }
while [[ $# -gt 0 ]]; do
    case "$1" in
        -k|--kernel)    need_arg "$@"; KDIR="$2"; shift 2 ;;
        -b|--build-dir) need_arg "$@"; BDIR="$2"; shift 2 ;;
        -p|--project)   need_arg "$@"; PROJECT_ROOT="$2"; shift 2 ;;
        -o|--output)    need_arg "$@"; OUT="$2"; shift 2 ;;
        -w|--write)     WRITE=1; shift ;;
        -f|--force)     FORCE=1; shift ;;
        -t|--target)    MODE="target"; shift ;;
        -h|--help)      usage; exit 0 ;;
        *)              usage; die "未知参数: $1" ;;
    esac
done

# ---------------------------------------------------------------- 工具函数
yaml_str() {
    # 输出带双引号的 YAML 字符串，转义 \ 和 "
    local s
    s=$(printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g')
    printf '"%s"' "$s"
}

yaml_str_or_null() {
    if [[ -n "$1" ]]; then yaml_str "$1"; else printf 'null'; fi
}

native_path() {
    # Git Bash/MSYS 的 /d/... 只对 bash 工具有效；写入 YAML 给原生 Python/Claude 用时转成 D:\...
    local p="${1:-}"
    if [[ -n "$p" ]] && command -v cygpath >/dev/null 2>&1; then
        cygpath -w "$p" 2>/dev/null || printf '%s' "$p"
    else
        printf '%s' "$p"
    fi
}

is_kernel_tree() {
    local d="$1"
    [[ -f "$d/Makefile" && -f "$d/Kconfig" && -d "$d/arch" ]] \
        && grep -qE '^VERSION *=' "$d/Makefile"
}

find_kernel_tree() {
    local start="$1" d c
    d="$start"
    while [[ -n "$d" && "$d" != "/" ]]; do
        if is_kernel_tree "$d"; then echo "$d"; return 0; fi
        d="$(dirname "$d")"
    done
    # 常见的子目录布局：独立 kernel 目录 / Buildroot / Yocto
    for c in "$start"/kernel "$start"/linux "$start"/linux-* \
             "$start"/output/build/linux-* \
             "$start"/build/tmp/work-shared/*/kernel-source; do
        if [[ -d "$c" ]] && is_kernel_tree "$c"; then echo "$c"; return 0; fi
    done
    return 1
}

kver_from_makefile() {
    local mk="$1/Makefile" v p s e
    v=$(awk -F' *= *' '/^VERSION *=/      {print $2; exit}' "$mk")
    p=$(awk -F' *= *' '/^PATCHLEVEL *=/   {print $2; exit}' "$mk")
    s=$(awk -F' *= *' '/^SUBLEVEL *=/     {print $2; exit}' "$mk")
    e=$(awk -F' *= *' '/^EXTRAVERSION *=/ {print $2; exit}' "$mk")
    echo "${v}.${p}.${s:-0}${e}"
}

cfg() {
    # cfg NAME -> 输出 CONFIG_NAME 的值（y/m/字符串），未设置则为空
    [[ -n "$CONFIG_FILE" && -f "$CONFIG_FILE" ]] || return 0
    local line
    line=$(grep -E "^CONFIG_$1=" "$CONFIG_FILE" 2>/dev/null | head -n1)
    [[ -n "$line" ]] || return 0
    line="${line#*=}"
    line="${line#\"}"; line="${line%\"}"
    echo "$line"
}

arch_from_config() {
    if   [[ "$(cfg ARM64)"  == y ]]; then echo arm64
    elif [[ "$(cfg ARM)"    == y ]]; then echo arm
    elif [[ "$(cfg RISCV)"  == y ]]; then echo riscv
    elif [[ "$(cfg X86_64)" == y ]]; then echo x86_64
    elif [[ "$(cfg X86)"    == y ]]; then echo x86
    elif [[ "$(cfg MIPS)"   == y ]]; then echo mips
    elif [[ "$(cfg PPC)"    == y ]]; then echo powerpc
    else echo unknown; fi
}

arch_from_uname() {
    case "$(uname -m)" in
        aarch64|arm64)        echo arm64 ;;
        arm*)                 echo arm ;;
        riscv64|riscv32)      echo riscv ;;
        x86_64)               echo x86_64 ;;
        i?86)                 echo x86 ;;
        mips*)                echo mips ;;
        ppc*|powerpc*)        echo powerpc ;;
        *)                    echo unknown ;;
    esac
}

detect_platforms() {
    # 输出已启用的 SoC 平台符号（如 ARCH_ROCKCHIP），每行一个
    [[ -n "$CONFIG_FILE" && -f "$CONFIG_FILE" ]] || return 0
    local enabled defs=""
    enabled=$(grep -oE '^CONFIG_ARCH_[A-Z0-9_]+=y' "$CONFIG_FILE" | sed 's/^CONFIG_//; s/=y$//' | sort -u)
    [[ -n "$enabled" ]] || return 0
    if [[ -n "$KDIR" && "$ARCH" != unknown ]]; then
        defs=$(cat "$KDIR/arch/$ARCH/Kconfig.platforms" \
                   "$KDIR/arch/$ARCH/Kconfig.socs" \
                   "$KDIR"/arch/"$ARCH"/mach-*/Kconfig 2>/dev/null \
               | grep -oE '^[[:space:]]*(menu)?config[[:space:]]+ARCH_[A-Z0-9_]+' \
               | awk '{print $2}' | sort -u)
    fi
    if [[ -n "$defs" ]]; then
        comm -12 <(echo "$enabled") <(echo "$defs")
    else
        # 没有源码时，用启发式规则过滤通用 ARCH_* 符号
        echo "$enabled" | grep -vE '^ARCH_(HAS|SUPPORTS|WANT|WANTS|USE|ENABLE|SELECT|MMAP|INLINE|KEEP|PROC|SUSPEND|HIBERNATION|HIBERNATE|SPARSEMEM|FLATMEM|SPLIT|MHP|DMA|CORRECT|STACKWALK|MIGHT|NO|BINFMT|DEFCONFIG|MULTI|MULTIPLATFORM|FORCE|SUPPORT|CLOCKSOURCE|MEMORY|NR|UNIFORM|OPTIONAL|PFN|SPARSE|DEFAULT|WANT|EPHEMERAL|CPU|STRICT|HAVE|IRQ|SELECTS|CORRECT)_' \
            | grep -vE '^ARCH_(MULTI_V[0-9]+|MULTIPLATFORM)$' || true
    fi
}

detect_cross() {
    if [[ -n "${CROSS_COMPILE:-}" ]]; then echo "$CROSS_COMPILE"; return 0; fi
    local cands="" c g
    case "$ARCH" in
        arm64) cands="aarch64-linux-gnu- aarch64-none-linux-gnu- aarch64-buildroot-linux-gnu- aarch64-poky-linux- aarch64-linux-" ;;
        arm)   cands="arm-linux-gnueabihf- arm-none-linux-gnueabihf- arm-buildroot-linux-gnueabihf- arm-linux-gnueabi- arm-poky-linux-gnueabi-" ;;
        riscv) cands="riscv64-linux-gnu- riscv64-unknown-linux-gnu- riscv64-buildroot-linux-gnu-" ;;
        mips)  cands="mipsel-linux-gnu- mips-linux-gnu- mipsel-buildroot-linux-gnu-" ;;
        *)     cands="" ;;
    esac
    for c in $cands; do
        if command -v "${c}gcc" >/dev/null 2>&1; then echo "$c"; return 0; fi
    done
    # Buildroot 的 host 工具链
    for g in "$PROJECT_ROOT"/output/host/bin/*-linux-*-gcc; do
        if [[ -x "$g" ]]; then echo "${g%gcc}"; return 0; fi
    done
    # 从 .config 的 CC_VERSION_TEXT 推断前缀，例如 "aarch64-linux-gnu-gcc (...)"
    if [[ -n "$CC_TEXT" ]]; then
        local first="${CC_TEXT%% *}"
        if [[ "$first" == *-gcc ]]; then echo "${first%gcc}"; return 0; fi
    fi
    echo ""
}

detect_build_system() {
    local r="$1"
    if [[ -f "$r/Config.in" && -d "$r/package" ]] && grep -q 'BR2_' "$r/Config.in" 2>/dev/null; then
        echo buildroot
    elif [[ -f "$r/oe-init-build-env" || -f "$r/poky/oe-init-build-env" \
            || -f "$r/conf/local.conf" || -f "$r/build/conf/local.conf" ]]; then
        echo yocto
    elif [[ -f "$r/feeds.conf.default" && -d "$r/target/linux" ]]; then
        echo openwrt
    elif [[ -f "$r/build/envsetup.sh" && -d "$r/device" ]]; then
        echo android
    else
        echo custom
    fi
}

tool_path() {
    # tool_path NAME... -> 输出第一个可用命令的路径
    local t
    for t in "$@"; do
        if command -v "$t" >/dev/null 2>&1; then command -v "$t"; return 0; fi
    done
    echo ""
}

emit_kv_path() {
    # emit_kv_path INDENT KEY VALUE
    printf '%s%s: %s\n' "$1" "$2" "$(yaml_str_or_null "$3")"
}

# ---------------------------------------------------------------- 主流程
if [[ -z "$PROJECT_ROOT" ]]; then
    PROJECT_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
fi
PROJECT_ROOT="$(cd "$PROJECT_ROOT" 2>/dev/null && pwd)" || die "项目目录不存在"

if [[ "$MODE" == "host" ]]; then
    if [[ -z "$KDIR" ]]; then
        KDIR="$(find_kernel_tree "$PWD" || find_kernel_tree "$PROJECT_ROOT" || true)"
    fi
    if [[ -n "$KDIR" ]]; then
        is_kernel_tree "$KDIR" || die "$KDIR 不是内核源码目录"
        KDIR="$(cd "$KDIR" && pwd)"
        log "内核源码: $KDIR"
    else
        log "未找到内核源码目录，可用 -k 指定"
    fi
    [[ -z "$BDIR" ]] && BDIR="$KDIR"
    if [[ -n "$BDIR" ]]; then
        BDIR="$(cd "$BDIR" 2>/dev/null && pwd)" || die "构建目录不存在: $BDIR"
        [[ -f "$BDIR/.config" ]] && CONFIG_FILE="$BDIR/.config"
        [[ -f "$BDIR/vmlinux" ]] && VMLINUX="$BDIR/vmlinux"
    fi
    # 优先使用 kernel.release（包含 LOCALVERSION），其次用 Makefile 中的版本
    if [[ -n "$BDIR" && -f "$BDIR/include/config/kernel.release" ]]; then
        KVER="$(tr -d '\r\n' < "$BDIR/include/config/kernel.release")"
    elif [[ -n "$KDIR" ]]; then
        KVER="$(kver_from_makefile "$KDIR")"
    fi
    ARCH="$(arch_from_config)"
else
    KVER="$(uname -r)"
    ARCH="$(arch_from_uname)"
    if [[ -r /proc/config.gz ]]; then
        TMP_CONFIG="$(mktemp)"
        zcat /proc/config.gz > "$TMP_CONFIG" 2>/dev/null && CONFIG_FILE="$TMP_CONFIG"
    elif [[ -r "/boot/config-$KVER" ]]; then
        CONFIG_FILE="/boot/config-$KVER"
    fi
    if [[ -r /proc/device-tree/model ]]; then
        DT_MODEL="$(tr -d '\0' < /proc/device-tree/model)"
    fi
    if [[ -r /proc/device-tree/compatible ]]; then
        DT_COMPAT="$(tr '\0' ' ' < /proc/device-tree/compatible | sed 's/ *$//')"
        # 通常最后一项是 SoC 的 compatible，如 "rockchip,rk3588"
        SOC="$(echo "$DT_COMPAT" | awk '{print $NF}' | cut -d, -f2)"
    fi
fi

CC_TEXT="$(cfg CC_VERSION_TEXT)"
[[ "$(cfg CC_IS_CLANG)" == y ]] && LLVM="true"
[[ "$MODE" == "host" ]] && CROSS="$(detect_cross)"
BUILD_SYS="$(detect_build_system "$PROJECT_ROOT")"

RT="false"
[[ "$(cfg PREEMPT_RT)" == y || "$(cfg PREEMPT_RT_FULL)" == y ]] && RT="true"

VMLINUX_DEBUG="unknown"
if [[ -n "$VMLINUX" ]] && command -v file >/dev/null 2>&1; then
    file_desc="$(file -L "$VMLINUX" 2>/dev/null || true)"
    if [[ "$file_desc" == *"with debug_info"* ]]; then VMLINUX_DEBUG="true"; else VMLINUX_DEBUG="false"; fi
fi

PLATFORMS="$(detect_platforms)"
if [[ -z "$SOC" ]]; then
    # 只有一个平台时，以小写厂商系列作为提示值；具体型号需人工填写
    if [[ -n "$PLATFORMS" && "$(echo "$PLATFORMS" | wc -l)" -eq 1 ]]; then
        SOC="$(echo "${PLATFORMS#ARCH_}" | tr 'A-Z' 'a-z')"
    fi
fi

GDB="$(tool_path gdb-multiarch "${CROSS}gdb" gdb)"
CHECKPATCH=""; DECODE_ST=""
if [[ -n "$KDIR" ]]; then
    [[ -x "$KDIR/scripts/checkpatch.pl" ]]       && CHECKPATCH="$KDIR/scripts/checkpatch.pl"
    [[ -x "$KDIR/scripts/decode_stacktrace.sh" ]] && DECODE_ST="$KDIR/scripts/decode_stacktrace.sh"
fi
SPARSE="$(tool_path sparse)";  SMATCH="$(tool_path smatch)"
SPATCH="$(tool_path spatch)";  PAHOLE="$(tool_path pahole)"
CRASH="$(tool_path crash)";    DTC="$(tool_path dtc)"
DTVAL="$(tool_path dt-validate)"; PERF="$(tool_path perf)"
TRACECMD="$(tool_path trace-cmd)"; BPFTRACE="$(tool_path bpftrace)"
ADDR2LINE="$(tool_path "${CROSS}addr2line" llvm-addr2line addr2line)"

STATIC_TOOLS=()
[[ -n "$CHECKPATCH" ]] && STATIC_TOOLS+=("checkpatch")
[[ -n "$SPARSE" ]]     && STATIC_TOOLS+=("sparse")
[[ -n "$SMATCH" ]]     && STATIC_TOOLS+=("smatch")
[[ -n "$SPATCH" ]]     && STATIC_TOOLS+=("coccinelle")

emit_yaml() {
    local kit_root
    kit_root="${EL_KIT_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}"

    echo "# 由 detect_env.sh 于 $(date '+%Y-%m-%d %H:%M:%S') 生成（模式: $MODE）"
    echo "# 请人工核对 soc / board 字段，并补充 board_access 等信息"
    echo
    emit_kv_path "" kit_root "$(native_path "$kit_root")"
    echo
    echo "project:"
    emit_kv_path "  " name "$(basename "$PROJECT_ROOT")"
    echo "  arch: $ARCH"
    emit_kv_path "  " soc "$SOC"
    emit_kv_path "  " board "$DT_MODEL"
    echo "  kernel:"
    emit_kv_path "    " version "$KVER"
    emit_kv_path "    " source_path "$(native_path "$KDIR")"
    emit_kv_path "    " build_path "$(native_path "$BDIR")"
    emit_kv_path "    " vmlinux "$(native_path "$VMLINUX")"
    if [[ "$MODE" == "host" ]]; then
        emit_kv_path "    " config "$(native_path "$CONFIG_FILE")"
    else
        emit_kv_path "    " config "/proc/config.gz"
    fi
    echo "    modules_path: null"
    echo "    vendor_tree: null          # 原厂 BSP 内核请设为 true"
    echo "  toolchain:"
    emit_kv_path "    " cross_compile "$CROSS"
    echo "    llvm: $LLVM"
    emit_kv_path "    " cc_version "$CC_TEXT"
    echo "  build_system: $BUILD_SYS"
    echo "  rt_patch: $RT"
    echo
    echo "review:"
    echo "  style: upstream"
    echo "  extra_rules: shared/coding-style.md"
    if [[ ${#STATIC_TOOLS[@]} -gt 0 ]]; then
        echo "  static_tools: [$(IFS=,; echo "${STATIC_TOOLS[*]}" | sed 's/,/, /g')]"
    else
        echo "  static_tools: []"
    fi
    echo
    echo "output:"
    echo "  language: zh-CN"
    echo "  detail_level: detailed"
    echo
    echo "# ---------- 以下为探测信息，供技能参考，一般无需手工修改 ----------"
    echo "detected:"
    echo "  mode: $MODE"
    echo "  vmlinux_has_debug_info: $VMLINUX_DEBUG"
    if [[ -n "$DT_COMPAT" ]]; then emit_kv_path "  " dt_compatible "$DT_COMPAT"; fi
    if [[ -n "$PLATFORMS" ]]; then
        echo "  platforms:"
        while IFS= read -r p; do echo "    - $p"; done <<< "$PLATFORMS"
    else
        echo "  platforms: []"
    fi
    echo "  debug_configs:"
    local c v
    for c in DEBUG_INFO KALLSYMS_ALL KASAN KFENCE LOCKDEP PROVE_LOCKING DEBUG_ATOMIC_SLEEP \
             DEBUG_SPINLOCK DETECT_HUNG_TASK SOFTLOCKUP_DETECTOR HARDLOCKUP_DETECTOR \
             FTRACE FUNCTION_TRACER FUNCTION_GRAPH_TRACER DYNAMIC_DEBUG DEBUG_FS \
             PSTORE_RAM MAGIC_SYSRQ KGDB PREEMPT PREEMPT_RT DEBUG_OBJECTS \
             PAGE_POISONING SLUB_DEBUG; do
        v="$(cfg "$c")"
        echo "    $c: ${v:-n}"
    done
    echo "  tools:"
    emit_kv_path "    " checkpatch "$(native_path "$CHECKPATCH")"
    emit_kv_path "    " decode_stacktrace "$(native_path "$DECODE_ST")"
    emit_kv_path "    " sparse "$(native_path "$SPARSE")"
    emit_kv_path "    " smatch "$(native_path "$SMATCH")"
    emit_kv_path "    " spatch "$(native_path "$SPATCH")"
    emit_kv_path "    " gdb "$(native_path "$GDB")"
    emit_kv_path "    " addr2line "$(native_path "$ADDR2LINE")"
    emit_kv_path "    " pahole "$(native_path "$PAHOLE")"
    emit_kv_path "    " crash "$(native_path "$CRASH")"
    emit_kv_path "    " dtc "$(native_path "$DTC")"
    emit_kv_path "    " dt_validate "$(native_path "$DTVAL")"
    emit_kv_path "    " perf "$(native_path "$PERF")"
    emit_kv_path "    " trace_cmd "$(native_path "$TRACECMD")"
    emit_kv_path "    " bpftrace "$(native_path "$BPFTRACE")"
}

# ---------------------------------------------------------------- 输出
if [[ $WRITE -eq 1 && -z "$OUT" ]]; then
    OUT="$PROJECT_ROOT/.embedded-kit.yaml"
fi

if [[ -n "$OUT" ]]; then
    if [[ -e "$OUT" && $FORCE -ne 1 ]]; then
        die "$OUT 已存在，如需覆盖请加 -f"
    fi
    emit_yaml > "$OUT" || die "写入 $OUT 失败"
    log "已写入: $OUT"
else
    emit_yaml
fi

# 摘要提示（输出到 stderr，不污染 YAML）
log "摘要: arch=$ARCH kernel=${KVER:-未知} cross=${CROSS:-未知} build=$BUILD_SYS vmlinux_debug=$VMLINUX_DEBUG"
[[ -z "$SOC" ]] && log "提示: 未能确定 SoC，请手动填写 project.soc"
exit 0
