#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_html.py — 将面试题 JSON 渲染为单文件、离线可用的 HTML 面试手册。

用法:
    python3 build_html.py interview.json -o 面试题.html
    python3 build_html.py interview.json            # 默认输出 interview.html
"""

import argparse
import html
import json
import re
import sys
import hashlib   # 加到 import 区
from datetime import date
from pathlib import Path

from interview_schema import (
    SchemaError,
    TRACK_ACCENTS,
    normalize_interview,
)

# Windows GBK 控制台无法编码 ✅ 等字符，统一 stdout 为 UTF-8
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

DIFF_ORDER = {"基础": 0, "中": 1, "困难": 2, "开放": 3}
DIFF_CLASS = {"基础": "d-easy", "中": "d-mid", "困难": "d-hard", "开放": "d-open"}

TRACK_DOMAINS = {
    "bsp": ["C语言与内存", "操作系统原理", "内核机制", "驱动开发", "并发与同步",
                 "系统编程与IPC", "调试与性能", "构建与启动", "硬件与总线", "工程实践"],
    "security": ["Linux系统与权限安全", "内核与容器隔离", "网络协议攻防", "边界防护与流量分析",
                 "Web与应用安全", "二进制与漏洞利用", "密码学工程", "身份认证与授权",
                 "检测响应与取证", "安全开发与供应链", "云原生安全", "合规与治理"],
    "iot-security": ["信任链与安全启动", "固件获取与逆向", "存储与密钥保护", "通信与协议安全",
                     "调试接口与物理攻击", "OTA与生命周期", "设备侧检测与加固", "隐私与合规"],
}

ETHICS_HINT = ("伦理", "合规", "治理", "隐私", "披露", "授权")


def session_key(meta: dict) -> str:
    raw = "|".join(str(meta.get(k, "")) for k in ("candidate", "position", "date", "track"))
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:12]


# --------------------------------------------------------------------------
# 极简 Markdown 渲染（段落 / 列表 / 代码块 / 行内代码 / 加粗 / 表格）
# --------------------------------------------------------------------------
def md(text: str) -> str:
    if not text:
        return ""
    lines = str(text).split("\n")
    out, i = [], 0
    while i < len(lines):
        line = lines[i]

        # 代码块
        if line.strip().startswith("```"):
            lang = line.strip()[3:].strip() or "text"
            i += 1
            buf = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            out.append(
                f'<pre class="code" data-lang="{html.escape(lang)}"><code>'
                f'{html.escape(chr(10).join(buf))}</code></pre>'
            )
            continue

        # 表格
        if "|" in line and i + 1 < len(lines) and re.match(r"^\s*\|?[\s:\-|]+\|", lines[i + 1]):
            header = [c.strip() for c in line.strip().strip("|").split("|")]
            i += 2
            rows = []
            while i < len(lines) and "|" in lines[i]:
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            th = "".join(f"<th>{inline(c)}</th>" for c in header)
            tb = "".join(
                "<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in rows
            )
            out.append(f'<table class="tbl"><thead><tr>{th}</tr></thead><tbody>{tb}</tbody></table>')
            continue

        # 无序列表
        if re.match(r"^\s*[-*+]\s+", line):
            items = []
            while i < len(lines) and re.match(r"^\s*[-*+]\s+", lines[i]):
                items.append(inline(re.sub(r"^\s*[-*+]\s+", "", lines[i])))
                i += 1
            out.append("<ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul>")
            continue

        # 有序列表
        if re.match(r"^\s*\d+[.)]\s+", line):
            items = []
            while i < len(lines) and re.match(r"^\s*\d+[.)]\s+", lines[i]):
                items.append(inline(re.sub(r"^\s*\d+[.)]\s+", "", lines[i])))
                i += 1
            out.append("<ol>" + "".join(f"<li>{x}</li>" for x in items) + "</ol>")
            continue

        if line.strip() == "":
            i += 1
            continue

        # 普通段落（合并连续行）
        buf = []
        while i < len(lines) and lines[i].strip() and not re.match(
            r"^\s*([-*+]\s+|\d+[.)]\s+|```)", lines[i]
        ):
            buf.append(lines[i].strip())
            i += 1
        out.append(f"<p>{inline(' '.join(buf))}</p>") if False else out.append(
            f"<p>{inline(' '.join(buf))}</p>"
        )
    return "".join(out)


def inline(s: str) -> str:
    s = html.escape(str(s))
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    return s


def esc(s) -> str:
    return html.escape(str(s if s is not None else ""))


def js_json(value) -> str:
    """把值序列化为可安全嵌入 <script> 的 JSON。

    除标准 JSON 转义外，还处理：`<` `>` `&`（防 `</script>` / `<!--` 提前闭合或
    进入 script data escaped 状态）以及 U+2028/U+2029（旧 JS 引擎会当作换行）。
    """
    s = json.dumps(value, ensure_ascii=False)
    s = s.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    s = s.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return s


TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
:root{{--bg:#0f1419;--card:#171d24;--card2:#1e262f;--bd:#2a333d;--fg:#e6edf3;--mut:#8b949e;
--acc:#3fb950;--track:#3fb950;--blue:#58a6ff;--org:#d29922;--red:#f85149;--pur:#bc8cff;}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.75 -apple-system,"PingFang SC","Microsoft YaHei",Segoe UI,sans-serif}}
.wrap{{max-width:1080px;margin:0 auto;padding:32px 20px 80px}}
h1{{font-size:26px;margin:0 0 6px}} h2{{font-size:19px;margin:34px 0 14px;padding-left:11px;border-left:4px solid var(--acc)}}
h5{{font-size:13px;margin:0 0 7px;color:var(--mut);letter-spacing:.5px}}
.hero{{background:linear-gradient(135deg,#172033,#171d24);border:1px solid var(--bd);border-top:3px solid var(--track);border-radius:12px;padding:24px 26px}}
.hero .sub{{color:var(--mut);font-size:14px}}
.metas{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-top:18px}}
.metas label{{display:block;font-size:12px;color:var(--mut)}} .metas b{{font-size:15px}}
.summary{{margin-top:16px;padding:12px 14px;background:#0d1117;border-radius:8px;border-left:3px solid var(--blue);font-size:14px}}
.chip{{display:inline-block;padding:2px 9px;margin:2px 4px 2px 0;background:#21313f;color:var(--blue);border-radius:11px;font-size:12px}}
.stats{{display:flex;gap:12px;flex-wrap:wrap;margin:20px 0}}
.stat{{flex:1;min-width:92px;background:var(--card);border:1px solid var(--bd);border-radius:9px;padding:12px;text-align:center}}
.stat b{{display:block;font-size:24px;color:var(--acc)}} .stat span{{font-size:12px;color:var(--mut)}}
.s-total b{{color:var(--blue)}}
.bar{{position:sticky;top:0;z-index:20;background:rgba(15,20,25,.94);backdrop-filter:blur(8px);
border-bottom:1px solid var(--bd);padding:11px 0;margin-bottom:18px;display:flex;gap:7px;flex-wrap:wrap;align-items:center}}
.fbtn,.abtn{{background:var(--card2);border:1px solid var(--bd);color:var(--mut);padding:5px 12px;border-radius:16px;font-size:13px;cursor:pointer}}
.fbtn:hover,.abtn:hover{{color:var(--fg);border-color:var(--acc)}}
.fbtn.on{{background:var(--acc);color:#08170c;border-color:var(--acc);font-weight:600}}
.sep{{width:1px;height:20px;background:var(--bd);margin:0 5px}}
.abtn{{margin-left:auto}}
.card,.sec{{margin-bottom:26px}}
.card{{background:var(--card);border:1px solid var(--bd);border-radius:11px;padding:20px 22px}}
.s-desc{{color:var(--mut);font-size:13px;margin:-6px 0 14px}}
.q{{background:var(--card);border:1px solid var(--bd);border-left:4px solid var(--bd);border-radius:10px;margin-bottom:14px;overflow:hidden}}
.q.d-easy{{border-left-color:var(--acc)}} .q.d-mid{{border-left-color:var(--blue)}}
.q.d-hard{{border-left-color:var(--red)}} .q.d-open{{border-left-color:var(--pur)}}
.q-head{{display:grid;grid-template-columns:auto 1fr auto auto;gap:12px;align-items:start;padding:15px 18px;cursor:pointer}}
.q-head:hover{{background:#1c242d}}
.q-id{{font:600 13px/1.7 ui-monospace,Menlo,monospace;color:var(--mut);padding-top:1px}}
.q-title{{font-size:15.5px;font-weight:600}}
.q-tags{{display:flex;gap:5px;flex-wrap:wrap;justify-content:flex-end}}
.tag{{font-size:11px;padding:2px 8px;border-radius:10px;white-space:nowrap;background:#222b35;color:var(--mut)}}
.tag.d-easy{{background:#123020;color:var(--acc)}} .tag.d-mid{{background:#11263d;color:var(--blue)}}
.tag.d-hard{{background:#3a1518;color:var(--red)}} .tag.d-open{{background:#2b1f3d;color:var(--pur)}}
.t-anchor{{background:#332a12;color:var(--org)}}
.caret{{color:var(--mut);transition:.2s}} .q.open .caret{{transform:rotate(180deg)}}
.q-body{{display:none;padding:0 18px 16px}} .q.open .q-body{{display:block}}
.blk{{margin:12px 0;padding:12px 14px;background:#0d1117;border-radius:8px;border-left:3px solid var(--bd)}}
.b-intent{{border-left-color:var(--org);margin:0 18px 12px;font-size:13.5px;color:#c9d1d9}}
.b-key{{border-left-color:var(--acc)}} .b-ans{{border-left-color:var(--blue)}}
.b-follow{{border-left-color:var(--pur)}} .b-bonus{{border-left-color:var(--acc)}}
.b-red{{border-left-color:var(--red)}} .b-note{{border-left-color:#6e7681}}
.blk p{{margin:6px 0}} .blk ul,.blk ol{{margin:6px 0;padding-left:22px}} .blk li{{margin:4px 0}}
ul.ck{{list-style:none;padding-left:2px}} ul.ck label{{display:flex;gap:8px;cursor:pointer;align-items:flex-start}}
ul.ck input{{margin-top:6px;accent-color:var(--acc)}}
code{{background:#22272e;padding:1px 5px;border-radius:4px;font:13px ui-monospace,Menlo,monospace;color:#79c0ff}}
pre.code{{background:#010409;border:1px solid var(--bd);border-radius:7px;padding:12px;overflow-x:auto;margin:8px 0}}
pre.code code{{background:none;padding:0;color:#c9d1d9;line-height:1.6}}
.tbl{{width:100%;border-collapse:collapse;margin:8px 0;font-size:13.5px}}
.tbl th,.tbl td{{border:1px solid var(--bd);padding:7px 10px;text-align:left;vertical-align:top}}
.tbl th{{background:#0d1117;color:var(--mut);font-weight:600}}
.mono{{font-family:ui-monospace,Menlo,monospace;color:var(--org)}}
.quote{{color:#a5b3c0;font-style:italic;max-width:290px}}
textarea{{width:100%;min-height:62px;background:#010409;border:1px solid var(--bd);border-radius:6px;
color:var(--fg);padding:9px;font:14px/1.6 inherit;resize:vertical;margin-top:7px}}
textarea.big{{min-height:110px}}
.rate,.concl{{display:flex;gap:8px;flex-wrap:wrap;align-items:center;font-size:13px;color:var(--mut)}}
.rate label,.sc{{display:inline-flex;gap:4px;align-items:center;cursor:pointer;background:#1a222b;
padding:3px 10px;border-radius:12px;border:1px solid var(--bd)}}
.rate input,.sc input{{accent-color:var(--blue)}}
/* ===== 持久化与汇总 UI ===== */
.tools{{display:flex;gap:7px;flex-wrap:wrap;align-items:center;
  background:var(--card);border:1px solid var(--bd);border-radius:9px;
  padding:10px 12px;margin-bottom:18px}}
.tools input[type=text]{{background:#010409;border:1px solid var(--bd);
  border-radius:6px;color:var(--fg);padding:5px 9px;font-size:13px;width:150px}}
#saveState{{margin-left:auto;font-size:12.5px;color:var(--acc);white-space:nowrap}}
#saveState.warn{{color:var(--org)}} #saveState.err{{color:var(--red)}}
.mini{{background:transparent;border:1px solid var(--bd);color:var(--mut);
  border-radius:10px;font-size:11px;padding:1px 8px;cursor:pointer;margin-left:6px}}
.mini:hover{{color:var(--red);border-color:var(--red)}}
#sumbar{{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));
  gap:10px;margin-bottom:18px}}
#sumbar .cell{{background:var(--card);border:1px solid var(--bd);
  border-radius:9px;padding:11px 13px}}
#sumbar .cell label{{display:block;font-size:11.5px;color:var(--mut);margin-bottom:3px}}
#sumbar .cell b{{font-size:19px}}
#sumbar .cell b.big{{font-size:23px;color:var(--blue)}}
.vd-a{{color:var(--acc)}} .vd-b{{color:var(--blue)}}
.vd-c{{color:var(--org)}} .vd-d{{color:var(--red)}}
.dist span{{display:inline-block;margin-right:8px;font-size:13px}}
@media print{{ .tools{{display:none}} #sumbar .cell{{border:1px solid #bbb;background:#fff}} }}
/* 新增块 */
.b-atk{{border-left-color:var(--red)}} .b-def{{border-left-color:var(--acc)}}
.b-hands{{border-left-color:var(--pur)}} .b-refs{{border-left-color:#6e7681}}
.b-tool{{border-left-color:#6e7681}}
.blk h5 em{{font-style:normal;color:#6e7681;font-size:11.5px;margin-left:4px}}
.chip.ref{{background:#2a2118;color:var(--org)}}
.t-kind{{background:#1d2b33;color:#79c0ff}} .t-hands{{background:#2b1f3d;color:var(--pur)}}
.warnbar{{margin:0 18px 12px;padding:7px 12px;background:#2a1a12;border:1px solid #5a3a1a;
  border-radius:7px;color:var(--org);font-size:12.5px}}

/* 总结面板 */
#sumry{{background:var(--card);border:1px solid var(--bd);border-radius:11px;
  padding:20px 22px;margin-bottom:26px}}
#sumry .row{{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:14px}}
#sumry h3{{font-size:14px;margin:16px 0 6px;display:flex;align-items:center;gap:7px}}
#sumry h3 span{{font-size:11.5px;color:var(--mut);font-weight:400}}
#sumry textarea{{min-height:110px;font-size:13.5px;line-height:1.7}}
#sumry .hint{{font-size:12px;color:var(--mut);margin:0 0 12px}}
.dot{{width:9px;height:9px;border-radius:50%;display:inline-block}}
.dot.g{{background:var(--acc)}} .dot.r{{background:var(--red)}} .dot.o{{background:var(--org)}}
@media print{{ #sumry{{page-break-before:always;border:1px solid #bbb;background:#fff}}
  #sumry textarea{{border:1px solid #ccc;background:#fff;color:#000;min-height:auto}} }}
footer{{text-align:center;color:var(--mut);font-size:12px;margin-top:40px;border-top:1px solid var(--bd);padding-top:16px}}
@media print{{
 body{{background:#fff;color:#000;font-size:11.5pt}}
 .bar{{display:none}} .q-body{{display:block!important}} .caret{{display:none}}
 .q,.card,.hero{{border:1px solid #bbb;background:#fff;break-inside:avoid;page-break-inside:avoid}}
 .blk{{background:#f6f8fa;border-left-width:3px}} h2{{color:#000}}
 code,pre.code{{background:#f0f2f4;color:#000;border-color:#ccc}}
 .stat b{{color:#000}} .q-title{{color:#000}} .no-break{{page-break-before:always}}
}}
{track_css}</style></head><body><div class="wrap">

<div class="hero">
  <h1>{candidate} · 面试评估手册</h1>
  <div class="sub">{position}　|　{track_label}　|　基于简历实习经历与项目经验定制</div>
  <div class="metas">{meta_html}</div>
  <div class="summary"><b>候选人画像：</b>{summary}<div style="margin-top:8px">{focus}</div></div>
</div>

<div class="stats">{stats}</div>

<div class="tools">
  <label style="font-size:13px;color:var(--mut)">面试官</label>
  <input type="text" data-k="interviewer" placeholder="姓名">
  <input type="text" data-k="round" placeholder="轮次 如 一面" style="width:100px">
  <span class="sep"></span>
  <button class="fbtn" onclick="expJson()">⬇ 导出 JSON</button>
  <button class="fbtn" onclick="expMd()">⬇ 导出 Markdown</button>
  <button class="fbtn" onclick="document.getElementById('imp').click()">⬆ 导入 JSON</button>
  <input type="file" id="imp" accept=".json" style="display:none" onchange="impJson(this)">
  <button class="fbtn" onclick="wipe()">🗑 清空本次</button>
  <span id="saveState">—</span>
</div>

<div id="sumbar">
  <div class="cell"><label>评级进度</label><b id="sProg">0 / 0</b></div>
  <div class="cell"><label>等级分布</label><b class="dist" id="sDist" style="font-size:13px">—</b></div>
  <div class="cell"><label>要点勾选率</label><b id="sKp">0%</b></div>
  <div class="cell"><label>加权得分</label><b class="big" id="sScore">—</b></div>
  <div class="cell"><label>建议结论</label><b id="sVerdict" style="font-size:15px">—</b></div>
</div>

<div class="bar">{filters}
  <button class="abtn" onclick="all(1)">展开全部</button>
  <button class="abtn" onclick="all(0)" style="margin-left:0">收起全部</button>
  <button class="abtn" onclick="window.print()" style="margin-left:0">打印 / PDF</button>
  <button class="fbtn" data-f="__unrated">仅未评级</button>
</div>

{anchors}
{sections}
{scorecard}

<section id="sumry" class="no-break">
  <h2>面试总结（自动归纳 · 可编辑）</h2>
  <p class="hint">点击「生成/刷新」将依据评级、要点勾选、红旗与加分项命中、笔记疑点标记、
  评分卡维度分自动归纳，每条结论附题号证据。生成结果可直接编辑，编辑内容会自动保存并随导出一起输出。</p>
  <div class="row">
    <button class="fbtn on" onclick="genSum('replace')">⟳ 生成 / 刷新（覆盖）</button>
    <button class="fbtn" onclick="genSum('append')">＋ 追加到现有</button>
    <button class="fbtn" onclick="copySum()">⧉ 复制全文</button>
    <span id="sumState" style="font-size:12px;color:var(--mut)"></span>
  </div>
  <h3><span class="dot g"></span>优势 <span>Strengths</span></h3>
  <textarea data-k="sum_pros" placeholder="点击上方按钮自动生成，或手动填写…"></textarea>
  <h3><span class="dot r"></span>劣势与风险 <span>Weaknesses &amp; Risks</span></h3>
  <textarea data-k="sum_cons" placeholder="…"></textarea>
  <h3><span class="dot o"></span>补充说明 <span>Notes · 疑点 / 未覆盖 / 级别校准 / 下一轮建议</span></h3>
  <textarea data-k="sum_notes" placeholder="…"></textarea>
</section>


<footer>生成于 {gen}　·　答案仅供面试官参考，请结合候选人实际项目上下文灵活追问</footer>
</div>{script}</body></html>"""


SCRIPT = r"""<script>
/* ===================== 常量 ===================== */
var SKEY='ILV3::__SKEY__', CAND=__CAND__, POS=__POS__, IDATE=__DATE__,
    LEVEL=__LEVEL__, TRACK=__TRACK__, DOMAINS_ALL=__DOMAINS__;
var GV={A:5,B:4,C:3,D:2,E:1};
var okLS=true;
try{ localStorage.setItem('__t','1'); localStorage.removeItem('__t'); }catch(e){ okLS=false; }

/* ===================== 基础工具 ===================== */
function $(s,r){return (r||document).querySelector(s)}
function $$(s,r){return [].slice.call((r||document).querySelectorAll(s))}
function val(k){var e=$('[data-k="'+k+'"]');return e?e.value:''}
function pick(n){var c=$('input[name="'+n+'"]:checked');return c?c.value:''}
function tog(h){h.parentElement.classList.toggle('open')}
function all(o){$$('.q').forEach(function(q){if(q.style.display!=='none')q.classList.toggle('open',!!o)})}
function rated(q){return !!$('.rate input[type=radio]:checked',q)}
function clr(name){$$('input[name="'+name+'"]').forEach(function(r){r.checked=false});save()}
function uniq(a){return a.filter(function(x,i){return a.indexOf(x)===i})}
function grp(arr,key){var m={};arr.forEach(function(x){var k=x[key]||'—';(m[k]=m[k]||[]).push(x)});return m}

/* ===================== 筛选 ===================== */
$$('.fbtn[data-f]').forEach(function(b){
  b.onclick=function(){
    $$('.fbtn[data-f]').forEach(function(x){x.classList.remove('on')});
    b.classList.add('on');
    var f=b.dataset.f;
    $$('.q').forEach(function(q){
      var hit = f==='all' ? true : f==='__unrated' ? !rated(q)
        : (q.dataset.diff===f||q.dataset.domain===f||f.indexOf(q.dataset.domain+' (')===0);
      q.style.display=hit?'':'none';
    });
    $$('.sec').forEach(function(s){
      s.style.display=$$('.q:not([style*="none"])',s).length?'':'none';
    });
  };
});

/* ===================== 采集 / 恢复 / 保存 ===================== */
function collect(){
  var d={v:3,ts:Date.now(),candidate:CAND,position:POS,date:IDATE,track:TRACK,fields:{}};
  $$('[data-k]').forEach(function(el){ d.fields[el.dataset.k]=(el.type==='checkbox')?el.checked:el.value; });
  $$('input[type=radio]:checked').forEach(function(r){ d.fields[r.name]=r.value; });
  return d;
}
function restore(d){
  if(!d||!d.fields) return;
  Object.keys(d.fields).forEach(function(k){
    var v=d.fields[k], rs=$$('input[type=radio][name="'+k+'"]');
    if(rs.length){ rs.forEach(function(r){ if(r.value===v) r.checked=true; }); return; }
    var el=$('[data-k="'+k+'"]'); if(!el) return;
    if(el.type==='checkbox') el.checked=!!v; else el.value=v;
  });
  sum();
}
var _t=null;
function save(){
  sum();
  if(!okLS){ st('⚠ 本地存储不可用，请随时导出 JSON','err'); return; }
  clearTimeout(_t);
  _t=setTimeout(function(){
    try{ localStorage.setItem(SKEY,JSON.stringify(collect()));
         st('● 已保存 '+new Date().toLocaleTimeString('zh-CN'),''); }
    catch(e){ st('⚠ 保存失败：'+e.name+'，请导出 JSON','err'); }
  },400);
}
function st(t,c){var s=$('#saveState');s.textContent=t;s.className=c||'';}
document.addEventListener('input',function(e){if(e.target.matches('[data-k],input[type=radio]'))save()});
document.addEventListener('change',function(e){if(e.target.matches('[data-k],input[type=radio]'))save()});

/* ===================== 数据抽取 ===================== */
function scan(){
  return $$('.q').map(function(q){
    var id=q.dataset.qid;
    var kps=$$('ul.ck input[type=checkbox]',$('.b-key',q)||document.createElement('div'));
    var kpHit=kps.filter(function(c){return c.checked}).length;
    var rf=$$('input[data-rf]:checked',q).map(function(c){return c.parentElement.querySelector('span').textContent.trim()});
    var bn=$$('input[data-bn]:checked',q).map(function(c){return c.parentElement.querySelector('span').textContent.trim()});
    var ho=$$('.b-hands input[type=checkbox]',q);
    return {
      id:id, diff:q.dataset.diff, domain:q.dataset.domain, kind:q.dataset.kind||'',
      anchor:q.dataset.anchor||'', hands:q.dataset.hands==='1', ethics:q.dataset.ethics==='1',
      grade:pick('r_'+id), title:$('.q-title',q).textContent.trim(),
      kpN:kps.length, kpHit:kpHit, kpRate:kps.length?kpHit/kps.length:null,
      rf:rf, bn:bn, note:val('note_'+id),
      hoN:ho.length, hoHit:ho.filter(function(c){return c.checked}).length
    };
  });
}
function scRows(){
  return $$('#sc-card tbody tr').map(function(tr){
    var c=$('input[type=radio]:checked',tr);
    return {dim:tr.querySelectorAll('td')[0].textContent.trim(),
            w:parseFloat(tr.dataset.w||0), v:c?parseFloat(c.value):null};
  });
}

/* ===================== 顶部汇总 ===================== */
function sum(){
  var Q=scan(), total=Q.length, dist={A:0,B:0,C:0,D:0,E:0}, r=0;
  Q.forEach(function(x){ if(x.grade){ r++; dist[x.grade]++; } });
  $('#sProg').textContent=r+' / '+total;
  $('#sDist').innerHTML=['A','B','C','D','E'].map(function(g){return '<span>'+g+':'+dist[g]+'</span>'}).join('');
  var kn=0,kh=0; Q.forEach(function(x){kn+=x.kpN;kh+=x.kpHit;});
  $('#sKp').textContent=(kn?Math.round(kh*100/kn):0)+'% ('+kh+'/'+kn+')';
  var ws=0,vs=0; scRows().forEach(function(d){ if(d.v&&d.w){ws+=d.w;vs+=d.w*d.v;} });
  var se=$('#sScore'), ve=$('#sVerdict');
  if(!ws){ se.textContent='—'; ve.textContent='—'; ve.className=''; return; }
  var s=vs/ws, v, cl;
  if(s>=4.0){v='强烈推荐';cl='vd-a'}else if(s>=3.4){v='推荐';cl='vd-b'}
  else if(s>=2.8){v='待定/加面';cl='vd-c'}else{v='不推荐';cl='vd-d'}
  se.textContent=s.toFixed(2); ve.textContent=v+'（已评 '+ws+'% 权重）'; ve.className=cl;
}

/* ===================== 总结归纳引擎 ===================== */
function tagQ(x){return x.id+'('+(x.grade||'未评')+')'}

function buildPros(Q,SC){
  var L=[], done=$$('.q').filter(function(q){return rated(q)}).length;
  if(!done) return ['（尚无评级数据，请先完成逐题评级）'];

  var A=Q.filter(function(x){return x.grade==='A'});
  var byDom=grp(A,'domain');
  Object.keys(byDom).forEach(function(d){
    L.push('【'+d+'】表现突出：'+byDom[d].map(tagQ).join('、'));
  });

  var hard=Q.filter(function(x){return (x.diff==='困难'||x.diff==='开放')&&(x.grade==='A'||x.grade==='B')});
  if(hard.length) L.push('能应对高难度问题：'+hard.map(function(x){return x.id+'('+x.diff+','+x.grade+')'}).join('、'));

  var full=Q.filter(function(x){return x.kpRate!==null&&x.kpRate>=0.8&&(x.grade==='A'||x.grade==='B')});
  if(full.length) L.push('回答完整度高（得分要点命中 ≥80%）：'
    +full.map(function(x){return x.id+' '+x.kpHit+'/'+x.kpN}).join('、'));

  var bn=[]; Q.forEach(function(x){ x.bn.forEach(function(b){ bn.push(b+'('+x.id+')') }); });
  if(bn.length) L.push('主动提及超预期内容：'+uniq(bn).join('；'));

  var ho=Q.filter(function(x){return x.hands&&(x.grade==='A'||x.grade==='B')});
  if(ho.length) L.push('上机实操表现良好：'+ho.map(function(x){
    return x.id+(x.hoN?'（过程项 '+x.hoHit+'/'+x.hoN+'）':'')}).join('、'));

  if(TRACK==='security'||TRACK==='iot-security'){
    var atk=Q.filter(function(x){return /攻击/.test(x.kind)&&x.grade}),
        def=Q.filter(function(x){return /防御|检测|取证/.test(x.kind)&&x.grade});
    var avg=function(a){return a.length?a.reduce(function(s,x){return s+GV[x.grade]},0)/a.length:0};
    if(atk.length&&def.length&&avg(atk)>=4&&avg(def)>=4)
      L.push('攻防对称：攻击面与检测/防御题均达 B 以上（攻 '+avg(atk).toFixed(1)+' / 防 '+avg(def).toFixed(1)+'），具备纵深视角');
  }

  var hi=SC.filter(function(d){return d.v>=4});
  if(hi.length) L.push('评分卡高分维度：'+hi.map(function(d){return d.dim+' '+d.v+'/5'}).join('、'));

  var mk=[]; Q.forEach(function(x){
    (x.note||'').split('\n').forEach(function(ln){
      if(ln.indexOf('+亮点')>=0) mk.push(x.id+'：'+ln.replace(/\+亮点/g,'').trim());
    });
  });
  if(mk.length) L.push('现场亮点记录：'+mk.join('；'));

  return L.length?L:['（本轮未记录到明显优势项，建议复核评级是否偏保守）'];
}

function buildCons(Q,SC){
  var S=[],M=[],W=[];

  var E=Q.filter(function(x){return x.grade==='E'});
  if(E.length) S.push('出现原理性错误：'+E.map(function(x){return x.id+'「'+x.title.slice(0,24)+'…」'}).join('、'));

  var rf=[]; Q.forEach(function(x){ x.rf.forEach(function(f){ rf.push(f+'（'+x.id+'）') }); });
  if(rf.length) S.push('命中红旗信号 '+rf.length+' 项：'+rf.join('；'));

  var eth=Q.filter(function(x){return x.ethics&&x.grade&&GV[x.grade]<=3});
  var ethNote=Q.filter(function(x){return (x.note||'').indexOf('!伦理')>=0});
  if(eth.length||ethNote.length)
    S.push('职业伦理/合规认知不足：'+uniq(eth.concat(ethNote).map(tagQ)).join('、')+'，建议慎重并在终面复核');

  var base=Q.filter(function(x){return x.diff==='基础'&&x.grade&&GV[x.grade]<=3});
  if(base.length) M.push('基础不牢（基础难度题未答透）：'+base.map(tagQ).join('、'));

  if(TRACK==='security'||TRACK==='iot-security'){
    var avg=function(a){return a.length?a.reduce(function(s,x){return s+GV[x.grade]},0)/a.length:0};
    var atk=Q.filter(function(x){return /攻击/.test(x.kind)&&x.grade}),
        def=Q.filter(function(x){return /防御|检测|取证/.test(x.kind)&&x.grade});
    if(atk.length&&def.length&&avg(atk)-avg(def)>=1)
      M.push('攻防不对称：攻击面均分 '+avg(atk).toFixed(1)+' 但防御/检测仅 '+avg(def).toFixed(1)
             +'，偏工具型选手，落地防护能力待验证');
    if(!atk.length&&def.length&&avg(def)>=4)
      W.push('未考察攻击面题目，对抗视角是否具备尚不可判定');
  }

  var byDom=grp(Q.filter(function(x){return x.grade}),'domain');
  Object.keys(byDom).forEach(function(d){
    var a=byDom[d];
    if(a.length>=2&&a.every(function(x){return GV[x.grade]<=3}))
      M.push('【'+d+'】整体停留在概念层：'+a.map(tagQ).join('、'));
  });

  var D=Q.filter(function(x){return x.grade==='D'});
  if(D.length) M.push('回答空洞或与简历自相矛盾：'+D.map(tagQ).join('、'));

  var hoBad=Q.filter(function(x){return x.hands&&x.grade&&GV[x.grade]<=3});
  if(hoBad.length) M.push('上机实操受阻：'+hoBad.map(function(x){
    return x.id+(x.hoN?'（过程项仅 '+x.hoHit+'/'+x.hoN+'）':'')}).join('、'));

  var low=Q.filter(function(x){return x.kpRate!==null&&x.kpN>=3&&x.kpRate<=0.3&&x.grade});
  if(low.length) W.push('得分要点命中率低（≤30%）：'+low.map(function(x){
    return x.id+' '+x.kpHit+'/'+x.kpN}).join('、'));

  var lo=SC.filter(function(d){return d.v&&d.v<=2});
  if(lo.length) W.push('评分卡低分维度：'+lo.map(function(d){return d.dim+' '+d.v+'/5'}).join('、'));

  var out=[];
  if(S.length) out=out.concat(S.map(function(x){return '[严重] '+x}));
  if(M.length) out=out.concat(M.map(function(x){return '[中等] '+x}));
  if(W.length) out=out.concat(W.map(function(x){return '[轻微] '+x}));
  return out.length?out:['（本轮未记录到明显短板；若评级集中于 A/B，请确认题目难度是否匹配目标级别）'];
}

function buildNotes(Q,SC){
  var L=[], done=Q.filter(function(x){return x.grade});

  if(done.length>=4){
    var h=Math.ceil(done.length/2);
    var f=done.slice(0,h), b=done.slice(h);
    var av=function(a){return a.reduce(function(s,x){return s+GV[x.grade]},0)/a.length};
    var d=av(b)-av(f);
    L.push('过程走势：前段均分 '+av(f).toFixed(1)+' → 后段 '+av(b).toFixed(1)
      +(d>=0.5?'，渐入佳境，热场后表现提升，建议给足铺垫时间'
        :d<=-0.5?'，前松后紧，越深入越吃力，知识深度存在天花板'
        :'，全程表现平稳'));
  }

  var flags={'?数据':'量化指标未澄清','?职责':'个人贡献边界不清','?深度':'表述像背诵、深度可疑'};
  Object.keys(flags).forEach(function(k){
    var hit=[]; Q.forEach(function(x){
      (x.note||'').split('\n').forEach(function(ln){
        if(ln.indexOf(k)>=0) hit.push(x.id+'：'+ln.split(k).join('').trim());
      });
    });
    if(hit.length) L.push('简历疑点【'+flags[k]+'】'+hit.join('；'));
  });

  var un=Q.filter(function(x){return !x.grade});
  if(un.length) L.push('本轮未覆盖（计划内未问到）'+un.length+' 题：'+un.map(function(x){
    return x.id+'/'+x.domain}).join('、'));

  var covered=uniq(Q.map(function(x){return x.domain}));
  var miss=DOMAINS_ALL.filter(function(d){
    return !covered.some(function(c){return c.indexOf(d)>=0||d.indexOf(c)>=0});
  });
  if(miss.length) L.push('题集本身未涉及的知识域：'+miss.join('、')+'（如为岗位必需，建议加面补测）');

  var byA=grp(Q.filter(function(x){return x.anchor}),'anchor');
  var av2=function(a){var g=a.filter(function(x){return x.grade});
    return g.length?g.reduce(function(s,x){return s+GV[x.grade]},0)/g.length:null};
  var lines=[];
  Object.keys(byA).sort().forEach(function(k){
    var m=av2(byA[k]);
    lines.push(k+' '+(m===null?'未验证'
      :m>=4?'已证实（均分 '+m.toFixed(1)+'）'
      :m>=3?'部分证实（'+m.toFixed(1)+'）'
      :'未能证实（'+m.toFixed(1)+'，存在夸大可能）'));
  });
  if(lines.length) L.push('简历锚点验证：'+lines.join('｜'));

  if(done.length>=5){
    var g=function(f){var a=done.filter(f);return a.length?a.reduce(function(s,x){return s+GV[x.grade]},0)/a.length:null};
    var b=g(function(x){return x.diff==='基础'}), hd=g(function(x){return x.diff==='困难'||x.diff==='开放'});
    var whole=g(function(){return true});
    var pic = whole>=4.2?'资深（可独立主导设计）' : whole>=3.5?'熟练（可独立负责模块）'
            : whole>=2.8?'初级偏上（需指导）' : '入门（需系统带教）';
    var s='级别校准：简历声称「'+(LEVEL||'未标注')+'」，本轮实测整体均分 '+whole.toFixed(1)+'，画像更接近 '+pic;
    if(b!==null&&hd!==null){
      if(hd-b>=1) s+='；异常信号：困难题('+hd.toFixed(1)+')显著优于基础题('+b.toFixed(1)+')，需排查是否针对性背题';
      else if(b-hd>=1.5) s+='；深度断层：基础扎实('+b.toFixed(1)+')但困难题('+hd.toFixed(1)+')明显吃力，适合执行层而非设计层';
    }
    L.push(s);
  }

  var ws=SC.filter(function(d){return d.v}).reduce(function(s,d){return s+d.w},0);
  var tw=SC.reduce(function(s,d){return s+d.w},0);
  if(tw&&ws<tw) L.push('评分卡完成度 '+ws+'/'+tw+'%，未评维度：'
    +SC.filter(function(d){return !d.v}).map(function(d){return d.dim}).join('、'));

  var nx=uniq([].concat(
    Object.keys(grp(Q.filter(function(x){return x.grade&&GV[x.grade]<=3}),'domain')),
    miss,
    un.length?['本轮未问到的 '+un.length+' 题']:[]
  ));
  if(nx.length) L.push('建议下一轮重点考察：'+nx.join('、'));

  return L.length?L:['（暂无补充说明）'];
}

function genSum(mode){
  var Q=scan(), SC=scRows();
  var map={sum_pros:buildPros(Q,SC), sum_cons:buildCons(Q,SC), sum_notes:buildNotes(Q,SC)};
  Object.keys(map).forEach(function(k){
    var el=$('[data-k="'+k+'"]'), txt=map[k].map(function(x){return '- '+x}).join('\n');
    if(mode==='append'&&el.value.trim())
      el.value=el.value.replace(/\s+$/,'')+'\n\n--- 自动归纳 '+new Date().toLocaleTimeString('zh-CN')+' ---\n'+txt;
    else el.value=txt;
  });
  $('#sumState').textContent='已于 '+new Date().toLocaleTimeString('zh-CN')+' 归纳（请人工复核后定稿）';
  save();
}
function copySum(){
  var t='## 优势\n'+val('sum_pros')+'\n\n## 劣势与风险\n'+val('sum_cons')
       +'\n\n## 补充说明\n'+val('sum_notes');
  if(navigator.clipboard) navigator.clipboard.writeText(t).then(function(){$('#sumState').textContent='已复制到剪贴板'});
  else { var a=$('[data-k="sum_pros"]'); a.focus(); $('#sumState').textContent='当前环境不支持自动复制，请手动选择'; }
}

/* ===================== 导入导出 ===================== */
function fname(e){return '面评_'+CAND+'_'+(IDATE||'').replace(/-/g,'')+'.'+e}
function dl(t,n,m){var b=new Blob([t],{type:m||'text/plain;charset=utf-8'});
  var a=document.createElement('a');a.href=URL.createObjectURL(b);a.download=n;a.click();
  setTimeout(function(){URL.revokeObjectURL(a.href)},1000);}
function expJson(){
  var d=collect();
  d.summary={pros:val('sum_pros'),cons:val('sum_cons'),notes:val('sum_notes')};
  d.result={score:$('#sScore').textContent,suggest:$('#sVerdict').textContent,
            final:pick('final'),progress:$('#sProg').textContent,kp:$('#sKp').textContent};
  dl(JSON.stringify(d,null,2),fname('json'),'application/json');
}
function impJson(inp){
  var f=inp.files[0]; if(!f) return;
  var fr=new FileReader();
  fr.onload=function(){
    try{ var d=JSON.parse(fr.result);
      if(d.candidate&&d.candidate!==CAND&&!confirm('该记录属于「'+d.candidate+'」，仍要导入？')) return;
      restore(d); save(); alert('已导入 '+Object.keys(d.fields||{}).length+' 项记录');
    }catch(e){ alert('导入失败：文件格式不正确'); }
  };
  fr.readAsText(f); inp.value='';
}
function expMd(){
  var Q=scan(), m=[];
  m.push('# 面试评估报告 · '+CAND+' · '+POS);
  m.push('');
  m.push('| 项 | 内容 |');
  m.push('|---|---|');
  m.push('| 面试官 | '+(val('interviewer')||'—')+' |');
  m.push('| 轮次 / 日期 | '+(val('round')||'—')+' / '+IDATE+' |');
  m.push('| 简历声称级别 | '+(LEVEL||'—')+' |');
  m.push('| 评级进度 | '+$('#sProg').textContent+'　等级分布 '+$('#sDist').textContent+' |');
  m.push('| 要点勾选率 | '+$('#sKp').textContent+' |');
  m.push('| 加权得分 | **'+$('#sScore').textContent+'** |');
  m.push('| 系统建议 | '+$('#sVerdict').textContent+' |');
  m.push('| 面试官结论 | **'+(pick('final')||'未填')+'** |');
  m.push('');
  m.push('## 一、优势'); m.push(val('sum_pros')||'（未填写）');
  m.push(''); m.push('## 二、劣势与风险'); m.push(val('sum_cons')||'（未填写）');
  m.push(''); m.push('## 三、补充说明'); m.push(val('sum_notes')||'（未填写）');
  m.push(''); m.push('## 四、评分卡');
  m.push('| 维度 | 权重 | 评分 |'); m.push('|---|---|---|');
  scRows().forEach(function(d){ m.push('| '+d.dim+' | '+d.w+'% | '+(d.v||'—')+' |'); });
  m.push(''); m.push('## 五、总体评价'); m.push(val('final_note')||'（未填写）');
  m.push(''); m.push('## 六、逐题记录');
  $$('.sec').forEach(function(sec){
    var qq=$$('.q',sec); if(!qq.length) return;
    m.push(''); m.push('### '+$('h2',sec).textContent);
    qq.forEach(function(el){
      var x=Q.filter(function(y){return y.id===el.dataset.qid})[0]; if(!x) return;
      m.push('');
      m.push('**['+(x.grade||'未评')+'] '+x.id+'** `'+x.diff+'/'+x.domain
             +(x.kind?'/'+x.kind:'')+(x.anchor?'/'+x.anchor:'')+'`　'+x.title);
      if(x.kpN) m.push('- 要点命中：'+x.kpHit+'/'+x.kpN);
      if(x.bn.length) m.push('- 加分项：'+x.bn.join('；'));
      if(x.rf.length) m.push('- ⚠ 红旗：'+x.rf.join('；'));
      if(x.hoN) m.push('- 上机过程项：'+x.hoHit+'/'+x.hoN);
      if(x.note&&x.note.trim()) m.push('- 记录：'+x.note.trim().replace(/\n/g,' / '));
    });
  });
  m.push(''); m.push('---'); m.push('> 优势/劣势/补充说明由规则引擎依据评级与勾选自动归纳，已经面试官复核。');
  dl(m.join('\n'),fname('md'),'text/markdown;charset=utf-8');
}
function wipe(){
  if(!confirm('将清空全部评级、勾选、笔记与总结，无法撤销。建议先导出 JSON。继续？')) return;
  try{ localStorage.removeItem(SKEY); }catch(e){}
  $$('[data-k]').forEach(function(el){ if(el.type==='checkbox')el.checked=false; else el.value=''; });
  $$('input[type=radio]').forEach(function(r){r.checked=false});
  $('#sumState').textContent=''; sum(); st('已清空','warn');
}

/* ===================== 启动 ===================== */
(function(){
  if(okLS){
    var raw=null; try{ raw=localStorage.getItem(SKEY); }catch(e){}
    if(raw){ try{ var d=JSON.parse(raw); restore(d);
        st('● 已恢复上次记录（'+new Date(d.ts).toLocaleString('zh-CN')+'）','warn');
      }catch(e){ st('⚠ 历史记录损坏，已忽略','err'); } }
    else st('● 自动保存已开启','');
  } else st('⚠ 本地存储不可用（隐私模式？）请用「导出 JSON」保存','err');
  sum();
  window.addEventListener('beforeunload',function(e){
    if(!okLS&&$('input[type=radio]:checked')){ e.preventDefault(); e.returnValue=''; }
  });
})();
</script>"""


def render_script(meta: dict, domains_all: list) -> str:
    s = SCRIPT
    repl = {
        "__SKEY__":     session_key(meta),
        "__CAND__":     js_json(meta.get("candidate", "候选人")),
        "__POS__":      js_json(meta.get("position", "")),
        "__DATE__":     js_json(str(meta.get("date", date.today().isoformat()))),
        "__LEVEL__":    js_json(meta.get("level", "")),
        "__TRACK__":    js_json(meta.get("track", "bsp")),
        "__DOMAINS__":  js_json(domains_all),
    }
    for k, v in repl.items():
        s = s.replace(k, v)
    return s


# --------------------------------------------------------------------------
# 渲染
# --------------------------------------------------------------------------
def render_question(q, idx):
    diff = q.get("difficulty", "中")
    dcls = DIFF_CLASS.get(diff, "d-mid")
    domain = q.get("domain", "综合")
    kind = q.get("kind", "")
    qid = q.get("id") or f"Q{idx}"
    is_hands = 1 if q.get("hands_on") else 0
    is_ethics = 1 if (any(h in domain for h in ETHICS_HINT)
                      or any(h in kind for h in ETHICS_HINT)) else 0

    tags = [f'<span class="tag {dcls}">{esc(diff)}</span>',
            f'<span class="tag t-domain">{esc(domain)}</span>']
    if kind:
        tags.append(f'<span class="tag t-kind">{esc(kind)}</span>')
    if q.get("anchor"):
        tags.append(f'<span class="tag t-anchor">锚点 {esc(q["anchor"])}</span>')
    if is_hands:
        tags.append('<span class="tag t-hands">上机</span>')
    if q.get("time_min"):
        tags.append(f'<span class="tag t-time">{esc(q["time_min"])} min</span>')

    head_blocks = []
    if q.get("sensitive"):
        head_blocks.append('<div class="warnbar">⚠ 仅在授权环境下讨论；'
                           '参考答案聚焦原理与防御，不提供可武器化实现</div>')
    if q.get("intent"):
        head_blocks.append(f'<div class="blk b-intent"><h5>考察意图</h5>{md(q["intent"])}</div>')

    body = []
    if q.get("tools"):
        chips = "".join(f'<span class="chip">{esc(t)}</span>' for t in q["tools"])
        body.append(f'<div class="blk b-tool"><h5>涉及工具</h5>{chips}</div>')

    if q.get("key_points"):
        items = "".join(
            f'<li><label><input type="checkbox" data-k="kp_{esc(qid)}_{i}">'
            f'<span>{inline(k)}</span></label></li>'
            for i, k in enumerate(q["key_points"]))
        body.append(f'<div class="blk b-key"><h5>得分要点（逐条打勾）</h5>'
                    f'<ul class="ck">{items}</ul></div>')

    if q.get("answer"):
        body.append(f'<div class="blk b-ans"><h5>参考答案</h5>{md(q["answer"])}</div>')

    if q.get("attack"):
        body.append(f'<div class="blk b-atk"><h5>攻击视角</h5>{md(q["attack"])}</div>')
    if q.get("defense"):
        body.append(f'<div class="blk b-def"><h5>防御与检测（必须成对考察）</h5>'
                    f'{md(q["defense"])}</div>')

    if q.get("code"):
        c = q["code"]
        body.append(f'<div class="blk b-code"><h5>参考代码（{esc(c.get("lang", "c"))}）</h5>'
                    f'<pre class="code"><code>{html.escape(c.get("content", ""))}</code></pre></div>')

    if q.get("hands_on"):
        h = q["hands_on"]
        body.append(
            '<div class="blk b-hands"><h5>上机实操</h5>'
            + (f'<p><b>环境：</b>{inline(h.get("env", ""))}</p>' if h.get("env") else "")
            + (f'<p><b>任务：</b>{inline(h.get("task", ""))}</p>' if h.get("task") else "")
            + (f'<p><b>期望路径：</b>{inline(h.get("expect", ""))}</p>' if h.get("expect") else "")
            + '<div class="rate" style="margin-top:8px">过程评估：'
            + "".join(f'<label><input type="checkbox" data-k="ho_{esc(qid)}_{i}">'
                      f'<span>{n}</span></label>'
                      for i, n in enumerate(["路径合理", "命令熟练", "判断有据", "卡住能自救"]))
            + '</div></div>')

    if q.get("followups"):
        items = "".join(f"<li>{inline(f)}</li>" for f in q["followups"])
        body.append(f'<div class="blk b-follow"><h5>追问链</h5><ol>{items}</ol></div>')

    if q.get("bonus"):
        items = "".join(
            f'<li><label><input type="checkbox" data-k="bn_{esc(qid)}_{i}" data-bn="1">'
            f'<span>{inline(b)}</span></label></li>'
            for i, b in enumerate(q["bonus"]))
        body.append(f'<div class="blk b-bonus"><h5>加分项 <em>（候选人主动提到则勾选）</em></h5>'
                    f'<ul class="ck">{items}</ul></div>')

    if q.get("red_flags"):
        items = "".join(
            f'<li><label><input type="checkbox" data-k="rf_{esc(qid)}_{i}" data-rf="1">'
            f'<span>{inline(r)}</span></label></li>'
            for i, r in enumerate(q["red_flags"]))
        body.append(f'<div class="blk b-red"><h5>红旗信号 <em>（命中则勾选，将计入劣势）</em></h5>'
                    f'<ul class="ck">{items}</ul></div>')

    if q.get("refs"):
        chips = "".join(f'<span class="chip ref">{esc(r)}</span>' for r in q["refs"])
        body.append(f'<div class="blk b-refs"><h5>引用</h5>{chips}</div>')

    body.append(
        '<div class="blk b-note"><h5>现场记录</h5>'
        '<div class="rate">评级：'
        + "".join(f'<label><input type="radio" name="r_{esc(qid)}" value="{g}">'
                  f'<span>{g}</span></label>' for g in "ABCDE")
        + f'<button class="mini" onclick="clr(\'r_{esc(qid)}\')">清除</button></div>'
        + f'<textarea data-k="note_{esc(qid)}" placeholder="回答摘要 / 疑点标记'
          '(?数据 ?职责 ?深度 !伦理 +亮点) / 追问结果…"></textarea></div>')

    return f"""
<article class="q {dcls}" data-qid="{esc(qid)}" data-diff="{esc(diff)}"
         data-domain="{esc(domain)}" data-kind="{esc(kind)}"
         data-anchor="{esc(q.get('anchor', ''))}"
         data-hands="{is_hands}" data-ethics="{is_ethics}" id="{esc(qid)}">
  <header class="q-head" onclick="tog(this)">
    <span class="q-id">{esc(qid)}</span>
    <div class="q-title">{inline(q.get("question", ""))}</div>
    <div class="q-tags">{''.join(tags)}</div>
    <span class="caret">▾</span>
  </header>
  {''.join(head_blocks)}
  <div class="q-body">{''.join(body)}</div>
</article>"""


def build(data):
    # 严格 schema 校验 + 省略 scorecard 时注入按 track 的默认评分卡
    data = normalize_interview(data)
    meta = data.get("meta", {})
    sections = data.get("sections", [])
    anchors = data.get("anchors", [])
    scorecard = data.get("scorecard", [])

    qs = [q for s in sections for q in s.get("questions", [])]
    total = len(qs)
    diff_count = {}
    domains = {}
    for q in qs:
        diff_count[q.get("difficulty", "中")] = diff_count.get(q.get("difficulty", "中"), 0) + 1
        domains[q.get("domain", "综合")] = domains.get(q.get("domain", "综合"), 0) + 1

    stats = "".join(
        f'<div class="stat"><b>{v}</b><span>{esc(k)}</span></div>'
        for k, v in sorted(diff_count.items(), key=lambda x: DIFF_ORDER.get(x[0], 9))
    )
    stats = f'<div class="stat s-total"><b>{total}</b><span>总题数</span></div>' + stats

    filters = '<button class="fbtn on" data-f="all">全部</button>'
    filters += "".join(
        f'<button class="fbtn" data-f="{esc(d)}">{esc(d)}</button>'
        for d in sorted(diff_count, key=lambda x: DIFF_ORDER.get(x, 9))
    )
    filters += '<span class="sep"></span>'
    filters += "".join(
        f'<button class="fbtn" data-f="{esc(d)}">{esc(d)} ({v})</button>'
        for d, v in sorted(domains.items(), key=lambda x: -x[1])
    )

    anchor_rows = "".join(
        f"<tr><td class='mono'>{esc(a.get('id'))}</td><td>{esc(a.get('source'))}</td>"
        f"<td class='quote'>{esc(a.get('quote'))}</td>"
        f"<td>{''.join(f'<span class=chip>{esc(t)}</span>' for t in a.get('tech', []))}</td>"
        f"<td>{esc(a.get('note'))}</td></tr>"
        for a in anchors
    )
    anchor_block = (
        f'<section class="card"><h2>简历技术锚点</h2><table class="tbl">'
        f"<thead><tr><th>ID</th><th>来源</th><th>简历原文</th><th>技术栈</th><th>验证重点</th></tr></thead>"
        f"<tbody>{anchor_rows}</tbody></table></section>"
        if anchors else ""
    )

    sec_html = ""
    n = 0
    for s in sections:
        items = ""
        for q in s.get("questions", []):
            n += 1
            items += render_question(q, n)
        desc = f'<p class="s-desc">{inline(s.get("desc", ""))}</p>' if s.get("desc") else ""
        sec_html += f'<section class="sec"><h2>{esc(s.get("title", ""))}</h2>{desc}{items}</section>'

    sc_rows = "".join(
        f"<tr data-w=\"{esc(d.get('weight', 0))}\">"
        f"<td>{esc(d.get('dim'))}</td><td class='mono'>{esc(d.get('weight'))}%</td>"
        f"<td>" + "".join(
            f'<label class="sc"><input type="radio" name="sc_{i}" value="{v}">'
            f'<span>{v}</span></label>' for v in range(1, 6)
        )
        + f'<button class="mini" onclick="clr(\'sc_{i}\')">清除</button></td></tr>'
        for i, d in enumerate(scorecard)
    )
    sc_block = (
        f'<section class="card no-break" id="sc-card"><h2>综合评分卡</h2>'
        f'<table class="tbl"><thead><tr><th>维度</th><th>权重</th>'
        f'<th>评分 (1–5)</th></tr></thead><tbody>{sc_rows}</tbody></table>'
        f'<div class="concl"><label>总体结论：</label>'
        + "".join(
            f'<label class="sc"><input type="radio" name="final" value="{c}">'
            f'<span>{c}</span></label>'
            for c in ["强烈推荐", "推荐", "待定/加面", "不推荐"]
        )
        + '</div><textarea class="big" data-k="final_note" '
          'placeholder="总体评价、优势、风险、建议下一轮考察点…"></textarea></section>'
        if scorecard else ""
    )

    meta_items = [
        ("候选人", meta.get("candidate", "—")),
        ("应聘岗位", meta.get("position", "嵌入式 Linux 开发工程师")),
        ("级别", meta.get("level", "—")),
        ("面试日期", meta.get("date", date.today().isoformat())),
        ("建议时长", f'{meta.get("duration_min", 60)} 分钟'),
    ]
    meta_html = "".join(f'<div><label>{esc(k)}</label><b>{esc(v)}</b></div>' for k, v in meta_items)
    focus = "".join(f'<span class="chip">{esc(f)}</span>' for f in meta.get("focus", []))

    track = meta.get("track", "bsp")
    domains_all = TRACK_DOMAINS.get(track, TRACK_DOMAINS["bsp"])
    track_labels = {
        "bsp": "嵌入式 Linux 开发方向",
        "security": "Linux 安全方向",
        "iot-security": "IoT / 设备安全方向",
    }
    track_label = track_labels.get(track, track_labels["bsp"])
    # 用独立的 --track 变量做主题色：不覆盖语义化的 --acc（绿=好/易），避免安全轨把"易/得分"染红
    track_css = ":root{--track:%s}" % TRACK_ACCENTS.get(track, TRACK_ACCENTS["bsp"])

    return TEMPLATE.format(
        title=esc(f'{meta.get("candidate", "候选人")} · {meta.get("position", "嵌入式Linux开发")} 面试手册'),
        candidate=esc(meta.get("candidate", "候选人")),
        position=esc(meta.get("position", "嵌入式 Linux 开发工程师")),
        meta_html=meta_html,
        summary=inline(meta.get("resume_summary", "")),
        focus=focus,
        stats=stats,
        filters=filters,
        anchors=anchor_block,
        sections=sec_html,
        scorecard=sc_block,
        gen=date.today().isoformat(),
        skey=session_key(meta),                                  # 新增
        cand_js=js_json(meta.get("candidate", "候选人")),  # 新增
        pos_js=js_json(meta.get("position", "")),          # 新增
        date_js=js_json(str(meta.get("date", date.today().isoformat()))),      # 新增
        script=render_script(meta, domains_all),   # 新增；TEMPLATE 末尾用 {script}
        track_label=esc(track_label),
        track_css=track_css,
    )


def main():
    ap = argparse.ArgumentParser(description="面试题 JSON -> HTML")
    ap.add_argument("json_file")
    ap.add_argument("-o", "--output", default=None)
    a = ap.parse_args()

    try:
        with open(a.json_file, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"❌ 读取 JSON 失败: {e}", file=sys.stderr)
        sys.exit(1)

    try:
        data = normalize_interview(data)
    except SchemaError as e:
        print(f"❌ {e}", file=sys.stderr)
        sys.exit(2)

    out = Path(a.output) if a.output else Path(a.json_file).with_suffix(".html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build(data), encoding="utf-8")

    qs = [q for s in data.get("sections", []) for q in s.get("questions", [])]
    dist = {}
    for q in qs:
        dist[q.get("difficulty", "中")] = dist.get(q.get("difficulty", "中"), 0) + 1
    doms = sorted({q.get("domain", "综合") for q in qs})
    print(f"✅ 已生成: {out}")
    print(f"   题目总数: {len(qs)}   难度分布: {dist}")
    print(f"   覆盖知识域({len(doms)}): {', '.join(doms)}")
    print(f"   记录持久化: localStorage + JSON/Markdown 导出")
    print(f"   总结引擎: 优势/劣势/补充说明 自动归纳（需人工复核）")


if __name__ == "__main__":
    main()
