#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# run_static_checks.sh —— 代码审查用静态检查（patch 级快查，产出机器可读门禁证据）
#
# 用法:
#   run_static_checks.sh [-k KDIR] (-p PATCH | -f FILE... | -d MODDIR)
#                        [-a ARCH] [-c CROSS_COMPILE] [-s] [-o OUTDIR] [-B BASELINE.json]
#
#   -k KDIR        内核源码目录（提供 checkpatch.pl；sparse/smatch 需要）
#   -p PATCH       审查对象：git format-patch / diff 文件（checkpatch 按补丁检查）
#   -f FILE        审查对象：源文件（可重复；checkpatch -f 按文件检查）
#   -d MODDIR      审查对象：out-of-tree 模块目录（checkpatch 全部 .c/.h）
#   -a ARCH        目标架构（sparse/smatch 用，缺省读环境变量 ARCH）
#   -c PREFIX      交叉工具链前缀（缺省读环境变量 CROSS_COMPILE）
#   -s             跳过需要编译的检查（sparse、smatch）；只用于快速迭代，跳过项会使
#                  门禁证据不完整，quality_gate.py 将阻断
#   -o OUTDIR      日志输出目录（缺省临时目录）
#   -B BASELINE.json 上一次的 check-result.json；区分本次新增(new)与存量(existing)
#
# 检查项:
#   1. checkpatch --strict（三种输入模式均可运行；非 0 退出码一律判失败）
#   2. sparse C=2（仅 -k + -d，会触发编译）
#   3. smatch（仅 -k + -d，未指定 -s 且已安装）
#
# 本脚本不运行 W=1 编译与 binding 校验，因此 check-result 的 coverage.compile=false；
# 完整门禁证据请用 elinux-driver-dev 的 check_driver.sh（W=1 编译 + 全部检查）生成，
# 或把本脚本的 check-result.json 与 check_driver 的结果一起传给 quality_gate.py --check-report。
# 退出码: 0 证据完整且无新增 error/warning；1 新增问题/检查失败/必需检查未运行；
#         2 参数/环境错误或证据文件生成失败

set -uo pipefail

KDIR=""; PATCH=""; MODDIR=""; ARCH_="${ARCH:-}"; CROSS="${CROSS_COMPILE:-}"
FILES=(); SKIP_SLOW=0; OUTDIR=""; BASELINE=""
log() { echo "[review-check] $*" >&2; }
die() { echo "[review-check] 错误: $*" >&2; exit 2; }
usage() { awk 'NR>2 && /^#/{sub(/^# ?/,""); print; next} NR>2{exit}' "$0"; }

while getopts "k:p:f:d:a:c:so:hB:" opt; do
    case "$opt" in
        k) KDIR="$OPTARG" ;;
        p) PATCH="$OPTARG" ;;
        f) FILES+=("$OPTARG") ;;
        d) MODDIR="$OPTARG" ;;
        a) ARCH_="$OPTARG" ;;
        c) CROSS="$OPTARG" ;;
        s) SKIP_SLOW=1 ;;
        o) OUTDIR="$OPTARG" ;;
        B) BASELINE="$OPTARG" ;;
        h) usage; exit 0 ;;
        *) usage; exit 2 ;;
    esac
done

mode_count=0
[[ -n "$PATCH" ]] && mode_count=$((mode_count + 1))
[[ ${#FILES[@]} -gt 0 ]] && mode_count=$((mode_count + 1))
[[ -n "$MODDIR" ]] && mode_count=$((mode_count + 1))
[[ $mode_count -eq 1 ]] || { usage; die "-p / -f / -d 必须且只能指定一种"; }

if [[ -n "$KDIR" ]]; then
    [[ -d "$KDIR" ]] || die "内核目录不存在: $KDIR"
    KDIR="$(cd "$KDIR" && pwd)"
fi
if [[ -n "$PATCH" ]]; then
    [[ -f "$PATCH" ]] || die "补丁文件不存在: $PATCH"
    PATCH="$(cd "$(dirname "$PATCH")" && pwd)/$(basename "$PATCH")"
fi
if [[ -n "$MODDIR" ]]; then
    [[ -d "$MODDIR" ]] || die "模块目录不存在: $MODDIR"
    MODDIR="$(cd "$MODDIR" && pwd)"
fi
if [[ ${#FILES[@]} -gt 0 ]]; then
    for f in "${FILES[@]}"; do
        [[ -n "$f" && -f "$f" ]] || die "源文件不存在: $f"
    done
fi
# 转绝对路径：checkpatch 会 cd 到内核目录执行
for i in "${!FILES[@]}"; do
    FILES[$i]="$(cd "$(dirname "${FILES[$i]}")" && pwd)/$(basename "${FILES[$i]}")"
done
if [[ -n "$BASELINE" ]]; then
    [[ -f "$BASELINE" ]] || die "baseline 文件不存在: $BASELINE"
fi

OUTDIR="${OUTDIR:-$(mktemp -d /tmp/review_check.XXXXXX)}"
mkdir -p "$OUTDIR" || die "无法创建日志目录 $OUTDIR"
MANIFEST="$OUTDIR/check_result.manifest.tsv"
RESULT_JSON="$OUTDIR/check-result.json"
: > "$MANIFEST" || die "无法写入检查清单 $MANIFEST"

declare -a RESULTS=()
record() {
    RESULTS+=("$(printf '%-18s %-6s %s' "$1" "$2" "$3")")
}

# ------------------------------------------------------------ 机器可读检查清单
# 每行: name<TAB>category<TAB>exit_code<TAB>log_path<TAB>required<TAB>note<TAB>command
clean_field() { printf '%s' "${1:-}" | tr '\t\r\n' '   '; }
# Git Bash/MSYS 下把 /c/... 转成 Windows 原生路径写进清单（原生 Python 读清单时不做
# 命令行路径转换）；非 MSYS 环境原样返回。
mf_path() {
    [[ -n "${1:-}" ]] || return 0
    if command -v cygpath >/dev/null 2>&1; then
        cygpath -w "$1" 2>/dev/null || printf '%s' "$1"
    else
        printf '%s' "$1"
    fi
}
add_tool() {  # add_tool name category exit_code log_path required note command
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
        "$(clean_field "$1")" "$(clean_field "$2")" "$(clean_field "$3")" \
        "$(clean_field "$(mf_path "$4")")" "$(clean_field "$5")" "$(clean_field "$6")" \
        "$(clean_field "${7:-}")" >> "$MANIFEST"
}

# 预期告警过滤器（团队约定：oem 前缀未登记 / -gpio 单数 deprecated），套件完整部署时可用
FILTER=""
for cand in "${EL_KIT_ROOT:+$EL_KIT_ROOT/shared/scripts/filter_expected.py}"             "$(cd "$(dirname "$0")/../../../shared/scripts" 2>/dev/null && pwd)/filter_expected.py"; do
    [[ -n "$cand" && -f "$cand" ]] && { FILTER="$cand"; break; }
done
PYBIN=""
for _py in python3 python; do
    if command -v "$_py" >/dev/null 2>&1 && "$_py" -c "import sys" >/dev/null 2>&1; then PYBIN="$_py"; break; fi
done
RESULT_HELPER=""
for cand in "${EL_KIT_ROOT:+$EL_KIT_ROOT/shared/scripts/check_result.py}" \
            "$(cd "$(dirname "$0")/../../../shared/scripts" 2>/dev/null && pwd)/check_result.py"; do
    [[ -n "$cand" && -f "$cand" ]] && { RESULT_HELPER="$cand"; break; }
done
expected_counts() {
    [[ -n "$FILTER" && -n "$PYBIN" && -f "$1" ]] || return 0
    "$PYBIN" "$FILTER" --log "$1" --count 2>/dev/null || true
}
ec() { local k="$1" s="${2:-}"; [[ -n "$s" ]] && awk -v k="$k" '{for(i=1;i<=NF;i++){split($i,a,"="); if(a[1]==k) print a[2]}}' <<<"$s"; }

# ------------------------------------------------------------ 1. checkpatch
CP=""
if [[ -n "$KDIR" && -f "$KDIR/scripts/checkpatch.pl" ]]; then
    CP="$KDIR/scripts/checkpatch.pl"
elif command -v checkpatch.pl >/dev/null 2>&1; then
    CP="$(command -v checkpatch.pl)"
fi

if [[ -n "$CP" ]]; then
    log "checkpatch ..."
    cp_args=(--strict --show-types --terse)
    if [[ -n "$PATCH" ]]; then
        # 补丁模式：有内核目录时按 in-tree 上下文检查
        [[ -z "$KDIR" ]] && cp_args+=(--no-tree)
        cp_cmd="perl $CP ${cp_args[*]} $PATCH"
        ( cd "${KDIR:-.}" && perl "$CP" "${cp_args[@]}" "$PATCH" ) \
            > "$OUTDIR/checkpatch.log" 2>&1
        cp_rc=$?
    else
        # 文件模式
        if [[ -n "$MODDIR" ]]; then
            mapfile -t SRCS < <(find "$MODDIR" -maxdepth 2 -type f \
                                \( -name '*.c' -o -name '*.h' \) ! -name '*.mod.c' | sort)
            [[ ${#SRCS[@]} -gt 0 ]] || die "在 $MODDIR 中没有找到 .c/.h 文件"
        else
            SRCS=("${FILES[@]}")
        fi
        cp_args+=(-f)
        [[ -z "$KDIR" || -n "$MODDIR" ]] && cp_args+=(--no-tree)
        cp_cmd="perl $CP ${cp_args[*]} ${SRCS[*]}"
        ( cd "${KDIR:-.}" && perl "$CP" "${cp_args[@]}" "${SRCS[@]}" ) \
            > "$OUTDIR/checkpatch.log" 2>&1
        cp_rc=$?
    fi
    add_tool checkpatch static "$cp_rc" "$OUTDIR/checkpatch.log" 1 "" "$cp_cmd"
    n_err=$(grep -c ': ERROR:' "$OUTDIR/checkpatch.log" || true)
    n_warn=$(grep -c ': WARNING:' "$OUTDIR/checkpatch.log" || true)
    n_chk=$(grep -c ': CHECK:' "$OUTDIR/checkpatch.log" || true)
    ecs="$(expected_counts "$OUTDIR/checkpatch.log")"
    n_exp=$(( $(ec vendor "$ecs" || echo 0) + $(ec gpio "$ecs" || echo 0) ))
    n_warn_real=$(( n_warn - n_exp )); (( n_warn_real < 0 )) && n_warn_real=0
    if [[ ! -s "$OUTDIR/checkpatch.log" ]]; then
        record checkpatch FAIL "无输出，工具执行失败（见 checkpatch.log）"
    elif [[ $cp_rc -ne 0 ]]; then
        record checkpatch FAIL "checkpatch 退出码 $cp_rc（ERROR=$n_err WARNING=$n_warn_real CHECK=$n_chk）"
    elif [[ "$n_err" -gt 0 ]]; then
        record checkpatch FAIL "ERROR=$n_err WARNING=$n_warn_real CHECK=$n_chk（预期告警 $n_exp 条已扣除）"
    elif [[ "$n_warn_real" -gt 0 || "$n_chk" -gt 0 ]]; then
        record checkpatch WARN "WARNING=$n_warn_real CHECK=$n_chk（新增项，门禁红线；预期告警 $n_exp 条已扣除）"
    elif [[ "$n_exp" -gt 0 ]]; then
        record checkpatch PASS "预期告警 $n_exp 条（团队约定导致，可忽略）"
    else
        record checkpatch PASS ""
    fi
else
    record checkpatch SKIP "未找到 checkpatch.pl（用 -k 指定内核目录）"
    add_tool checkpatch static "-" "" 1 "未找到 checkpatch.pl，未运行 checkpatch" ""
fi

# ------------------------------------------------------------ 2/3. sparse / smatch
MAKE_ARGS=()
if [[ -n "$KDIR" ]]; then
    MAKE_ARGS=(-C "$KDIR")
    [[ -n "$ARCH_" ]] && MAKE_ARGS+=("ARCH=$ARCH_")
    [[ -n "$CROSS" ]] && MAKE_ARGS+=("CROSS_COMPILE=$CROSS")
fi
JOBS="-j$(nproc 2>/dev/null || echo 4)"
count_warnings() { grep -cE '(warning|error):' "$1" 2>/dev/null || true; }

if [[ -n "$KDIR" && -n "$MODDIR" && $SKIP_SLOW -eq 0 ]]; then
    if command -v sparse >/dev/null 2>&1; then
        log "sparse（含编译）..."
        make "${MAKE_ARGS[@]}" M="$MODDIR" clean >/dev/null 2>&1
        sparse_cmd="make ${MAKE_ARGS[*]} $JOBS C=2 M=$MODDIR modules"
        # shellcheck disable=SC2086
        make "${MAKE_ARGS[@]}" $JOBS C=2 M="$MODDIR" modules \
            > "$OUTDIR/sparse.log" 2>&1
        rc=$?
        add_tool sparse static "$rc" "$OUTDIR/sparse.log" 1 "" "$sparse_cmd"
        ns=$(count_warnings "$OUTDIR/sparse.log")
        if [[ $rc -ne 0 ]]; then
            record sparse FAIL "编译失败（make 退出码 $rc，见 sparse.log）"
        elif [[ "$ns" -gt 0 ]]; then
            record sparse FAIL "$ns 条（新增项，门禁红线；逐条人工确认）"
        else
            record sparse PASS ""
        fi
    else
        record sparse SKIP "未安装 sparse"
        add_tool sparse static "-" "" 1 "未安装 sparse" ""
    fi
    if command -v smatch >/dev/null 2>&1; then
        log "smatch ..."
        make "${MAKE_ARGS[@]}" M="$MODDIR" clean >/dev/null 2>&1
        smatch_cmd="make ${MAKE_ARGS[*]} $JOBS C=2 CHECK=smatch -p=kernel M=$MODDIR modules"
        # shellcheck disable=SC2086
        make "${MAKE_ARGS[@]}" $JOBS C=2 CHECK="smatch -p=kernel" M="$MODDIR" modules \
            > "$OUTDIR/smatch.log" 2>&1
        rc=$?
        add_tool smatch static "$rc" "$OUTDIR/smatch.log" 1 "" "$smatch_cmd"
        nm=$(grep -cE '(warn|error):' "$OUTDIR/smatch.log" || true)
        if [[ $rc -ne 0 ]]; then
            record smatch FAIL "编译失败（make 退出码 $rc，见 smatch.log）"
        elif [[ "$nm" -gt 0 ]]; then
            record smatch WARN "$nm 条（新增项，门禁红线；可能有误报，逐条确认）"
        else
            record smatch PASS ""
        fi
    else
        record smatch SKIP "未安装 smatch"
        add_tool smatch static "-" "" 1 "未安装 smatch" ""
    fi
else
    if [[ -n "$KDIR" && -n "$MODDIR" && $SKIP_SLOW -ne 0 ]]; then
        skip_reason="指定了 -s，未运行（证据不完整）"
        skip_required=1
    else
        skip_reason="仅 -k + -d 时运行（当前模式不适用）"
        skip_required=0
    fi
    record sparse SKIP "$skip_reason"
    record smatch SKIP "$skip_reason"
    add_tool sparse static "-" "" "$skip_required" "$skip_reason" ""
    add_tool smatch static "-" "" "$skip_required" "$skip_reason" ""
fi

# ------------------------------------------------------------ 汇总
echo
echo "==================== 检查结果 ===================="
printf '%s\n' "${RESULTS[@]}"
echo "=================================================="
if [[ -n "$FILTER" && -n "$PYBIN" ]]; then
    if "$PYBIN" "$FILTER" --dir "$OUTDIR" --outdir "$OUTDIR/filtered" --count >/dev/null 2>&1; then
        echo "精简日志（已折叠预期告警）: $OUTDIR/filtered/"
    fi
fi
echo "日志目录: $OUTDIR"
echo "机器可读门禁证据: $RESULT_JSON"
echo "提示: 工具输出须逐条人工确认后并入审查报告；未运行项已写入 check-result，门禁会阻断。"

# ------------------------------------------------------------ 生成 check-result（quality_gate 输入）
if [[ -z "$RESULT_HELPER" || -z "$PYBIN" ]]; then
    echo "[review-check] 错误: 缺少 Python 或 check_result.py，无法生成门禁证据；按阻断处理。" >&2
    exit 2
fi
helper_args=(build --manifest "$MANIFEST" --out "$RESULT_JSON" --suite review)
[[ -n "$BASELINE" ]] && helper_args+=(--baseline "$BASELINE")
"$PYBIN" "$RESULT_HELPER" "${helper_args[@]}"
h_rc=$?
if [[ $h_rc -eq 0 ]]; then
    echo "门禁证据完整：无新增 error/warning。把 check-result.json 传给 quality_gate.py --check-report。"
    exit 0
elif [[ $h_rc -eq 2 ]]; then
    echo "[review-check] 门禁证据生成失败（参数/基线/IO 格式错误）。" >&2
    exit 2
fi
echo "门禁结论：强制阻断（新增 error/warning、检查失败或必需检查未运行）。"
exit 1
