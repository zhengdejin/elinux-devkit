#!/usr/bin/env bash
# 自动模式专用。只做本地操作，不包含任何 push 逻辑。
#   auto_commit.sh stage      暂存全部改动，一次性输出生成提交信息所需的材料
#   auto_commit.sh commit -   从 stdin 读取提交信息并提交
set -euo pipefail
S=$(cd "$(dirname "$0")" && pwd)
# Windows（Git Bash）上 python3 是 Microsoft Store stub，用 python；其他平台用 python3
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) PY=python ;; *) PY=python3 ;; esac
ROOT=$(git rev-parse --show-toplevel 2>/dev/null) || { echo "ERROR: 当前目录不是 git 仓库" >&2; exit 2; }
cd "$ROOT"

check_state() {
  local gd s
  gd=$(git rev-parse --git-dir)
  for s in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD REBASE_HEAD rebase-merge rebase-apply; do
    [[ -e "$gd/$s" ]] && { echo "ERROR: 仓库处于 $s 状态，请先完成或中止该操作" >&2; exit 3; }
  done
  git config user.name >/dev/null && git config user.email >/dev/null \
    || { echo "ERROR: 未配置 user.name / user.email" >&2; exit 4; }
}

# 判断近期提交是否带 Signed-off-by。
# 不用 grep -q：在 pipefail 下，grep 提前退出会让上游 git log 收到 SIGPIPE，导致判断出错。
uses_signoff() {
  git log -20 --format=%B 2>/dev/null | grep '^Signed-off-by:' >/dev/null
}

case "${1:-}" in
  stage)
    check_state
    ex=$(git rev-parse --git-path info/exclude); mkdir -p "$(dirname "$ex")"
    for pat in 'eldk-output/' 'review-*.txt'; do
      grep -qxF "$pat" "$ex" 2>/dev/null || echo "$pat" >> "$ex"
    done
    git add -A
    while IFS= read -r -d '' f; do
      [[ -f "$f" ]] || continue
      sz=$(wc -c < "$f")
      (( sz > 5 * 1024 * 1024 )) && echo "WARN: 大文件 $f (${sz} bytes)"
      case "$f" in
        *.pem|*.key|*.p12|*id_rsa*|*id_ed25519*|.env|*/.env|*credentials*|*secret*)
          echo "WARN: 疑似敏感文件 $f" ;;
      esac
    done < <(git diff --cached --name-only -z)
    echo "@recent"
    git log -5 --format=%s 2>/dev/null || true
    if uses_signoff; then echo "@signoff yes (auto-added)"; else echo "@signoff no"; fi
    echo "@diff"
    "$PY" "$S/diffpack.py" --cached
    ;;
  commit)
    check_state
    [[ "${2:-}" == "-" ]] || { echo "用法: $0 commit -" >&2; exit 1; }
    git diff --cached --quiet && { echo "NOTHING_STAGED"; exit 0; }
    signoff=()
    uses_signoff && signoff=(-s)
    git commit -q ${signoff[@]+"${signoff[@]}"} -F -   # -q：不输出提交摘要
    echo "COMMITTED $(git rev-parse --short HEAD)"
    ;;
  *)
    echo "用法: $0 {stage|commit -}" >&2
    exit 1
    ;;
esac
