#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""多份面试 XLSX → 候选人横向对比总表。

审计 P1-13 修复：
- 只读取人工填写值：面试记录!H（评级 A-E）、评分卡!B（权重）与 !C（1-5 维度分）；
- 按与 build_xlsx.py 生成的 Excel 公式一致的口径自行重算加权总分
  ``sum(weight*score) / sum(weight)``（等价于 Excel 的 SUM(D)/SUMIF(C<>"",B)*100），
  **不读取公式缓存**（openpyxl data_only=True 对新文件只有 None，对旧文件可能是过期缓存）；
- 有任何维度未评分、评级非法、权重/分数非法或表格缺失 → 明确报错并退出 1，不写对比表；
- 所有候选人都没有知识域成绩（domains 为空）时，不添加条件格式、不崩溃。

用法: python3 merge_xlsx.py 面试_*.xlsx -o 对比总表.xlsx
"""
import argparse
import re
import sys
from pathlib import Path

# Windows GBK 控制台无法编码 ✅ 等字符，统一 stdout 为 UTF-8
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from openpyxl import load_workbook, Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.utils import get_column_letter

GRADE_SCORE = {"A": 5, "B": 4, "C": 3, "D": 2, "E": 1}
REQUIRED_SHEETS = ("面试记录", "评分卡")


class MergeError(ValueError):
    """单个文件无法参与汇总；errors 列出全部原因。"""

    def __init__(self, file_name, errors):
        self.file = file_name
        self.errors = list(errors)
        super().__init__(f"{file_name}: " + "；".join(self.errors))


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _blank(v):
    return v is None or (isinstance(v, str) and not v.strip())


def pull(fp):
    """读取一份面试 XLSX，返回候选人记录；缺分/非法值抛 MergeError。"""
    fp = Path(fp)
    if not fp.is_file():
        raise MergeError(fp.name, [f"文件不存在: {fp}"])

    try:
        wb = load_workbook(fp, data_only=False)
    except Exception as e:  # noqa: BLE001 - 文件损坏/非 xlsx 都要转成明确错误
        raise MergeError(fp.name, [f"无法作为 XLSX 打开: {e}"])

    missing = [s for s in REQUIRED_SHEETS if s not in wb.sheetnames]
    if missing:
        raise MergeError(fp.name, [f"缺少工作表: {', '.join(missing)}"])

    errors = []
    ws, wc = wb["面试记录"], wb["评分卡"]
    name = re.split(r"\s·\s", str(ws["A1"].value or fp.stem))[0]

    # ── 面试记录：题号 A、知识域 B、评级 H ──
    rec, dom = {}, {}
    for row in ws.iter_rows(min_row=6, values_only=True):
        qid = row[0] if len(row) > 0 else None
        if _blank(qid):
            break
        domain = row[1] if len(row) > 1 else None
        grade = row[7] if len(row) > 7 else None
        if _blank(grade):
            continue
        grade = str(grade).strip().upper()
        if grade not in GRADE_SCORE:
            errors.append(
                f"面试记录 {qid}: 非法评级 {grade!r}（只允许 A/B/C/D/E，请检查单元格 H）")
            continue
        rec[str(qid)] = grade
        dom.setdefault(str(domain) if not _blank(domain) else "未分类", []).append(
            GRADE_SCORE[grade])

    # ── 评分卡：维度 A、权重% B、评分 C（人工填写）──
    dims, scored, missing_scores = {}, [], []
    verdict = ""
    for row in wc.iter_rows(min_row=4, values_only=True):
        label = row[0] if len(row) > 0 else None
        if label == "加权总分":
            continue  # 公式缓存不可信，下面自行重算
        if label == "系统建议":
            continue
        if label == "面试官结论":
            verdict = (row[3] if len(row) > 3 else "") or ""
            continue
        if _blank(label) or not isinstance(label, str):
            continue
        weight = row[1] if len(row) > 1 else None
        score = row[2] if len(row) > 2 else None
        label = label.strip()
        if label in dims:
            errors.append(f"评分卡: 重复维度 {label!r}")
            continue
        if not _is_number(weight):
            errors.append(f"评分卡 {label}: 权重应为数字，实际为 {weight!r}")
            continue
        if weight <= 0:
            errors.append(f"评分卡 {label}: 权重必须 > 0，实际为 {weight!r}")
            continue
        dims[label] = float(weight)
        if _blank(score):
            missing_scores.append(label)
            continue
        if not _is_number(score) or not (1 <= float(score) <= 5) or float(score) != int(score):
            errors.append(f"评分卡 {label}: 评分应为 1-5 的整数，实际为 {score!r}")
            continue
        scored.append((label, float(weight), float(score)))

    if not dims:
        errors.append("评分卡未找到任何维度（C 列评分列/评分卡表可能已损坏或被改写）")
    elif missing_scores:
        errors.append("评分卡缺分（尚未填写 1-5 维度分）: " + "、".join(missing_scores))

    total = None
    if dims and not missing_scores and not errors and len(scored) == len(dims):
        denom = sum(w for _, w, _ in scored)
        if denom > 0:
            total = sum(w * s for _, w, s in scored) / denom

    if total is None and not errors:
        errors.append("评分卡未填写任何维度分，无法计算加权总分（缺分）")

    if errors:
        raise MergeError(fp.name, errors)

    return {"name": name, "file": fp.name, "grades": rec, "domains": dom,
            "dims": dims, "total": total, "verdict": str(verdict).strip()}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("files", nargs="+")
    p.add_argument("-o", "--out", default="对比总表.xlsx")
    a = p.parse_args()

    C, failures = [], []
    for f in a.files:
        try:
            C.append(pull(Path(f)))
        except MergeError as e:
            failures.append(e)
    if failures:
        print("❌ 合并失败，未生成对比总表：", file=sys.stderr)
        for e in failures:
            for msg in e.errors:
                print(f"   - {e.file}: {msg}", file=sys.stderr)
        return 1

    C.sort(key=lambda x: x["total"], reverse=True)

    wb = Workbook()
    H = Font(bold=True, color="FFFFFF")
    HF = PatternFill("solid", fgColor="1F3A5F")

    ws = wb.active
    ws.title = "总排名"
    dims = sorted({d for c in C for d in c["dims"]})
    hdr = ["排名", "候选人", "加权总分", "结论"] + dims + ["已评题数"]
    for i, h in enumerate(hdr, 1):
        cell = ws.cell(1, i, h)
        cell.font, cell.fill = H, HF
        cell.alignment = Alignment(horizontal="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = 16 if i > 4 else 13
    for r, c in enumerate(C, 2):
        vals = [r - 1, c["name"], round(c["total"], 4), c["verdict"]] + \
               [c["dims"].get(d, "") for d in dims] + [len(c["grades"])]
        for i, v in enumerate(vals, 1):
            ws.cell(r, i, v).alignment = Alignment(horizontal="center")
    if dims:
        rng = f"{get_column_letter(5)}2:{get_column_letter(4 + len(dims))}{len(C) + 1}"
        ws.conditional_formatting.add(rng, ColorScaleRule(
            start_type="num", start_value=1, start_color="F8696B",
            mid_type="num", mid_value=3, mid_color="FFEB84",
            end_type="num", end_value=5, end_color="63BE7B"))
    ws.freeze_panes = "C2"

    wd = wb.create_sheet("知识域对比")
    alld = sorted({d for c in C for d in c["domains"]})
    for i, h in enumerate(["知识域"] + [c["name"] for c in C], 1):
        cell = wd.cell(1, i, h)
        cell.font, cell.fill = H, HF
        wd.column_dimensions[get_column_letter(i)].width = 20
    for r, d in enumerate(alld, 2):
        wd.cell(r, 1, d)
        for i, c in enumerate(C, 2):
            v = c["domains"].get(d)
            wd.cell(r, i, round(sum(v) / len(v), 1) if v else "")
    # 空 domains 时不能设置 B2:{...}1 这类反向区域（openpyxl 会抛 ValueError）
    if alld:
        wd.conditional_formatting.add(
            f"B2:{get_column_letter(len(C) + 1)}{len(alld) + 1}",
            ColorScaleRule(start_type="num", start_value=1, start_color="F8696B",
                           mid_type="num", mid_value=3, mid_color="FFEB84",
                           end_type="num", end_value=5, end_color="63BE7B"))
    wd.freeze_panes = "B2"

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(f"✅ {out}  合并 {len(C)} 位候选人")
    for i, c in enumerate(C, 1):
        print(f"   {i}. {c['name']:<10} {c['total']:.2f} {c['verdict'] or '未填写'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
