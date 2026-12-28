#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""interview.json → 可交互 XLSX 面试记录表（openpyxl，纯离线）
用法: python3 build_xlsx.py interview.json -o 面试_张三.xlsx
"""
import json, argparse
import sys
from pathlib import Path

from interview_schema import SchemaError, normalize_interview

# Windows GBK 控制台无法编码 ✅ 等字符，统一 stdout 为 UTF-8
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.formatting.rule import FormulaRule
from openpyxl.utils import get_column_letter

# ── 样式 ──
H = Font(bold=True, color="FFFFFF", size=11)
HF = PatternFill("solid", fgColor="1F3A5F")
TITLE = Font(bold=True, size=14)
WRAP = Alignment(wrap_text=True, vertical="top")
CTR = Alignment(horizontal="center", vertical="center")
BD = Border(*[Side(style="thin", color="D0D0D0")] * 4)
GRADE_COLOR = {"A": "C6EFCE", "B": "DDEBF7", "C": "FFF2CC", "D": "FCE4D6", "E": "FFC7CE"}


def head(ws, cols, row=1):
    for i, (name, width) in enumerate(cols, 1):
        c = ws.cell(row, i, name)
        c.font, c.fill, c.alignment, c.border = H, HF, CTR, BD
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.freeze_panes = ws.cell(row + 1, 1)


def build(data, out):
    # 严格 schema 校验 + 省略 scorecard 时注入按 track 的默认评分卡
    data = normalize_interview(data)
    meta = data.get("meta", {})
    qs = [q for s in data.get("sections", []) for q in s.get("questions", [])]
    sc = data.get("scorecard", [])
    wb = Workbook()

    # ═══ Sheet1 面试记录 ═══
    ws = wb.active
    ws.title = "面试记录"
    ws["A1"] = f'{meta.get("candidate","候选人")} · {meta.get("position","")}'
    ws["A1"].font = TITLE
    ws["A2"] = f'轨道 {meta.get("track","")} | 级别 {meta.get("level","")} | 日期 {meta.get("date","")}'
    ws["A3"] = "面试官："
    ws["B3"] = ""
    ws["C3"] = "轮次："
    ws["D3"] = ""
    for c in ("B3", "D3"):
        ws[c].fill = PatternFill("solid", fgColor="FFF9E6")

    cols = [("题号", 8), ("知识域", 16), ("难度", 7), ("类型", 10), ("锚点", 8),
            ("题目", 52), ("要点数", 7), ("评级", 7), ("命中要点", 9),
            ("红旗", 6), ("加分", 6), ("现场记录", 46)]
    head(ws, cols, row=5)

    dv_g = DataValidation(type="list", formula1='"A,B,C,D,E"', allow_blank=True)
    dv_yn = DataValidation(type="list", formula1='"是,否"', allow_blank=True)
    ws.add_data_validation(dv_g)
    ws.add_data_validation(dv_yn)

    r = 6
    for q in qs:
        kp = len(q.get("key_points", []))
        vals = [q.get("id", ""), q.get("domain", ""), q.get("difficulty", ""),
                q.get("kind", ""), q.get("anchor", ""), q.get("question", ""),
                kp, "", "", "", "", ""]
        for i, v in enumerate(vals, 1):
            c = ws.cell(r, i, v)
            c.border = BD
            c.alignment = WRAP if i in (6, 12) else CTR
        for col in (8, 9, 10, 11, 12):
            ws.cell(r, col).fill = PatternFill("solid", fgColor="FFF9E6")
        dv_g.add(ws.cell(r, 8))
        dv_yn.add(ws.cell(r, 10))
        dv_yn.add(ws.cell(r, 11))
        ws.row_dimensions[r].height = 34
        r += 1
    last = r - 1

    # 评级配色
    for g, color in GRADE_COLOR.items():
        ws.conditional_formatting.add(
            f"A6:L{last}",
            FormulaRule(formula=[f'$H6="{g}"'],
                        fill=PatternFill("solid", fgColor=color), stopIfTrue=False))

    # 汇总行
    r += 1
    ws.cell(r, 1, "统计").font = Font(bold=True)
    ws.cell(r, 6, f'=COUNTA(H6:H{last})&" / {len(qs)} 已评　"&'
                  f'"A:"&COUNTIF(H6:H{last},"A")&" B:"&COUNTIF(H6:H{last},"B")&'
                  f'" C:"&COUNTIF(H6:H{last},"C")&" D:"&COUNTIF(H6:H{last},"D")&'
                  f'" E:"&COUNTIF(H6:H{last},"E")').font = Font(bold=True)
    ws.cell(r, 9, f'=IF(SUM(G6:G{last})=0,"-",TEXT(SUM(I6:I{last})/SUM(G6:G{last}),"0%"))')
    ws.cell(r, 10, f'=COUNTIF(J6:J{last},"是")')
    ws.cell(r, 11, f'=COUNTIF(K6:K{last},"是")')
    ws.auto_filter.ref = f"A5:L{last}"

    # ═══ Sheet2 参考答案 ═══
    wa = wb.create_sheet("参考答案")
    head(wa, [("题号", 8), ("题目", 40), ("考察意图", 30), ("得分要点", 46),
              ("参考答案", 62), ("追问链", 34), ("红旗信号", 30), ("加分项", 30)])
    for i, q in enumerate(qs, 2):
        j = lambda k: "\n".join(f"{n}. {x}" for n, x in enumerate(q.get(k, []), 1))
        for ci, v in enumerate([q.get("id", ""), q.get("question", ""), q.get("intent", ""),
                                j("key_points"), q.get("answer", ""), j("followups"),
                                j("red_flags"), j("bonus")], 1):
            c = wa.cell(i, ci, v)
            c.alignment, c.border = WRAP, BD
        wa.row_dimensions[i].height = 120

    # ═══ Sheet3 评分卡 ═══
    wc = wb.create_sheet("评分卡")
    wc["A1"] = "综合评分卡"
    wc["A1"].font = TITLE
    head(wc, [("维度", 26), ("权重%", 9), ("评分1-5", 10), ("加权", 9), ("依据/备注", 46)], row=3)
    dv_s = DataValidation(type="list", formula1='"1,2,3,4,5"', allow_blank=True)
    wc.add_data_validation(dv_s)
    r = 4
    for d in sc:
        wc.cell(r, 1, d.get("dim", "")).border = BD
        wc.cell(r, 2, d.get("weight", 0)).alignment = CTR
        wc.cell(r, 3, "").fill = PatternFill("solid", fgColor="FFF9E6")
        wc.cell(r, 4, f"=IF(C{r}=\"\",\"\",B{r}*C{r}/100)").alignment = CTR
        wc.cell(r, 5, "").alignment = WRAP
        dv_s.add(wc.cell(r, 3))
        for i in range(1, 6):
            wc.cell(r, i).border = BD
        r += 1
    e = r - 1
    wc.cell(r, 1, "加权总分").font = Font(bold=True)
    wc.cell(r, 4, f'=IF(SUMIF(C4:C{e},"<>","")=0,"-",'
                  f'SUM(D4:D{e})/SUMIF(C4:C{e},"<>",B4:B{e})*100)').font = Font(bold=True, size=13)
    wc.cell(r + 1, 1, "系统建议").font = Font(bold=True)
    wc.cell(r + 1, 4, f'=IF(NOT(ISNUMBER(D{r})),"待评分",'
                      f'IF(D{r}>=4,"强烈推荐",IF(D{r}>=3.4,"推荐",'
                      f'IF(D{r}>=2.8,"待定/加面","不推荐"))))').font = Font(bold=True, size=13)
    wc.cell(r + 2, 1, "面试官结论").font = Font(bold=True)
    wc.cell(r + 2, 4).fill = PatternFill("solid", fgColor="FFF9E6")
    dv_f = DataValidation(type="list", formula1='"强烈推荐,推荐,待定/加面,不推荐"')
    wc.add_data_validation(dv_f)
    dv_f.add(wc.cell(r + 2, 4))

    # ═══ Sheet4 面试总结（公式自动归纳） ═══
    wsum = wb.create_sheet("面试总结")
    wsum["A1"] = "面试总结（灰色为公式自动归纳，可直接覆盖编辑）"
    wsum["A1"].font = TITLE
    wsum.column_dimensions["A"].width = 14
    wsum.column_dimensions["B"].width = 110
    R = f"面试记录!"
    blocks = [
        ("优势", [
            ('A级题目', f'=IF(COUNTIF({R}H6:H{last},"A")=0,"（无）",'
                        f'TEXTJOIN("；",1,IF({R}H6:H{last}="A",{R}A6:A{last}&"("&{R}B6:B{last}&")","")))'),
            ('困难题B以上', f'=TEXTJOIN("；",1,IF(({R}C6:C{last}="困难")*(({R}H6:H{last}="A")+({R}H6:H{last}="B")),'
                            f'{R}A6:A{last},""))'),
            ('命中加分项', f'=TEXTJOIN("；",1,IF({R}K6:K{last}="是",{R}A6:A{last}&" "&{R}B6:B{last},""))'),
        ]),
        ("劣势与风险", [
            ('E级/红旗', f'=TEXTJOIN("；",1,IF(({R}H6:H{last}="E")+({R}J6:J{last}="是"),'
                         f'{R}A6:A{last}&"("&{R}B6:B{last}&")",""))'),
            ('D级题目', f'=TEXTJOIN("；",1,IF({R}H6:H{last}="D",{R}A6:A{last}&"("&{R}B6:B{last}&")",""))'),
            ('基础题失分', f'=TEXTJOIN("；",1,IF(({R}C6:C{last}="基础")*(({R}H6:H{last}="C")+'
                           f'({R}H6:H{last}="D")+({R}H6:H{last}="E")),{R}A6:A{last},""))'),
            ('要点命中<30%', f'=TEXTJOIN("；",1,IF(({R}G6:G{last}>=3)*({R}H6:H{last}<>"")*'
                             f'({R}I6:I{last}/MAX({R}G6:G{last},1)<0.3),{R}A6:A{last},""))'),
        ]),
        ("补充说明", [
            ('未评级题', f'=TEXTJOIN("；",1,IF({R}H6:H{last}="",{R}A6:A{last}&"/"&{R}B6:B{last},""))'),
            ('已覆盖域', f'=TEXTJOIN("、",1,IF({R}H6:H{last}<>"",{R}B6:B{last},""))'),
            ('评分卡未评', f'=TEXTJOIN("、",1,IF(评分卡!C4:C{e}="",评分卡!A4:A{e},""))'),
        ]),
    ]
    r = 3
    for title, items in blocks:
        c = wsum.cell(r, 1, title)
        c.font = Font(bold=True, size=12)
        c.fill = PatternFill("solid", fgColor="E8EEF7")
        wsum.cell(r, 2).fill = PatternFill("solid", fgColor="E8EEF7")
        r += 1
        for label, f in items:
            wsum.cell(r, 1, label).font = Font(size=10, color="666666")
            cc = wsum.cell(r, 2, f)
            cc.alignment, cc.border = WRAP, BD
            cc.fill = PatternFill("solid", fgColor="F5F5F5")
            wsum.row_dimensions[r].height = 46
            r += 1
        wsum.cell(r, 1, "人工补充").font = Font(size=10, italic=True)
        wsum.cell(r, 2).fill = PatternFill("solid", fgColor="FFF9E6")
        wsum.cell(r, 2).alignment = WRAP
        wsum.row_dimensions[r].height = 60
        r += 2

    Path(out).parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(f"✅ {out}  ({len(qs)} 题 / {len(sc)} 维度 / 4 Sheet)")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("json")
    p.add_argument("-o", "--out", default="面试记录.xlsx")
    a = p.parse_args()
    try:
        data = json.loads(Path(a.json).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"❌ 读取 JSON 失败: {e}", file=sys.stderr)
        sys.exit(1)
    try:
        data = normalize_interview(data)
    except SchemaError as e:
        print(f"❌ {e}", file=sys.stderr)
        sys.exit(2)
    build(data, a.out)
