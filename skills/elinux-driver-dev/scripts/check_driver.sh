#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# check_driver.sh —— 驱动交付前的静态检查与构建检查（产出机器可读门禁证据）
#
# 用法:
#   check_driver.sh -k KDIR (-d MODDIR | -t INTREE_PATH) [-a ARCH] [-c CROSS_COMPILE]
#                   [-b BINDING.yaml]... [-s] [-o OUTDIR] [-B BASELINE.json]
#
#   -k KDIR          内核源码目录（in-tree 模式）或已准备好的内核构建目录（out-of-tree 模式）
#   -d MODDIR        out-of-tree 模块目录（含 Makefile/Kbuild）
#   -t INTREE_PATH   in-tree 驱动目录，相对 KDIR，如 drivers/misc/foo/
#   -a ARCH          目标架构（缺省读取环境变量 ARCH）
#   -c PREFIX        交叉工具链前缀（缺省读取环境变量 CROSS_COMPILE）
#   -b YAML          需要校验的 DT binding 文件（可重复；in-tree 路径，需安装 dtschema）
#   -s               跳过较慢的检查（smatch、coccicheck）；只用于快速迭代，跳过项会使
#                   门禁证据不完整，quality_gate.py 将阻断
#   -o OUTDIR        日志输出目录（缺省为临时目录）
#   -B BASELINE.json 上一次的 check-result.json；用于区分本次新增(new)与存量(existing)，
#                    未提供时全部当前问题按新增计（保守）
#
# 检查项（每项都记录命令、退出码、日志、error/warning 计数；退出码非 0 一律判失败）:
#   1. checkpatch --strict
#   2. W=1 编译（区分 Error / Warning；Warning 也是新增问题，计入门禁红线）
#   3. sparse（C=2）
#   4. smatch（若已安装，且未指定 -s）
#   5. coccicheck（若已安装 spatch，且未指定 -s）
#   6. dt_binding_check（若指定 -b）
#
# 输出: $OUTDIR/check-result.json 是 quality_gate.py --check-report 的输入；
#       修复后用新 OUTDIR 重跑，并把旧 check-result.json 作为 -B 传入可只看新增问题。
#
# 退出码: 0 证据完整且无新增 error/warning；1 存在新增问题、检查失败或必需检查未运行；
#         2 参数/环境错误或证据文件生成失败

set -uo pipefail

KDIR=""; MODDIR=""; INTREE=""; ARCH_="${ARCH:-}"; CROSS="${CROSS_COMPILE:-}"
BINDINGS=(); SKIP_SLOW=0; OUTDIR=""; BASELINE=""
log()  { echo "[check] $*" >&2; }
die()  { echo "[check] 错误: $*" >&2; exit 2; }
usage() { awk 'NR>2 && /^#/{sub(/^# ?/,""); print; next} NR>2{exit}' "$0"; }

while getopts "k:d:t:a:c:b:so:hB:" opt; do
    case "$opt" in
        k) KDIR="$OPTARG" ;;
        d) MODDIR="$OPTARG" ;;
        t) INTREE="$OPTARG" ;;
        a) ARCH_="$OPTARG" ;;
        c) CROSS="$OPTARG" ;;
        b) BINDINGS+=("$OPTARG") ;;
        s) SKIP_SLOW=1 ;;
        o) OUTDIR="$OPTARG" ;;
        B) BASELINE="$OPTARG" ;;
        h) usage; exit 0 ;;
        *) usage; exit 2 ;;
    esac
done

[[ -n "$KDIR" && -d "$KDIR" ]] || { usage; die "必须用 -k 指定有效的内核目录"; }
KDIR="$(cd "$KDIR" && pwd)"
if [[ -n "$MODDIR" && -n "$INTREE" ]] || [[ -z "$MODDIR" && -z "$INTREE" ]]; then
    usage; die "-d 与 -t 必须且只能指定一个"
fi
if [[ -n "$MODDIR" ]]; then
    [[ -d "$MODDIR" ]] || die "模块目录不存在: $MODDIR"
    MODDIR="$(cd "$MODDIR" && pwd)"
else
    INTREE="${INTREE%/}/"
    [[ -d "$KDIR/$INTREE" ]] || die "in-tree 目录不存在: $KDIR/$INTREE"
fi
if [[ -n "$BASELINE" ]]; then
    [[ -f "$BASELINE" ]] || die "baseline 文件不存在: $BASELINE"
fi

OUTDIR="${OUTDIR:-$(mktemp -d /tmp/check_driver.XXXXXX)}"
mkdir -p "$OUTDIR" || die "无法创建日志目录 $OUTDIR"
MANIFEST="$OUTDIR/check_result.manifest.tsv"
RESULT_JSON="$OUTDIR/check-result.json"
: > "$MANIFEST" || die "无法写入检查清单 $MANIFEST"

MAKE_ARGS=(-C "$KDIR")
[[ -n "$ARCH_" ]] && MAKE_ARGS+=("ARCH=$ARCH_")
[[ -n "$CROSS" ]] && MAKE_ARGS+=("CROSS_COMPILE=$CROSS")
JOBS="-j$(nproc 2>/dev/null || echo 4)"

# 构建目标：out-of-tree 用 M=，in-tree 直接构建目录
build_target() {
    if [[ -n "$MODDIR" ]]; then
        echo "M=$MODDIR modules"
    else
        echo "$INTREE"
    fi
}

# 源文件列表（用于 checkpatch）
SRC_DIR="${MODDIR:-$KDIR/$INTREE}"
mapfile -t SRCS < <(find "$SRC_DIR" -maxdepth 2 -type f \( -name '*.c' -o -name '*.h' \) \
                    ! -name '*.mod.c' | sort)
[[ ${#SRCS[@]} -gt 0 ]] || die "在 $SRC_DIR 中没有找到 .c/.h 文件"

declare -a RESULTS=()
record() {   # record 名称 状态 说明
    RESULTS+=("$(printf '%-18s %-6s %s' "$1" "$2" "$3")")
}

# ------------------------------------------------------------ 机器可读检查清单
# 每行: name<TAB>category<TAB>exit_code<TAB>log_path<TAB>required<TAB>note<TAB>command
# 未运行的检查 exit_code 写 "-"；required=1 的未运行项会让 check_result 标记
# complete=false，quality_gate 因此阻断（fail-closed）。
clean_field() { printf '%s' "${1:-}" | tr '\t\r\n' '   '; }
# Git Bash/MSYS 下把 /c/... 转成 Windows 原生路径写进清单；原生 Python 读清单时不会做
# 命令行路径转换，直接用 /c/... 会找不到日志。非 MSYS 环境无 cygpath，原样返回。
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

clean_build() {
    if [[ -n "$MODDIR" ]]; then
        make "${MAKE_ARGS[@]}" M="$MODDIR" clean >/dev/null 2>&1
    else
        # in-tree：删除目标目录下的目标文件，强制重新编译以便检查器重新运行
        find "$KDIR/$INTREE" -maxdepth 2 \( -name '*.o' -o -name '*.ko' -o -name '.*.cmd' \) -delete 2>/dev/null
    fi
}

count_warnings() { grep -cE '(warning|error):' "$1" 2>/dev/null || true; }

# 预期告警过滤器（团队约定：oem 前缀未登记 / -gpio 单数 deprecated），套件完整部署时可用
FILTER=""
for cand in "${EL_KIT_ROOT:+$EL_KIT_ROOT/shared/scripts/filter_expected.py}" \
            "$(cd "$(dirname "$0")/../../../shared/scripts" 2>/dev/null && pwd)/filter_expected.py"; do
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
# 统计日志中的预期告警数：输出 "vendor=N gpio=N unexpected=M"；过滤器不可用时输出空
expected_counts() {
    [[ -n "$FILTER" && -n "$PYBIN" && -f "$1" ]] || return 0
    "$PYBIN" "$FILTER" --log "$1" --count 2>/dev/null || true
}
# 从 expected_counts 输出中取某个键的值
ec() { local k="$1" s="${2:-}"; [[ -n "$s" ]] && awk -v k="$k" '{for(i=1;i<=NF;i++){split($i,a,"="); if(a[1]==k) print a[2]}}' <<<"$s"; }

# ------------------------------------------------------------ 1. checkpatch
CP="$KDIR/scripts/checkpatch.pl"
if [[ -x "$CP" || -f "$CP" ]]; then
    log "checkpatch ..."
    cp_args=(--strict --show-types --terse -f)
    [[ -n "$MODDIR" ]] && cp_args=(--no-tree "${cp_args[@]}")
    cp_cmd="perl $CP ${cp_args[*]} ${SRCS[*]}"
    ( cd "$KDIR" && perl "$CP" "${cp_args[@]}" "${SRCS[@]}" ) > "$OUTDIR/checkpatch.log" 2>&1
    cp_rc=$?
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
    record checkpatch SKIP "未找到 $CP"
    add_tool checkpatch static "-" "" 1 "未找到 $CP，未运行 checkpatch" ""
fi

# ------------------------------------------------------------ 2. W=1 编译
log "W=1 编译 ..."
clean_build
build_cmd="make ${MAKE_ARGS[*]} $JOBS W=1 $(build_target)"
# shellcheck disable=SC2046
make "${MAKE_ARGS[@]}" $JOBS W=1 $(build_target) > "$OUTDIR/build_w1.log" 2>&1
rc=$?
add_tool build_w1 compile "$rc" "$OUTDIR/build_w1.log" 1 "W=1 build" "$build_cmd"
nw=$(count_warnings "$OUTDIR/build_w1.log")
if [[ $rc -ne 0 ]]; then
    record "build W=1" FAIL "编译失败（退出码 $rc，见 build_w1.log）"
elif [[ "$nw" -gt 0 ]]; then
    record "build W=1" FAIL "$nw 条 warning（新增 warning 计入门禁红线）"
else
    record "build W=1" PASS ""
fi
BUILD_OK=$(( rc == 0 ))

# ------------------------------------------------------------ 3. sparse
if command -v sparse >/dev/null 2>&1; then
    if [[ $BUILD_OK -eq 1 ]]; then
        log "sparse ..."
        clean_build
        sparse_cmd="make ${MAKE_ARGS[*]} $JOBS C=2 $(build_target)"
        # shellcheck disable=SC2046
        make "${MAKE_ARGS[@]}" $JOBS C=2 $(build_target) > "$OUTDIR/sparse.log" 2>&1
        rc=$?
        add_tool sparse static "$rc" "$OUTDIR/sparse.log" 1 "" "$sparse_cmd"
        ns=$(count_warnings "$OUTDIR/sparse.log")
        if [[ $rc -ne 0 ]]; then
            record sparse FAIL "make 退出码 $rc（见 sparse.log；退出码非 0 即失败）"
        elif [[ "$ns" -gt 0 ]]; then
            record sparse FAIL "$ns 条（新增项，门禁红线）"
        else
            record sparse PASS ""
        fi
    else
        record sparse SKIP "编译失败"
        add_tool sparse static "-" "" 1 "编译失败，未运行 sparse" ""
    fi
else
    record sparse SKIP "未安装 sparse"
    add_tool sparse static "-" "" 1 "未安装 sparse" ""
fi

# ------------------------------------------------------------ 4. smatch
if [[ $SKIP_SLOW -ne 0 ]]; then
    record smatch SKIP "指定了 -s"
    add_tool smatch static "-" "" 1 "指定 -s，未运行 smatch（证据不完整）" ""
elif ! command -v smatch >/dev/null 2>&1; then
    record smatch SKIP "未安装 smatch"
    add_tool smatch static "-" "" 1 "未安装 smatch" ""
elif [[ $BUILD_OK -ne 1 ]]; then
    record smatch SKIP "编译失败"
    add_tool smatch static "-" "" 1 "编译失败，未运行 smatch" ""
else
    log "smatch ..."
    clean_build
    smatch_cmd="make ${MAKE_ARGS[*]} $JOBS C=2 CHECK=smatch -p=kernel $(build_target)"
    # shellcheck disable=SC2046
    make "${MAKE_ARGS[@]}" $JOBS C=2 CHECK="smatch -p=kernel" $(build_target) > "$OUTDIR/smatch.log" 2>&1
    rc=$?
    add_tool smatch static "$rc" "$OUTDIR/smatch.log" 1 "" "$smatch_cmd"
    nm=$(grep -cE '(warn|error):' "$OUTDIR/smatch.log" || true)
    if [[ $rc -ne 0 ]]; then
        record smatch FAIL "make 退出码 $rc（见 smatch.log）"
    elif [[ "$nm" -gt 0 ]]; then
        record smatch WARN "$nm 条（新增项，门禁红线；可能有误报，逐条确认）"
    else
        record smatch PASS ""
    fi
fi

# ------------------------------------------------------------ 5. coccicheck
if [[ $SKIP_SLOW -ne 0 ]]; then
    record coccicheck SKIP "指定了 -s"
    add_tool coccicheck static "-" "" 1 "指定 -s，未运行 coccicheck（证据不完整）" ""
elif ! command -v spatch >/dev/null 2>&1; then
    record coccicheck SKIP "未安装 spatch"
    add_tool coccicheck static "-" "" 1 "未安装 spatch" ""
else
    log "coccicheck ..."
    if [[ -n "$MODDIR" ]]; then cc_target=(M="$MODDIR"); else cc_target=(M="$INTREE"); fi
    cocci_cmd="make ${MAKE_ARGS[*]} coccicheck MODE=report ${cc_target[*]}"
    make "${MAKE_ARGS[@]}" coccicheck MODE=report "${cc_target[@]}" > "$OUTDIR/coccicheck.log" 2>&1
    cc_rc=$?
    add_tool coccicheck static "$cc_rc" "$OUTDIR/coccicheck.log" 1 "" "$cocci_cmd"
    nc=$(grep -cE '^[^ ]+\.[ch]:[0-9]+' "$OUTDIR/coccicheck.log" || true)
    if [[ $cc_rc -ne 0 ]]; then
        record coccicheck FAIL "make 退出码 $cc_rc（见 coccicheck.log；退出码非 0 即失败）"
    elif [[ "$nc" -gt 0 ]]; then
        record coccicheck WARN "$nc 条（新增项，门禁红线；逐条确认）"
    else
        record coccicheck PASS ""
    fi
fi

# ------------------------------------------------------------ 6. dt_binding_check
if [[ ${#BINDINGS[@]} -gt 0 ]]; then
    if command -v dt-validate >/dev/null 2>&1 || command -v dt-doc-validate >/dev/null 2>&1; then
        for y in "${BINDINGS[@]}"; do
            rel="${y#"$KDIR"/}"
            rel="${rel#Documentation/devicetree/bindings/}"
            log "dt_binding_check $rel ..."
            logf="$OUTDIR/dt_binding_$(basename "$y" .yaml).log"
            make -C "$KDIR" dt_binding_check DT_SCHEMA_FILES="$rel" > "$logf" 2>&1
            rc=$?
            add_tool "dt_binding:$(basename "$y")" static "$rc" "$logf" 1 "dt_binding_check $rel" \
                "make -C $KDIR dt_binding_check DT_SCHEMA_FILES=$rel"
            nb=$(grep -cE '(error|warning)' "$logf" || true)
            becs="$(expected_counts "$logf")"
            nb_exp=$(( $(ec vendor "$becs" || echo 0) + $(ec gpio "$becs" || echo 0) ))
            nb_real=$(( nb - nb_exp )); (( nb_real < 0 )) && nb_real=0
            if [[ $rc -ne 0 || "$nb_real" -gt 0 ]]; then
                record "binding $(basename "$y")" FAIL "见 $(basename "$logf")（退出码 $rc，预期告警 $nb_exp 条已扣除）"
            elif [[ "$nb_exp" -gt 0 ]]; then
                record "binding $(basename "$y")" PASS "预期告警 $nb_exp 条（团队约定导致，可忽略）"
            else
                record "binding $(basename "$y")" PASS ""
            fi
        done
    else
        record dt_binding_check SKIP "未安装 dtschema（pip install dtschema）"
        add_tool dt_binding_check static "-" "" 1 "未安装 dtschema，未运行 dt_binding_check" ""
    fi
fi

# ------------------------------------------------------------ 汇总
echo
echo "==================== 检查结果 ===================="
printf '%s\n' "${RESULTS[@]}"
echo "=================================================="
# 生成折叠预期告警后的精简日志（供人工/模型只读精简版）
if [[ -n "$FILTER" && -n "$PYBIN" ]]; then
    if "$PYBIN" "$FILTER" --dir "$OUTDIR" --outdir "$OUTDIR/filtered" --count >/dev/null 2>&1; then
        echo "精简日志（已折叠预期告警）: $OUTDIR/filtered/"
    fi
fi
echo "日志目录: $OUTDIR"
echo "机器可读门禁证据: $RESULT_JSON"

# ------------------------------------------------------------ 生成 check-result（quality_gate 输入）
if [[ -z "$RESULT_HELPER" || -z "$PYBIN" ]]; then
    echo "[check] 错误: 缺少 Python 或 check_result.py，无法生成门禁证据；按阻断处理。" >&2
    exit 2
fi
helper_args=(build --manifest "$MANIFEST" --out "$RESULT_JSON" --suite driver)
[[ -n "$BASELINE" ]] && helper_args+=(--baseline "$BASELINE")
"$PYBIN" "$RESULT_HELPER" "${helper_args[@]}"
h_rc=$?
if [[ $h_rc -eq 0 ]]; then
    echo "门禁证据完整：无新增 error/warning。把上面的 check-result.json 传给 quality_gate.py --check-report。"
    exit 0
elif [[ $h_rc -eq 2 ]]; then
    echo "[check] 门禁证据生成失败（参数/基线/IO 格式错误）。" >&2
    exit 2
fi
echo "门禁结论：强制阻断（新增 error/warning、检查失败或必需检查未运行）。"
exit 1
