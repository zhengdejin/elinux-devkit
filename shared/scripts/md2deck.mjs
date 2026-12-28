#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// md2deck.mjs —— Markdown 分析报告 → 1920×1080 翻页 HTML（shared/html-style.md 的脚本化实现）
//
// 用法: node md2deck.mjs <report.md> <out.html> [--title T] [--subtitle S] [--date YYYY-MM-DD]
//                        [--no-check] [--allow-overflow]
// 退出码: 0 成功 / 1 有页面溢出 1920×1080 / 2 参数或读取错误
//
// 约定:
//   - 第一行 `# 标题`（或 frontmatter title）→ 封面；可选 frontmatter subtitle/kicker/date
//   - 每个 `## 页标题` 开始新的一页；首个 `##` 之前的内容若存在则成"概览"页
//   - 支持: 标题(###/####)、段落、有序/无序列表(可嵌套)、GFM 表格、围栏代码块、
//     引用块(→ .callout)、分隔线、行内代码/粗体/斜体/链接、`{good:文字}` 徽标、原始 HTML 块
//   - 样式/骨架直接复用 el-archify/scripts/build_deck.mjs（deckCss + shell），不重复维护

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { shell, escapeHtml, deckCss, findChrome, measureDeck } from '../../skills/el-archify/scripts/build_deck.mjs';

const STAGE_W = 1920, STAGE_H = 1080;
const here = path.dirname(fileURLToPath(import.meta.url));

// ---------- 前置元数据 ----------

function splitFrontMatter(text) {
  const m = /^---\r?\n([\s\S]*?)\r?\n---\r?\n?/.exec(text);
  if (!m) return { meta: {}, body: text };
  const meta = {};
  for (const line of m[1].split(/\r?\n/)) {
    const kv = /^([A-Za-z_][\w-]*)\s*:\s*(.*)$/.exec(line);
    if (kv) meta[kv[1]] = kv[2].replace(/^["']|["']$/g, '').trim();
  }
  return { meta, body: text.slice(m[0].length) };
}

// ---------- 页面切分 ----------

function splitPages(body) {
  const lines = body.replace(/\r\n?/g, '\n').split('\n');
  const pages = [];
  let cur = { title: null, lines: [] };
  let fence = false;
  for (const line of lines) {
    if (/^\s*(```|~~~)/.test(line)) fence = !fence;
    if (!fence && /^##\s+/.test(line)) {
      if (cur.title !== null || cur.lines.join('').trim()) pages.push(cur);
      cur = { title: line.replace(/^##\s+/, '').trim(), lines: [] };
    } else {
      cur.lines.push(line);
    }
  }
  if (cur.title !== null || cur.lines.join('').trim()) pages.push(cur);
  return pages;
}

// ---------- 行内渲染 ----------

// 只允许明确安全的协议；无协议的相对/锚点/协议相对 URL 仍然可用。
// 注意：url 此时已经过 escapeHtml，实体不会被浏览器还原成协议分隔符。
function isSafeLinkUrl(url) {
  if (/^\s*#/.test(url)) return true;
  const m = /^([A-Za-z][A-Za-z0-9+.-]*):/.exec(url.trim());
  if (!m) return true;
  return /^(?:https?|mailto|tel)$/i.test(m[1]);
}

function makeAnchor(label, url) {
  if (!isSafeLinkUrl(url)) {
    return `<span class="link-blocked">${label || '链接已移除（不支持的协议）'}</span>`;
  }
  return `<a href="${url}">${label || url}</a>`;
}

function inline(s) {
  // 行内代码先占位（用 SOH/STX 控制字符包裹占位，escapeHtml 与后续规则都不会动它），最后还原
  const codes = [];
  s = s.replace(/`([^`]+)`/g, (_, c) => `\x01CODE${codes.push(c) - 1}\x02`);
  s = escapeHtml(s);
  s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, (_, alt, url) => makeAnchor(alt, url));
  s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, t, url) => makeAnchor(t, url));
  s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  s = s.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>');
  s = s.replace(/\{(good|caution|bad)(?::([^}]+))?\}/g, (_, k, t) => `<span class="${k}">${t || k}</span>`);
  s = s.replace(/\x01CODE(\d+)\x02/g, (_, i) => `<code>${escapeHtml(codes[Number(i)])}</code>`);
  return s;
}

// ---------- 块级渲染 ----------

const LIST_RE = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const TABLE_SEP_RE = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

function splitRow(line) {
  return line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim());
}

function renderList(lines, start) {
  const items = [];
  let i = start;
  const baseIndent = /^(\s*)/.exec(lines[start])[1].length;
  let ordered = /^\s*\d+[.)]\s+/.test(lines[start]);
  let item = null;
  const flush = () => { if (item) items.push(item); item = null; };
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; if (item && i < lines.length && !LIST_RE.test(lines[i])) break; continue; }
    const m = LIST_RE.exec(line);
    if (m) {
      const indent = m[1].length;
      if (indent < baseIndent) break;
      if (indent === baseIndent) {
        flush();
        item = { text: m[3], children: [] };
      } else if (item) {
        // 嵌套列表：收集连续的更深缩进行，递归渲染
        const sub = [];
        while (i < lines.length && (lines[i].trim() === '' || (/^(\s*)/.exec(lines[i])[1].length > baseIndent && (LIST_RE.test(lines[i]) || /^\s+\S/.test(lines[i]))))) {
          sub.push(lines[i]); i++;
        }
        item.children.push(renderList(sub, sub.findIndex(l => LIST_RE.test(l))).html);
        continue;
      }
      i++;
      continue;
    }
    if (item && /^\s{2,}\S/.test(line)) { item.text += ' ' + line.trim(); i++; continue; }
    break;
  }
  flush();
  const tag = ordered ? 'ol' : 'ul';
  const inner = items.map(it => `<li>${inline(it.text)}${it.children.join('')}</li>`).join('');
  return { html: `<${tag}>${inner}</${tag}>`, next: i };
}

function renderTable(lines, start) {
  const header = splitRow(lines[start]);
  let i = start + 2;
  const rows = [];
  while (i < lines.length && /\|/.test(lines[i]) && lines[i].trim()) { rows.push(splitRow(lines[i])); i++; }
  const th = header.map(c => `<th>${inline(c)}</th>`).join('');
  const trs = rows.map(r => `<tr>${header.map((_, k) => `<td>${inline(r[k] ?? '')}</td>`).join('')}</tr>`).join('');
  return { html: `<table><thead><tr>${th}</tr></thead><tbody>${trs}</tbody></table>`, next: i };
}

function renderMd(lines) {
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }

    // 围栏代码块
    const fence = /^\s*(```|~~~)\s*([\w+#.-]*)\s*$/.exec(line);
    if (fence) {
      const mark = fence[1], lang = fence[2] || 'text';
      const buf = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith(mark)) { buf.push(lines[i]); i++; }
      i++; // 跳过结束围栏
      out.push(`<div class="snippet"><figcaption><span class="snippet-label">${escapeHtml(lang)}</span></figcaption><pre><code>${escapeHtml(buf.join('\n'))}</code></pre></div>`);
      continue;
    }

    // 表格
    if (line.includes('|') && i + 1 < lines.length && TABLE_SEP_RE.test(lines[i + 1])) {
      const r = renderTable(lines, i); out.push(r.html); i = r.next; continue;
    }

    // 标题
    const h = /^(#{3,6})\s+(.*)$/.exec(line);
    if (h) {
      const lvl = Math.min(h[1].length, 5);
      out.push(`<h${lvl}>${inline(h[2])}</h${lvl}>`);
      i++; continue;
    }

    // 分隔线
    if (/^\s*([-*_])\s*(\1\s*){2,}$/.test(line)) { out.push('<hr>'); i++; continue; }

    // 引用块 → .callout
    if (/^\s*>\s?/.test(line)) {
      const buf = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) { buf.push(lines[i].replace(/^\s*>\s?/, '')); i++; }
      out.push(`<div class="callout">${renderMd(buf)}</div>`);
      continue;
    }

    // 列表
    if (LIST_RE.test(line)) {
      const r = renderList(lines, i); out.push(r.html); i = r.next; continue;
    }

    // 原始 HTML 块（连续以标签开头的行，原样透传）
    if (/^\s*<[a-zA-Z][\w-]*[\s>]/.test(line)) {
      const buf = [];
      while (i < lines.length && lines[i].trim()) { buf.push(lines[i]); i++; }
      out.push(buf.join('\n'));
      continue;
    }

    // 段落
    const buf = [];
    while (i < lines.length && lines[i].trim() && !/^\s*(```|~~~|#{3,6}\s|>|<[a-zA-Z][\w-]*[\s>])/.test(lines[i])
           && !LIST_RE.test(lines[i]) && !(lines[i].includes('|') && i + 1 < lines.length && TABLE_SEP_RE.test(lines[i + 1]))) {
      buf.push(lines[i].trim()); i++;
    }
    out.push(`<p>${inline(buf.join(' '))}</p>`);
  }
  return out.join('\n');
}

// ---------- 壳 ----------

const MD_CSS = `
.md-body{padding:26px 0 0;flex:1;display:flex;flex-direction:column}
.md-body h3{font:600 24px/1.35 var(--sans);color:var(--ink);margin:22px 0 10px}
.md-body h4{font:600 20px/1.4 var(--sans);color:var(--ink);margin:16px 0 8px}
.md-body h3:first-child,.md-body h4:first-child{margin-top:0}
.md-body p{font-size:20px;line-height:1.7;color:var(--secondary);margin:0 0 12px}
.md-body ul,.md-body ol{margin:0 0 12px}
.md-body li{font-size:19px;line-height:1.65;margin:2px 0}
.md-body hr{border:0;border-top:1px solid var(--rule);margin:18px 0}
.md-body .callout{margin:0 0 14px}
.md-body .callout p{margin:0 0 8px;font-size:19px}
.md-body .callout p:last-child{margin-bottom:0}
.md-body code{font:400 .88em var(--mono);background:var(--code);padding:2px 7px;border-radius:6px}
.md-body .snippet{margin:0 0 14px}
.md-body .snippet pre{font-size:16px;line-height:1.6}
.md-body table{margin:0 0 14px}
.md-body a{color:var(--accent-ink)}
.md-body .link-blocked{color:var(--secondary);border-bottom:1px dashed var(--rule)}
.md-body .page-foot{display:none}
.clip-note{position:absolute;left:72px;bottom:92px;font:600 16px var(--sans);color:var(--bad);background:#fff;padding:6px 12px;border-radius:8px;z-index:3}
`;

function pageHead(title, no) {
  return `<div class="panel-head"><span class="panel-no">${no}</span><h2>${escapeHtml(title)}</h2></div>`;
}

function coverPage({ title, subtitle, kicker, date, pageCount }) {
  return `<div class="cover-body"><p class="kicker">${escapeHtml(kicker || '分析报告')}</p><h1>${escapeHtml(title)}</h1>${subtitle ? `<p class="sub">${escapeHtml(subtitle)}</p>` : ''}<p class="cover-meta"><span>${pageCount} 页</span><span class="dot">·</span><span class="num">${escapeHtml(date)}</span></p></div><p class="foot"><span>elinux-devkit</span><span class="pageno">1</span></p>`;
}

function contentPage(title, no, bodyHtml) {
  return `<div class="page-body"><div class="md-body">${pageHead(title, no)}${bodyHtml}</div></div><p class="foot"><span>${escapeHtml(title)}</span><span class="pageno"></span></p>`;
}

/** markdown 文本 → 完整 deck HTML（不触发溢出检测）。导出供测试与其他脚本复用。 */
export function markdownToDeck(text, opts = {}) {
  const { meta, body } = splitFrontMatter(text);
  const lines = body.split('\n');
  // 取出第一行 `# 标题` 作为封面标题
  let title = opts.title || meta.title;
  const rest = [];
  let seenH1 = false;
  for (const l of lines) {
    if (!seenH1) {
      const h1 = /^#\s+(.*)$/.exec(l);
      if (h1) {
        // 标题已由 opts/meta 指定时也要消费掉原 H1，否则它会以字面量 "# T" 留在正文里
        if (!title) title = h1[1].trim();
        seenH1 = true;
        continue;
      }
      if (!l.trim()) { rest.push(l); continue; }
      seenH1 = true;                   // 没有 # 标题，按正文处理
    }
    rest.push(l);
  }
  title = title || '分析报告';
  const subtitle = opts.subtitle ?? meta.subtitle ?? '';
  const kicker = meta.kicker || '分析报告';
  const date = opts.date || meta.date || new Date().toISOString().slice(0, 10);

  const pages = splitPages(rest.join('\n'));
  for (const p of pages) if (!p.title) p.title = '概览';
  const items = pages.map((p, idx) => ({
    title: p.title,
    html: contentPage(p.title, idx + 1, renderMd(p.lines)),
  }));
  const shellPages = [
    // 实际页数 = 封面 + 正文页（之前用 items.length 把封面漏算了）
    { title: '封面', cover: true, html: coverPage({ title, subtitle, kicker, date, pageCount: items.length + 1 }) },
    ...items,
  ];
  return shell({ title, navItems: shellPages.map(p => p.title), pages: shellPages, date, extraCss: MD_CSS });
}

/** 只给溢出的 page 插入提示；pageNumbers 为 1-based（封面 = 第 1 页）。内容本身未做任何裁剪。 */
export function annotateOverflowPages(deckHtml, pageNumbers) {
  const wanted = new Set(pageNumbers);
  if (!wanted.size) return deckHtml;
  const starts = [];
  const re = /<section class="page[^"]*"[^>]*>/g;
  let m;
  while ((m = re.exec(deckHtml))) starts.push(m.index);
  const note = '<p class="clip-note">本页内容溢出 1920×1080（未裁剪，可能被遮挡或溢出）；请精简或拆页</p>';
  let out = deckHtml;
  // 从后往前插，避免前面的插入改变后面 section 的索引
  for (let i = starts.length - 1; i >= 0; i--) {
    if (!wanted.has(i + 1)) continue;
    const nextStart = i + 1 < starts.length ? starts[i + 1] : out.length;
    const close = out.lastIndexOf('</section>', nextStart - 1);
    if (close < starts[i]) continue;
    out = out.slice(0, close) + note + out.slice(close);
  }
  return out;
}

// ---------- CLI ----------

function usage() {
  return 'Usage: node md2deck.mjs <report.md> <out.html> [--title T] [--subtitle S] [--date YYYY-MM-DD] [--no-check] [--allow-overflow]';
}

function main(argv) {
  const pos = [];
  const opts = {};
  const flags = new Set();
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--title' || a === '--subtitle' || a === '--date') { opts[a.slice(2)] = argv[++i]; continue; }
    if (a === '-h' || a === '--help') { console.error(usage()); return 0; }
    if (a.startsWith('--')) { flags.add(a); continue; }
    pos.push(a);
  }
  if (pos.length !== 2) { console.error(usage()); return 2; }
  const [input, output] = pos;

  let text;
  try { text = fs.readFileSync(input, 'utf8'); }
  catch (e) { console.error(`[md2deck] 读不到输入: ${e.message}`); return 2; }

  let deck = markdownToDeck(text, opts);
  const pageCount = (deck.match(/<section class="page/g) || []).length;
  const result = { ok: true, pages: pageCount, overflow: [], checked: false, output };

  if (!flags.has('--no-check')) {
    const chrome = findChrome(process.env);
    if (!chrome) {
      console.error('[md2deck] 未找到 Chrome/Edge：跳过溢出检测（可用 ARCHIFY_CHROME 指定，或加 --no-check）。');
    } else {
      const m = measureDeck(deck, chrome);
      result.checked = true;
      result.overflow = m.pages.filter(p => p.height > STAGE_H || p.width > STAGE_W)
        .map(p => ({ page: p.i + 1, title: p.title, width: p.width, height: p.height,
                     by: Math.max(p.height - STAGE_H, p.width - STAGE_W) }));
    }
  }

  if (result.overflow.length && !flags.has('--allow-overflow')) {
    result.ok = false;
    console.log(JSON.stringify(result));
    console.error('溢出 ' + result.overflow.length + ' 页（1920×1080 内放不下），请精简对应页或拆成两个 `##` 页后重跑：\n'
      + result.overflow.map(o => `  第 ${o.page} 页「${o.title}」 高 ${o.height}px / 宽 ${o.width}px，超出 ${o.by}px`).join('\n'));
    return 1;
  }
  if (result.overflow.length) {
    // 只标真正溢出的页；不裁剪任何内容，提示文案必须如实写"未裁剪"
    deck = annotateOverflowPages(deck, result.overflow.map(o => o.page));
    result.overflow_marked = result.overflow.map(o => o.page);
    result.cropped = false;
  }
  fs.writeFileSync(output, deck);
  console.log(JSON.stringify(result));
  return 0;
}

if (process.argv[1] && /md2deck\.mjs$/.test(process.argv[1])) {
  try { process.exitCode = main(process.argv.slice(2)); }
  catch (e) { console.error(e.message); process.exitCode = 2; }
}
