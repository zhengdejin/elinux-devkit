#!/usr/bin/env node
// build_deck.mjs —— 把 archify explainer 产物拆成 1920×1080 翻页 deck（shared/html-style.md 规范）。
//
// 用法: node build_deck.mjs <explainer.html> <out.deck.html> [--title T] [--no-check] [--allow-overflow]
// 退出码: 0 成功 / 1 溢出或 archify 结构变化 / 2 参数错误
//
// 不依赖第三方包；对 explainer 的 DOM 锚点做前置断言，锚点缺失即报"archify 结构变化"，不静默出坏页。

import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';

const STAGE_W = 1920, STAGE_H = 1080;

// ---------- 解析 ----------

const ANCHORS = [
  ['artifact', /data-archify-artifact="explainer"/],
  ['masthead[data-title]', /<header class="masthead"[^>]*\bdata-title="([^"]*)"/],
  ['#answer', /<section id="answer"[^>]*>/],
  ['section.panel', /<section class="panel (?!answer-panel)[^"]*"[^>]*\bid="([^"]+)"/],
  ['.sources', /<section class="sources"[\s\S]*?<\/section>/],
];

function unescapeHtml(s) {
  return s.replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
}

/** 切出一段 HTML：从 openTag 的结束 `>` 起，按标签名配对花括号式地数开闭，返回 innerHtml。 */
function innerOf(html, start, tagName) {
  const open = /<([a-zA-Z][\w-]*)/.exec(html.slice(start));
  const name = (open && open[1]) || tagName;
  const re = new RegExp(`<(/?)${name}\\b[^>]*>`, 'g');
  re.lastIndex = start;
  let depth = 0, m;
  while ((m = re.exec(html))) {
    depth += m[1] ? -1 : 1;
    if (depth === 0) {
      const openEnd = html.indexOf('>', start) + 1;
      return { inner: html.slice(openEnd, m.index), end: re.lastIndex };
    }
  }
  return null;
}

/** 提取所有 <style> 内容（含 .diagram-preview 内的 scoped 块），用于 deck 自带样式之外的补充。 */
function collectStyles(html) {
  return [...html.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style>/g)].map(m => m[1]).join('\n');
}

/** 按花括号配对剥离 @media(prefers-color-scheme:dark){...} 块（可含一层嵌套）。 */
function stripDarkMedia(css) {
  let out = '', i = 0;
  for (;;) {
    const at = css.indexOf('@media(prefers-color-scheme:dark)', i);
    const at2 = css.indexOf('@media (prefers-color-scheme:dark)', i);
    const hit = at < 0 ? at2 : (at2 < 0 ? at : Math.min(at, at2));
    if (hit < 0) { out += css.slice(i); break; }
    const open = css.indexOf('{', hit);
    let depth = 0, j = open;
    for (; j < css.length; j++) { if (css[j] === '{') depth++; else if (css[j] === '}') { depth--; if (depth === 0) break; } }
    out += css.slice(i, hit);
    i = j + 1;
  }
  return out;
}

/**
 * parseExplainer(html) →
 *   { title, scope, answer, panels:[{ id, title, html, guided }], sources, footnotes, styles }
 */
export function parseExplainer(html) {
  const missing = ANCHORS.filter(([, re]) => !re.test(html)).map(([n]) => n);
  if (missing.length) throw new Error(`archify 结构变化：缺少 ${missing.join('、')}，需更新 build_deck.mjs`);
  const title = unescapeHtml(ANCHORS[1][1].exec(html)[1]);
  const answerM = /<section id="answer"[^>]*>/.exec(html);
  const answer = innerOf(html, answerM.index, 'section').inner;
  const scopeM = /<p class="answer-scope"[^>]*>([\s\S]*?)<\/p>/.exec(answer);
  const scope = scopeM ? unescapeHtml(scopeM[1].replace(/<[^>]+>/g, '').trim()) : null;
  const panels = [];
  const re = /<section class="panel (?!answer-panel)[^"]*"[^>]*>/g;
  let m;
  while ((m = re.exec(html))) {
    const tag = m[0];
    const id = /\bid="([^"]+)"/.exec(tag)[1];
    const titleM = /\bdata-title="([^"]*)"/.exec(tag);
    const body = innerOf(html, m.index, 'section');
    panels.push({ id, title: titleM ? unescapeHtml(titleM[1]) : id, html: body.inner, guided: /panel-body guided/.test(body.inner) });
    re.lastIndex = body.end;
  }
  const fnM = /<section class="typical-footnotes"[\s\S]*?<\/section>/.exec(html);
  return {
    title, scope, answer, panels,
    sources: ANCHORS[4][1].exec(html)[0],
    footnotes: fnM ? fnM[0] : '',
    styles: collectStyles(html),
  };
}

// ---------- 剥离 ----------

/**
 * stripForDeck(fragment, index) → 把 panel 内部 HTML 变成 deck 可用的静态片段。
 * 剥：交互元素（Explore/copy）、静态展开的节点清单、死链锚、board 布局类、dark 媒体查询。
 * 留：SVG、scoped <style>（浅色规则），并把 .diagram-preview 钉成 data-theme="light"。
 */
export function stripForDeck(fragment, index = 1) {
  let s = fragment;
  s = s.replace(/<span class="diagram-actions[\s\S]*?<\/span>\s*(?=<\/figcaption>)/g, '');
  s = s.replace(/<button[^>]*\bdata-open-diagram[^>]*>[\s\S]*?<\/button>/g, '');
  s = s.replace(/<button[^>]*\bdata-copy[^>]*>[\s\S]*?<\/button>/g, '');
  s = s.replace(/<details class="diagram-semantics"[\s\S]*?<\/details>/g, '');
  s = s.replace(/<a class="panel-id"[^>]*>[\s\S]*?<\/a>/g, `<span class="panel-no">${index}</span>`);
  s = s.replace(/<a\b([^>]*?)\s+href="#diagram-[^"]*"/g, '<a$1');
  s = s.replace(/\s(?:span\d+|data-row="\d+"|data-span-min="\d+"|data-span-fixed="\d+"|data-measure="[^"]*")(?=[\s>])/g, '');
  s = s.replace(/<div class="board-spacer"[^>]*><\/div>/g, '');
  s = s.replace(/<style>([\s\S]*?)<\/style>/g, (_, css) => `<style>${stripDarkMedia(css)}</style>`);
  s = s.replace(/<div class="diagram-preview([^"]*)"([^>]*?)>/g, (all, cls, rest) => {
    if (/data-theme=/.test(rest)) return all;
    return `<div class="diagram-preview${cls}"${rest} data-theme="light">`;
  });
  return s.trim();
}

// ---------- 壳 ----------

export const escapeHtml = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

/** html-style.md 第 3 节变量 + deck 专用；第 4/5 节骨架与翻页脚本。extraCss 追加在 deckCss 之后（md2deck 用）。 */
export function shell({ title, navItems, pages, date, extraCss = '' }) {
  const nav = navItems.map((t, i) => `<button type="button" data-go="${i}" class="${i === 0 ? 'on' : ''}">${escapeHtml(t)}</button>`).join('');
  return `<!doctype html>
<html lang="zh-CN" data-style="clean"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${escapeHtml(title)}</title><style>${deckCss()}</style>${extraCss ? `<style>${extraCss}</style>` : ''}</head>
<body>
<header id="top"><span class="brand">elinux-devkit</span><nav id="nav">${nav}</nav><label class="styles"><span class="styles-label">风格</span><select id="style-select" aria-label="视觉风格"><option value="clean">简洁</option><option value="editorial">报刊</option><option value="product">产品</option><option value="swiss">瑞士</option></select></label><button type="button" id="fullscreen" aria-label="全屏" aria-pressed="false" title="全屏 / 退出全屏（F）">⛶</button><span class="pager"><button type="button" id="prev" aria-label="上一页">‹</button><span id="counter" class="pageno"></span><button type="button" id="next" aria-label="下一页">›</button></span></header>
<div id="stage">
${pages.map((p, i) => `<section class="page${p.cover ? ' cover' : ''}${i === 0 ? ' on' : ''}" data-title="${escapeHtml(p.title)}">${p.html}</section>`).join('\n')}
</div>
<script>${pageScript()}</script>
</body></html>`;
}

function pageScript() {
  return `(function(){
  var root=document.documentElement,styleSel=document.getElementById('style-select');
  var STYLES=['clean','editorial','product','swiss'];
  function setStyle(s){if(STYLES.indexOf(s)<0)s='clean';root.dataset.style=s;if(styleSel)styleSel.value=s;}
  if(styleSel)styleSel.onchange=function(){setStyle(styleSel.value);try{localStorage.setItem('elinux-deck-style',styleSel.value);}catch(e){}};
  (function(){var s='clean';try{s=new URLSearchParams(location.search).get('style')||localStorage.getItem('elinux-deck-style')||'clean';}catch(e){}setStyle(s);})();
  var fsBtn=document.getElementById('fullscreen');
  function fsOn(){return !!(document.fullscreenElement||document.webkitFullscreenElement);}
  function toggleFs(){try{
    if(fsOn()){(document.exitFullscreen||document.webkitExitFullscreen).call(document);}
    else{var el=document.documentElement,p=el.requestFullscreen?el.requestFullscreen():el.webkitRequestFullscreen();if(p&&p.catch)p.catch(function(){});}
  }catch(e){}}
  if(fsBtn)fsBtn.onclick=toggleFs;
  document.addEventListener('keydown',function(e){if((e.key==='f'||e.key==='F')&&!/^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName))toggleFs();});
  ['fullscreenchange','webkitfullscreenchange'].forEach(function(ev){document.addEventListener(ev,function(){
    if(fsBtn){fsBtn.setAttribute('aria-pressed',String(fsOn()));fsBtn.setAttribute('aria-label',fsOn()?'退出全屏':'全屏');}
    setTimeout(fit,60);
  });});
  var pages=[].slice.call(document.querySelectorAll('.page'));
  var stage=document.getElementById('stage'),cur=0;
  function go(i){
    cur=Math.max(0,Math.min(pages.length-1,i));
    pages.forEach(function(p,j){p.classList.toggle('on',j===cur);});
    var b=document.querySelectorAll('#nav button');
    for(var k=0;k<b.length;k++)b[k].classList.toggle('on',k===cur);
    document.getElementById('counter').textContent=(cur+1)+' / '+pages.length;
    var f=pages[cur].querySelector('.foot .pageno'); if(f)f.textContent=(cur+1)+' / '+pages.length;
    if(history.replaceState)history.replaceState(null,'','#p'+(cur+1));
  }
  function fit(){
    var s=Math.min(window.innerWidth/1920,(window.innerHeight-52)/1080);
    stage.style.transform='scale('+s+')';
  }
  document.getElementById('prev').onclick=function(){go(cur-1);};
  document.getElementById('next').onclick=function(){go(cur+1);};
  var nb=document.querySelectorAll('#nav button');
  for(var n=0;n<nb.length;n++)(function(k){nb[k].onclick=function(){go(k);};})(n);
  document.addEventListener('keydown',function(e){
    if(e.key==='ArrowRight'||e.key==='PageDown'||e.key===' '){go(cur+1);e.preventDefault();}
    else if(e.key==='ArrowLeft'||e.key==='PageUp'){go(cur-1);e.preventDefault();}
    else if(e.key==='Home'){go(0);}
    else if(e.key==='End'){go(pages.length-1);}
  });
  window.addEventListener('resize',fit);
  var h=parseInt((location.hash||'').replace('#p',''),10);
  fit();go(isNaN(h)?0:h-1);
})();`;
}

/**
 * deck 的全部样式。三段：
 *   1. html-style.md 第 3 节根变量 + 顶栏 / 舞台 / 页面骨架
 *   2. 原生 SVG：archify 的 scoped style 自带 [data-theme="light"] 浅色调色板（stripForDeck 已钉 data-theme="light"），
 *      这里只把强调色统一到 html-style 的青色，并让 SVG 填满页面且不滚动
 *   3. explainer 组件（reader.css 不引入，按其结构复刻，字号按 1920×1080 放大）
 */
export function deckCss() {
  return `:root{color-scheme:light;--paper:#f4f5f7;--panel:#fff;--surface:#fff;--sunk:#f6f7f9;--zebra:#f8f9fa;--ink:#111318;--secondary:#2c3038;--muted:#6a707c;--faint:#9aa0aa;--rule:#e5e7eb;--rule-strong:#d3d7dd;--accent:#2457d6;--accent-soft:#eaf0fd;--accent-ink:#1b46b4;--marker:#dbe6fd;--good:#13834b;--good-soft:#e8f5ee;--caution:#b26a00;--caution-soft:#fdf3e2;--bad:#c4321f;--bad-soft:#fcebe8;--violet:#6a4fc8;--violet-soft:#f0ecfb;--code:#f6f7f9;--badge:#111318;--badge-ink:#fff;--shadow:0 1px 2px rgb(16 24 40/.04),0 1px 3px rgb(16 24 40/.03);
--sans:-apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Segoe UI","Microsoft YaHei","Noto Sans SC",sans-serif;--mono:"SF Mono",ui-monospace,"JetBrains Mono",Menlo,Consolas,monospace;
/* 组件别名 → archify 令牌 */
--line:var(--rule);--head:var(--sans);--body:var(--sans);--num:var(--sans);--accent-deep:var(--accent-ink);--red:var(--bad);--accent2:var(--caution)}
*{box-sizing:border-box}html,body{margin:0;height:100%;overflow:hidden;background:var(--paper);color:var(--secondary);font:400 19px/1.6 var(--sans)}
#top{position:fixed;top:0;left:0;right:0;height:52px;display:flex;align-items:center;gap:24px;padding:0 24px;background:var(--panel);border-bottom:1px solid var(--rule);color:var(--secondary);z-index:2}
#top .brand{font:700 16px var(--sans);color:var(--ink);white-space:nowrap}
#nav{display:flex;gap:4px;flex:1;overflow:hidden}
#nav button{font:400 13px var(--sans);color:var(--muted);background:transparent;border:1px solid transparent;border-radius:8px;padding:4px 10px;cursor:pointer;white-space:nowrap;max-width:180px;overflow:hidden;text-overflow:ellipsis}
#nav button.on{color:var(--accent-ink);background:var(--accent-soft);border-color:color-mix(in srgb,var(--accent) 32%,var(--rule))}
.pager{display:flex;align-items:center;gap:8px}
.pager button{font:700 18px/1 var(--sans);color:var(--secondary);background:var(--panel);border:1px solid var(--rule-strong);border-radius:8px;width:32px;height:28px;cursor:pointer}
.pageno{font:600 14px var(--sans);color:var(--muted);font-variant-numeric:tabular-nums;min-width:56px;text-align:center}
#stage{position:absolute;top:52px;left:50%;width:1920px;height:1080px;margin-left:-960px;transform-origin:top center}
.page{display:none;position:absolute;inset:0;background:var(--paper);overflow:hidden;padding:40px 56px 44px;flex-direction:column}
.page.on{display:flex}
.page.cover{background:var(--paper);color:var(--ink);justify-content:center;padding-bottom:120px}
.cover-body{position:relative;max-width:1400px}
.cover-body .kicker{font:700 18px var(--sans);color:var(--accent);letter-spacing:.24em;margin:0 0 20px;text-transform:uppercase}
.cover-body h1{font:700 48px/1.2 var(--sans);color:var(--ink);letter-spacing:-.02em;margin:0 0 24px;max-width:1200px}
.cover-body .sub{font:400 22px/1.6 var(--sans);color:var(--muted);margin:0 0 40px;max-width:1200px}
.cover-meta{font:400 17px var(--sans);color:var(--muted);margin:0}
.cover-meta .num{font-variant-numeric:tabular-nums}
.cover-meta .dot{margin:0 12px}
.page-body{flex:1;min-height:0;display:flex;flex-direction:column;background:var(--panel);border:1px solid var(--rule);border-radius:12px;box-shadow:var(--shadow);padding:32px 40px}
.foot{display:flex;justify-content:space-between;margin:24px 0 0;padding-top:12px;border-top:1px solid var(--rule);font:400 14px var(--sans);color:var(--muted)}
.page.cover .foot{border:0;color:var(--muted);position:absolute;left:56px;right:56px;bottom:44px;margin:0;padding:0}
.foot .pageno{color:var(--muted);min-width:0;text-align:right}

/* ---- 2. 原生 SVG ---- */
.diagram-preview.diagram-preview[data-theme="light"]{--bg:transparent;--lane-fill:color-mix(in srgb,var(--sunk) 55%,transparent);--lane-stroke:var(--rule-strong);--grid:transparent;--canvas-dot:transparent;--mask:var(--surface);--panel:var(--surface);--text:var(--ink);--text-muted:var(--muted);--text-dim:var(--muted);--text-faint:var(--faint);--arrow:var(--faint);--arrow-emphasis:var(--accent);--reader-accent:var(--accent);--reach-color:var(--accent);--frontend-fill:var(--surface);--frontend-stroke:var(--rule-strong);--backend-fill:var(--accent-soft);--backend-stroke:color-mix(in srgb,var(--accent) 50%,var(--rule));--database-fill:var(--sunk);--database-stroke:var(--rule-strong);--cloud-fill:var(--surface);--cloud-stroke:var(--rule-strong);--external-fill:var(--surface);--external-stroke:var(--rule-strong);--messagebus-fill:var(--surface);--messagebus-stroke:var(--rule-strong);--security-fill:var(--surface);--security-stroke:var(--rule-strong)}
.diagram-preview{display:flex;flex:1;min-height:0;min-width:0;align-items:center;justify-content:center;overflow:hidden;padding:8px 0}
.diagram-preview>svg{display:block;width:100%!important;height:auto!important;max-height:100%!important;max-width:100%!important;margin:auto}
.diagram-preview text{font-family:var(--body)!important}
.diagram-preview>svg>rect[fill^="url("],.diagram-preview [data-legend]{display:none}
.bare-lanes rect[data-composition-frame-kind=lane],.bare-lanes rect[data-composition-frame-kind=lane]+text{display:none}
.diagram-fit-status{display:none!important}

/* ---- 3. explainer 组件 ---- */
.panel-head{display:flex;gap:16px;align-items:center;padding:0 0 18px;border-bottom:1px solid var(--rule);flex:none}
.panel-no{display:inline-grid;place-items:center;min-width:36px;height:36px;padding:0 8px;border-radius:6px;background:var(--badge);color:var(--badge-ink);font:600 18px var(--sans);font-variant-numeric:tabular-nums}
.panel-id{display:none}
.panel-head h2{font:600 26px/1.3 var(--sans);color:var(--ink);flex:1;min-width:0;margin:0;overflow-wrap:anywhere}
.panel-body{padding:28px 0 0;flex:1;min-height:0;display:flex;flex-direction:column;overflow:hidden}
.block{position:relative;min-width:0;overflow-wrap:anywhere}
.block+.block{margin-top:28px}
.block>p+p{margin-top:14px}
.block-prose>p,.block>p{color:var(--secondary);font-size:20px;line-height:1.7;margin:0}
.block-diagram,.diagram{flex:1;min-height:0;display:flex;flex-direction:column}
.diagram>figcaption{display:flex;align-items:center;gap:12px;min-height:32px;margin:0 0 12px;font-size:16px;color:var(--muted)}
.diagram-title{font-size:18px;font-weight:500;color:var(--secondary)}
.verdict{padding:22px 30px;border-radius:10px;background:var(--accent-soft);box-shadow:inset 6px 0 0 var(--accent);font:600 28px/1.6 var(--sans);color:var(--ink);margin:0}
.verdict strong{font-weight:700;color:var(--accent-ink)}
.reasons{list-style:none;padding:0;margin:24px 0 0;counter-reset:reason}
.reasons li{counter-increment:reason;position:relative;padding:8px 0 8px 44px;font-size:20px;line-height:1.7;color:var(--secondary)}
.reasons li::before{content:counter(reason);position:absolute;left:4px;top:12px;width:28px;height:28px;border-radius:50%;display:grid;place-items:center;font:600 15px var(--sans);background:var(--sunk);color:var(--muted);box-shadow:inset 0 0 0 1px var(--rule-strong);font-variant-numeric:tabular-nums}
.answer-scope{padding:16px 0 0;border-top:1px solid var(--rule);display:flex;flex-wrap:wrap;gap:12px;align-items:center;font-size:16px;line-height:1.6;color:var(--muted)}
.scope-label{font:600 13px var(--sans);letter-spacing:.1em;text-transform:uppercase;color:var(--faint)}
.callout{padding:18px 26px;background:var(--sunk);border-radius:10px;box-shadow:inset 6px 0 0 var(--faint);color:var(--secondary);font-size:19px;line-height:1.7}
.callout h3{font:600 20px var(--sans);color:var(--ink);margin:0 0 6px}
.callout.warning{background:var(--caution-soft);box-shadow:inset 6px 0 0 var(--caution)}
.callout.open-question{background:var(--violet-soft);box-shadow:inset 6px 0 0 var(--violet)}
table{border-collapse:separate;border-spacing:0;width:100%;font-size:18px}
th,td{padding:14px 18px;text-align:left;vertical-align:top;overflow-wrap:anywhere}
thead th{font:500 15px var(--sans);color:var(--muted);background:transparent;padding:6px 18px 10px;border-bottom:1px solid var(--rule);white-space:nowrap}
th[scope=row]{width:24%;min-width:160px;font-weight:500;color:var(--ink);font-size:18px;background:transparent}
td{min-width:140px;color:var(--secondary);border-bottom:1px solid var(--rule)}
tbody tr:nth-child(even) td{background:var(--zebra)}
.good,.caution,.bad{display:inline-flex;align-items:center;gap:8px;font-weight:600;white-space:nowrap}
.good{color:var(--good)}.caution{color:var(--caution)}.bad{color:var(--bad)}
.good::before,.caution::before,.bad::before{display:inline-grid;place-items:center;width:22px;height:22px;border-radius:50%;color:#fff;font-size:13px;font-weight:700}
.good::before{content:"✓";background:var(--good)}.caution::before{content:"!";background:var(--caution)}.bad::before{content:"✕";background:var(--bad)}
.facts{margin:0}.facts>div{display:grid;grid-template-columns:minmax(160px,1fr) minmax(0,2fr);gap:32px;padding:16px 0;border-bottom:1px solid var(--line)}
.facts>div:first-child{padding-top:0}.facts>div:last-child{border-bottom:0;padding-bottom:0}
.facts dt{color:var(--muted);font-size:18px}.facts dd{font:600 22px var(--sans);color:var(--ink);margin:0;font-variant-numeric:tabular-nums}
.metric-label{font-size:18px;color:var(--muted)}
.metric-value{font:700 52px/1.2 var(--sans);color:var(--ink);margin:8px 0;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.metric-value span,.metric-value small{font:500 22px var(--sans);margin-left:10px;color:var(--muted);letter-spacing:0}
.metric-over-limit .metric-value,.metric-overflow{color:var(--bad)}
.metric-overflow{font-size:18px;font-weight:600;margin-top:8px}
.steps{list-style:none;padding:0;margin:0;counter-reset:step}
.steps li{counter-increment:step;position:relative;padding:0 0 24px 52px}
.steps li:last-child{padding-bottom:0}
.steps li::before{content:counter(step);position:absolute;left:0;top:2px;width:30px;height:30px;border-radius:50%;display:grid;place-items:center;font:600 15px var(--sans);color:var(--ink);background:var(--panel);border:1.5px solid var(--rule-strong);font-variant-numeric:tabular-nums}
.steps li:not(:last-child)::after{content:"";position:absolute;left:15px;top:36px;bottom:6px;width:2px;background:var(--rule)}
.steps b{display:block;font:600 20px/1.5 var(--sans);color:var(--ink)}
.steps p{font-size:18px;line-height:1.65;color:var(--muted);margin:4px 0 0}
.diagram-link{color:var(--accent-ink);font-weight:600;text-decoration:none}
.chart{margin:0;display:flex;flex-direction:column;--pele-bg:transparent;--pele-fg:var(--ink);--pele-muted:var(--muted);--pele-line:var(--rule-strong);--pele-surface:var(--sunk);--pele-surface-alt:var(--zebra);--pele-border:var(--rule-strong);--pele-accent:var(--accent);--pele-font:var(--sans);--pele-font-mono:var(--mono);--pele-series-1:var(--accent);--pele-series-2:var(--caution);--pele-series-3:var(--good);--pele-series-4:var(--violet);--pele-series-5:var(--bad);--pele-series-6:var(--accent-ink);--pele-series-7:var(--muted);--pele-series-8:var(--faint)}
.chart>svg{display:block;width:min(100%,var(--native-width,100vw));height:auto;margin-inline:auto;max-height:100%}
.chart figcaption{font-size:16px;color:var(--muted);margin-top:12px;padding:0 4px}
.snippet{border:1px solid var(--rule);border-radius:10px;background:var(--code);overflow:hidden}
.snippet figcaption{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:8px 16px;border-bottom:1px solid var(--rule);font-size:15px;color:var(--muted)}
.snippet-label{display:flex;align-items:center;gap:8px;min-width:0;color:var(--secondary);font-weight:500}
.snippet-language{font-size:13px;color:var(--faint)}
pre{margin:0;border:0;border-radius:0;background:none;padding:18px 22px;font:400 18px/1.7 var(--mono);color:var(--ink);overflow:auto;max-width:100%}
.snippet pre{border:0;background:none}
.diff-scroll{overflow:auto;max-width:100%;margin-top:8px;background:var(--code);border:1px solid var(--rule);border-radius:10px}
.diff-code{font:400 17px/1.7 var(--mono)}
.diff-summary{font-size:16px;color:var(--muted)}
.image img{display:block;max-width:100%;height:auto;border-radius:10px}
ul,ol:not(.reasons):not(.steps){padding-left:1.4em}
li{color:var(--secondary);font-size:20px;line-height:1.7}
/* guided：图与步骤并排，左图右步骤；列宽由下方固定比例决定，不走 reader.js 的 JS 测量 */
.guided{display:flex;flex-flow:row nowrap;gap:56px;align-items:stretch;overflow:hidden}
.guided>.guide-figure{flex:1 1 58%;max-width:58%;min-width:0;display:flex;flex-direction:column}
.guided>.guide-text{flex:1 1 38%;min-width:0;overflow:hidden}
.guided>.guide-text .steps li{padding-bottom:18px}
.sources-body h2{font:600 28px var(--sans);color:var(--ink);margin:0 0 20px}
.sources ol,.typical-footnotes ol{padding-left:2em;font-size:20px;line-height:1.8;color:var(--muted)}
.sources li,.typical-footnotes li{margin-bottom:8px;font-size:15px}
.sources code{font:400 16px var(--mono);background:var(--code);padding:2px 8px;border-radius:6px}
.sources a{color:var(--accent-ink)}
.typical-footnotes{margin-bottom:36px}
/* 视觉风格：顶栏下拉框 */
.styles{display:flex;align-items:center;gap:8px;flex:none}
.styles-label{font:500 12px var(--sans);color:var(--muted);letter-spacing:.06em}
.styles select{font:400 13px var(--sans);color:var(--secondary);background:var(--panel);border:1px solid var(--rule);border-radius:8px;padding:4px 8px;height:28px;cursor:pointer}
.styles select:hover{border-color:var(--rule-strong)}
.styles select:focus-visible,#fullscreen:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
#fullscreen{font:400 15px/1 var(--sans);color:var(--secondary);background:var(--panel);border:1px solid var(--rule-strong);border-radius:8px;width:32px;height:28px;cursor:pointer;flex:none}
#fullscreen:hover{color:var(--ink);border-color:var(--accent)}
#fullscreen[aria-pressed=true]{color:var(--accent-ink);background:var(--accent-soft);border-color:color-mix(in srgb,var(--accent) 32%,var(--rule))}
:fullscreen,html:fullscreen body{background:var(--paper)}
/* 四套 archify light 调色板（reader.css 逐字） */
[data-style=editorial]{--paper:#f6f2ea;--panel:#fbf8f2;--surface:#fbf8f2;--sunk:#f1ece2;--zebra:#f3eee5;--code:#f1ece2;--ink:#1d1a16;--secondary:#3a352e;--muted:#7a7166;--faint:#a39a8e;--rule:#e4dccf;--rule-strong:#d4c9b8;--accent:#9c2f1f;--accent-soft:#f4e6df;--accent-ink:#86261a;--marker:#f0d9cf;--badge:#1d1a16;--badge-ink:#fbf8f2;--shadow:none;--serif:"Songti SC","Noto Serif SC","Source Han Serif SC",Georgia,"Times New Roman",serif}
[data-style=product]{--paper:#f3f4f8;--panel:#fff;--surface:#fff;--sunk:#f5f6fb;--zebra:#f7f8fc;--code:#f5f6fb;--ink:#0b0d12;--secondary:#272b35;--muted:#626a7b;--faint:#99a0ae;--rule:#e7e9f0;--rule-strong:#d7dbe6;--accent:#5b4bf5;--accent-soft:#f1efff;--accent-ink:#4a3be0;--marker:#e4e0ff;--badge:#5b4bf5;--badge-ink:#fff;--shadow:0 1px 2px rgb(16 24 40/.04),0 8px 24px rgb(16 24 40/.06)}
[data-style=swiss]{--control-border:#d4d4d4;--paper:#fff;--panel:#fff;--surface:#fff;--sunk:#f4f4f4;--zebra:#f7f7f7;--code:#f4f4f4;--ink:#000;--secondary:#1f1f1f;--muted:#6b6b6b;--faint:#a0a0a0;--rule:#e6e6e6;--rule-strong:#000;--accent:#ff4f00;--accent-soft:#fff0e8;--accent-ink:#d94300;--marker:#ffe0cf;--badge:#000;--badge-ink:#fff;--shadow:none}
/* 结构覆盖：reader.css 用 .panel，这里 deck 的卡片是 .page-body */
[data-style=editorial] .page-body{background:transparent;border:0;border-top:1px solid var(--rule-strong);border-radius:0;box-shadow:none}
[data-style=editorial] .cover-body h1,[data-style=editorial] .panel-head h2,[data-style=editorial] .verdict{font-family:var(--serif)}
[data-style=editorial] .verdict{background:none;box-shadow:inset 3px 0 0 var(--accent);border-radius:0;padding:0 0 0 16px}
[data-style=product] .page-body{border-radius:18px;border-color:transparent;box-shadow:var(--shadow)}
[data-style=product] .answer-body{background:linear-gradient(180deg,var(--accent-soft),var(--panel) 70%)}
[data-style=product] .verdict{background:var(--panel);box-shadow:0 0 0 1px color-mix(in srgb,var(--accent) 25%,transparent);border-radius:12px}
[data-style=swiss] .page-body{border:0;border-top:2px solid var(--ink);border-radius:0;box-shadow:none}
[data-style=swiss] .brand,[data-style=swiss] .panel-head h2{font-family:"Helvetica Neue","PingFang SC",Arial,sans-serif}
[data-style=swiss] .verdict{background:none;box-shadow:none;padding:0}
[data-style=swiss] .panel-no,[data-style=swiss] .steps li::before{border-radius:0}
[data-style=swiss] .diagram-preview.diagram-preview[data-theme="light"]{--frontend-stroke:color-mix(in srgb,var(--ink) 32%,var(--paper));--database-stroke:color-mix(in srgb,var(--ink) 32%,var(--paper));--cloud-stroke:color-mix(in srgb,var(--ink) 32%,var(--paper));--external-stroke:color-mix(in srgb,var(--ink) 32%,var(--paper));--messagebus-stroke:color-mix(in srgb,var(--ink) 32%,var(--paper));--security-stroke:color-mix(in srgb,var(--ink) 32%,var(--paper))}
[data-style=editorial] .chart,[data-style=swiss] .chart{--pele-series-1:color-mix(in srgb,var(--ink) 45%,var(--paper));--pele-series-2:var(--accent)}
`;
}

// ---------- 组装 ----------

function coverPage({ title, scope, date, panelCount }) {
  return `<div class="cover-body"><p class="kicker">分析报告</p><h1>${escapeHtml(title)}</h1>${scope ? `<p class="sub">${escapeHtml(scope)}</p>` : ''}<p class="cover-meta"><span>${panelCount} 个面板</span><span class="dot">·</span><span class="num">${escapeHtml(date)}</span></p></div><p class="foot"><span>elinux-devkit · archify</span><span class="pageno">1</span></p>`;
}

function answerPage(parsed) {
  const inner = stripForDeck(parsed.answer, 0).replace(/<span class="panel-no">0<\/span>\s*/, '');
  return `<div class="page-body answer-body">${inner}</div><p class="foot"><span>${escapeHtml(parsed.title)}</span><span class="pageno"></span></p>`;
}

function panelPage(panel, i) {
  return `<div class="page-body">${stripForDeck(panel.html, i)}</div><p class="foot"><span>${escapeHtml(panel.title)}</span><span class="pageno"></span></p>`;
}

function sourcesPage(parsed) {
  return `<div class="page-body sources-body">${parsed.footnotes ? stripForDeck(parsed.footnotes, 0) : ''}${stripForDeck(parsed.sources, 0)}</div><p class="foot"><span>来源与说明</span><span class="pageno"></span></p>`;
}

/** buildDeck(parsed, { date, title? }) → 完整 HTML 字符串 */
export function buildDeck(parsed, { date, title } = {}) {
  const t = title || parsed.title;
  const pages = [
    { title: '封面', cover: true, html: coverPage({ title: t, scope: parsed.scope, date, panelCount: parsed.panels.length }) },
    { title: '结论', html: answerPage(parsed) },
    ...parsed.panels.map((p, i) => ({ title: p.title, html: panelPage(p, i + 1) })),
    { title: '来源', html: sourcesPage(parsed) },
  ];
  return shell({ title: t, navItems: pages.map(p => p.title), pages, date });
}

// ---------- Chrome：发现 / 测量 / 裁剪 ----------

/** 与 archify 一致的浏览器发现顺序：ARCHIFY_CHROME → 常见安装路径 → PATH。 */
export function findChrome(env = process.env, platform = process.platform) {
  if (env.ARCHIFY_CHROME && fs.existsSync(env.ARCHIFY_CHROME)) return env.ARCHIFY_CHROME;
  const candidates = platform === 'win32' ? [
    'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
    'C:/Program Files/Chromium/Application/chrome.exe',
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    'C:/Program Files/Microsoft/Edge/Application/msedge.exe',
  ] : platform === 'darwin' ? [
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Chromium.app/Contents/MacOS/Chromium',
    '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
  ] : [
    '/usr/bin/google-chrome', '/usr/bin/google-chrome-stable', '/usr/bin/chromium', '/usr/bin/chromium-browser', '/usr/bin/microsoft-edge',
  ];
  for (const c of candidates) if (fs.existsSync(c)) return c;
  return null;
}

/** 页内脚本：逐页显示并读内容尺寸与每个 SVG 的 viewBox / getBBox，结果写入 <title>。
 *  .page 是 overflow:hidden 的固定 1920×1080 容器，scrollHeight 永远 ≤1080；测量时把它临时改成
 *  overflow:visible + height:auto，让内容真实撑开，再读 scrollHeight。 */
function measureScript() {
  return `(function(){
  var pages=[].slice.call(document.querySelectorAll('.page'));
  var out=[];
  pages.forEach(function(p,i){
    pages.forEach(function(q,j){q.classList.toggle('on',j===i);});
    var st=p.style; var prevOverflow=st.overflow, prevHeight=st.height, prevInset=st.inset;
    st.overflow='visible'; st.height='auto'; st.inset='auto';
    var body=p.querySelector('.page-body')||p;
    var ph=p.scrollHeight, pw=p.scrollWidth, bh=body.scrollHeight, bw=body.scrollWidth;
    st.overflow=prevOverflow; st.height=prevHeight; st.inset=prevInset;
    var svgs=[].slice.call(p.querySelectorAll('.diagram-preview svg'));
    var boxes=svgs.map(function(svg){
      var vb=(svg.getAttribute('viewBox')||'0 0 0 0').split(/[\\s,]+/).map(Number);
      var b; try{ b=svg.getBBox(); }catch(e){ b={x:0,y:0,width:vb[2],height:vb[3]}; }
      return { viewBox: vb, bbox: [b.x,b.y,b.width,b.height], clientWidth: svg.clientWidth, clientHeight: svg.clientHeight };
    });
    out.push({ i:i, title:p.getAttribute('data-title')||'', width:Math.max(pw,bw), height:Math.max(ph,bh), svgBoxes:boxes });
  });
  document.title=JSON.stringify(out);
})();`;
}

/** 用 Chrome headless 渲染 deck（强制 1920×1080 舞台、不缩放），返回每页尺寸与 SVG 盒。 */
export function measureDeck(deckHtml, chromePath) {
  const tmp = path.join(os.tmpdir(), `el-archify-deck-${process.pid}-${Date.now()}.html`);
  const profileDir = fs.mkdtempSync(path.join(os.tmpdir(), 'el-archify-chrome-'));
  // 测量时关闭脚本的 fit() 缩放：stage 固定 1920×1080、left:0、不 transform，innerWidth 不影响结果
  const html = deckHtml.replace('</body>', `<style>#stage{left:0!important;margin-left:0!important;transform:none!important}</style><script>${measureScript()}</script></body>`);
  fs.writeFileSync(tmp, html);
  try {
    const r = spawnSync(chromePath, ['--headless=new', '--disable-gpu', '--no-sandbox', '--hide-scrollbars',
      `--user-data-dir=${profileDir}`, '--window-size=2200,1300', '--virtual-time-budget=4000', '--dump-dom',
      `file:///${tmp.replace(/\\/g, '/')}`],
      { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024, env: { ...process.env, ARCHIFY_CHROME_NO_SANDBOX: '1' } });
    const m = /<title>([\s\S]*?)<\/title>/.exec(r.stdout || '');
    if (!m) throw new Error(`Chrome 测量失败：${(r.stderr || '').trim().slice(0, 300)}`);
    const pages = JSON.parse(m[1].replace(/&quot;/g, '"').replace(/&amp;/g, '&'));
    return { pages };
  } finally {
    try { fs.unlinkSync(tmp); } catch { /* temp */ }
    try { fs.rmSync(profileDir, { recursive: true, force: true }); } catch { /* temp */ }
  }
}

/** 把 deck 中第 pageIndex 页第 k 个 .diagram-preview svg 的 viewBox 改为 bbox + 12px 内边距，并设 --native-width 为 bbox 宽。 */
export function cropSvgInDeck(deckHtml, pages) {
  let out = deckHtml;
  // 按出现顺序切出每个 .page section 的 [start,end)，不依赖 data-title 属性
  const bounds = [];
  const re = /<section class="page[^"]*"[^>]*>/g;
  let m;
  while ((m = re.exec(out))) bounds.push([m.index, out.indexOf('</section>', m.index)]);
  for (const page of pages) {
    const b = bounds[page.i];
    if (!b || !page.svgBoxes || !page.svgBoxes.length) continue;
    let section = out.slice(b[0], b[1]);
    let k = 0;
    section = section.replace(/<div class="diagram-preview([^"]*)"([^>]*)>(\s*(?:<style>[\s\S]*?<\/style>\s*)*)<svg\b([^>]*?)\sviewBox="([^"]*)"/g,
      (all, cls, attrs, stylePrefix, svgAttrs, vb) => {
        const box = page.svgBoxes[k++];
        if (!box) return all;
        const [x, y, w, h] = box.bbox;
        const pad = 12;
        const nv = [x - pad, y - pad, w + 2 * pad, h + 2 * pad].map(n => (Number.isInteger(n) ? n : +n.toFixed(1)));
        const nw = Math.max(1, Math.round(w + 2 * pad));
        const attrs2 = /--native-width:\s*[\d.]+px/.test(attrs) ? attrs.replace(/--native-width:\s*[\d.]+px/, `--native-width:${nw}px`) : attrs + ' style="--native-width:' + nw + 'px"';
        // stylePrefix（scoped <style>，SVG 主题变量的来源）必须原样保留，否则 SVG 全黑
        return `<div class="diagram-preview${cls}"${attrs2}>${stylePrefix}<svg${svgAttrs} viewBox="${nv.join(' ')}"`;
      });
    out = out.slice(0, b[0]) + section + out.slice(b[1]);
  }
  return out;
}

function overflowOf(pages) {
  return pages.filter(p => p.height > STAGE_H || p.width > STAGE_W)
    .map(p => ({ page: p.i + 1, title: p.title, width: p.width, height: p.height, by: Math.max(p.height - STAGE_H, p.width - STAGE_W) }));
}

// ---------- CLI ----------

function usage() {
  return 'Usage: node build_deck.mjs <explainer.html> <out.deck.html> [--title T] [--no-check] [--allow-overflow]';
}

function main(argv) {
  const positional = [];
  let title;
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--title') { title = argv[++i]; continue; }
    if (a.startsWith('--')) continue;
    positional.push(a);
  }
  const flags = new Set(argv.filter(a => a.startsWith('--')));
  if (positional.length !== 2 || flags.has('--help') || flags.has('-h') || title === undefined && argv.includes('--title')) { console.error(usage()); return 2; }

  const [input, output] = positional;
  const html = fs.readFileSync(input, 'utf8');
  const parsed = parseExplainer(html);
  let deck = buildDeck(parsed, { date: new Date().toISOString().slice(0, 10), title });
  const result = { ok: true, pages: parsed.panels.length + 3, overflow: [], cropped: 0, checked: false, output };

  if (!flags.has('--no-check')) {
    const chrome = findChrome(process.env);
    if (!chrome) {
      console.error('未找到 Chrome/Edge：跳过 SVG 裁剪与溢出检测（可用 ARCHIFY_CHROME 指定路径，或加 --no-check 明确跳过）。');
    } else {
      const first = measureDeck(deck, chrome);
      deck = cropSvgInDeck(deck, first.pages);
      result.cropped = first.pages.reduce((n, p) => n + (p.svgBoxes ? p.svgBoxes.length : 0), 0);
      const second = measureDeck(deck, chrome);   // 裁剪后高度会变，再测一次
      result.checked = true;
      result.overflow = overflowOf(second.pages);
    }
  }

  if (result.overflow.length && !flags.has('--allow-overflow')) {
    result.ok = false;
    console.log(JSON.stringify(result));
    console.error('溢出 ' + result.overflow.length + ' 页（1920×1080 内放不下），按 panel-budget 精简对应面板后重新 finalize explainer：\n'
      + result.overflow.map(o => `  第 ${o.page} 页「${o.title}」 高 ${o.height}px / 宽 ${o.width}px，超出 ${o.by}px`).join('\n'));
    return 1;
  }
  if (result.overflow.length) {
    // 兜底：允许溢出时每页加裁剪标注，并让 .page-body 裁掉超出部分
    deck = deck.replace(/<p class="foot">/g, '<p class="clip-note">内容已裁剪：本页超出 1920×1080，请精简面板或拆页</p><p class="foot">');
    deck = deck.replace('</style>', '.clip-note{position:absolute;left:72px;bottom:92px;font:600 16px var(--body);color:var(--red);background:#fff;padding:6px 12px;border-radius:8px;z-index:3}</style>');
    result.clipped = result.overflow.map(o => o.page);
  }
  fs.writeFileSync(output, deck);
  console.log(JSON.stringify(result));
  return 0;
}

if (process.argv[1] && /build_deck\.mjs$/.test(process.argv[1])) {
  try { process.exitCode = main(process.argv.slice(2)); }
  catch (error) { console.error(error.message); process.exitCode = /archify 结构变化/.test(error.message) ? 1 : 2; }
}
