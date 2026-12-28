import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { markdownToDeck, annotateOverflowPages } from './md2deck.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const CLI = path.join(here, 'md2deck.mjs');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'el-md2deck-'));

const SAMPLE = `---
subtitle: 一次 probe NULL 解引用分析
kicker: 故障分析报告
---

# sht30 probe 空指针：根因与修复

## 结论摘要

**根因**：\`sht30_probe()\` 在驱动匹配失败后仍解引用 \`of_node\`。

| 项 | 值 |
|---|---|
| 内核 | 6.1.75 |
| 置信度 | {good:高} |

> 注意：先验证再修复。

## 验证步骤

1. 在 probe 中加打印
   - 子项 A
   - 子项 B
2. 打开 KASAN

\`\`\`c
static int sht30_probe(struct i2c_client *client)
{
	return 0;
}
\`\`\`
`;

function run(args) {
  // 用临时文件而非 pipe 捕获输出：受限 Windows 沙箱里 node:child_process 的 pipe 会 EPERM。
  const base = path.join(tmp, `run-${run.seq = (run.seq || 0) + 1}`);
  const outFile = `${base}.out`, errFile = `${base}.err`;
  const outFd = fs.openSync(outFile, 'w'), errFd = fs.openSync(errFile, 'w');
  let r;
  try {
    r = spawnSync(process.execPath, [CLI, ...args], { stdio: ['ignore', outFd, errFd] });
  } finally {
    fs.closeSync(outFd); fs.closeSync(errFd);
  }
  const stdout = fs.readFileSync(outFile, 'utf8');
  const stderr = fs.readFileSync(errFile, 'utf8');
  const last = (stdout || '').trim().split('\n').pop();
  let receipt = null; try { receipt = JSON.parse(last); } catch { /* */ }
  return { ...r, stdout, stderr, receipt };
}

test('markdownToDeck: cover, one page per ##, shell chrome, styles from build_deck', () => {
  const html = markdownToDeck(SAMPLE);
  assert.match(html, /data-style="clean"/);
  assert.match(html, /id="stage"/);
  assert.match(html, /id="style-select"/);
  assert.match(html, /id="fullscreen"/);
  assert.match(html, /ArrowRight/);                       // 翻页脚本来自 build_deck
  assert.match(html, /--accent:#2457d6/);                 // clean 令牌来自 deckCss
  assert.match(html, /<h1>sht30 probe 空指针：根因与修复<\/h1>/);
  assert.match(html, /一次 probe NULL 解引用分析/);
  assert.match(html, /故障分析报告/);
  // 2 个 ## 页 + 封面 = 3 个 section.page
  assert.equal((html.match(/<section class="page/g) || []).length, 3);
  assert.match(html, /data-title="结论摘要"/);
  assert.match(html, /data-title="验证步骤"/);
});

test('markdownToDeck: inline code, bold, table, callout, badge, nested list, code fence', () => {
  const html = markdownToDeck(SAMPLE);
  assert.match(html, /<code>sht30_probe\(\)<\/code>/);
  assert.match(html, /<strong>根因<\/strong>/);
  assert.match(html, /<table><thead><tr><th>项<\/th><th>值<\/th><\/tr><\/thead>/);
  assert.match(html, /<span class="good">高<\/span>/);
  assert.match(html, /<div class="callout">/);
  assert.match(html, /<ol><li>在 probe 中加打印<ul><li>子项 A<\/li><li>子项 B<\/li><\/ul><\/li><li>打开 KASAN<\/li><\/ol>/);
  assert.match(html, /<div class="snippet">[\s\S]*static int sht30_probe/);
});

test('markdownToDeck: no frontmatter and no ## still yields cover + one page', () => {
  const html = markdownToDeck('# 只有标题\n\n一段正文。\n');
  assert.equal((html.match(/<section class="page/g) || []).length, 2);
  assert.match(html, /<p>一段正文。<\/p>/);
});

test('CLI: --no-check writes deck and reports receipt', () => {
  const md = path.join(tmp, 'r.md'); const out = path.join(tmp, 'r.html');
  fs.writeFileSync(md, SAMPLE);
  const r = run([md, out, '--no-check']);
  assert.equal(r.status, 0, r.stdout + r.stderr);
  assert.equal(r.receipt.ok, true);
  assert.equal(r.receipt.checked, false);
  assert.match(fs.readFileSync(out, 'utf8'), /id="nav"/);
});

test('CLI: missing input exits 2', () => {
  const r = run([path.join(tmp, 'nope.md'), path.join(tmp, 'x.html'), '--no-check']);
  assert.equal(r.status, 2);
});

test('markdownToDeck: cover page count includes the cover itself', () => {
  const html = markdownToDeck('# T\n\n## A\n\nhello\n\n## B\n\nworld\n', { date: '2026-01-01' });
  assert.equal((html.match(/<section class="page/g) || []).length, 3);
  assert.match(html, /<span>3 页<\/span>/);
  assert.doesNotMatch(html, /<span>2 页<\/span>/);
});

test('markdownToDeck: opts.title consumes the source H1 instead of leaking "# T"', () => {
  const html = markdownToDeck('# T\n\n## A\n\nx\n', { title: 'OVERRIDE', date: '2026-01-01' });
  assert.match(html, /<h1>OVERRIDE<\/h1>/);
  assert.doesNotMatch(html, /<p># T<\/p>/);
  assert.match(html, /data-title="A"/);
  // frontmatter 的 title 覆盖时同样消费正文 H1
  const metaHtml = markdownToDeck('---\ntitle: META\n---\n# T\n\n## A\n\nx\n', { date: '2026-01-01' });
  assert.match(metaHtml, /<h1>META<\/h1>/);
  assert.doesNotMatch(metaHtml, /<p># T<\/p>/);
});

test('markdownToDeck: markdown link href only allows safe URL schemes', () => {
  const html = markdownToDeck(
    '# T\n\n[bad](javascript:alert(1)) [bad2](data:text/html;base64,PHNjcmlwdD4=) '
    + '[bad3](vbscript:msgbox(1)) [ok](https://example.com/a?x=1&y=2) [rel](./x.html) '
    + '[anchor](#sec) [mail](mailto:a@b.com) [tel](tel:+123)\n',
    { date: '2026-01-01' });
  assert.doesNotMatch(html, /href="\s*(?:javascript|data|vbscript|file):/i);
  assert.match(html, /<span class="link-blocked">bad<\/span>/);
  assert.match(html, /<span class="link-blocked">bad2<\/span>/);
  assert.match(html, /<a href="https:\/\/example\.com\/a\?x=1&amp;y=2">ok<\/a>/);
  assert.match(html, /<a href="\.\/x\.html">rel<\/a>/);
  assert.match(html, /<a href="#sec">anchor<\/a>/);
  assert.match(html, /<a href="mailto:a@b\.com">mail<\/a>/);
  assert.match(html, /<a href="tel:\+123">tel<\/a>/);
});

test('annotateOverflowPages: marks only overflowing pages and truthfully says 未裁剪', () => {
  const html = markdownToDeck('# T\n\n## A\n\nhello\n\n## B\n\nworld\n', { date: '2026-01-01' });
  assert.equal(annotateOverflowPages(html, []), html);
  const marked = annotateOverflowPages(html, [2]);
  const sections = marked.split(/(?=<section class="page)/).filter(s => s.startsWith('<section class="page'));
  assert.equal(sections.length, 3);
  assert.doesNotMatch(sections[0], /<p class="clip-note">/);
  assert.match(sections[1], /<p class="clip-note">/);
  assert.doesNotMatch(sections[2], /<p class="clip-note">/);
  assert.match(sections[1], /未裁剪/);
  assert.doesNotMatch(sections[1], /已裁剪/);
  // 除提示外正文原样保留，没有任何裁剪
  assert.equal(marked.replace(/<p class="clip-note">[^<]*<\/p>/g, ''), html);
});

test('CLI: --no-check writes no clipping note even with --allow-overflow', () => {
  const md = path.join(tmp, 'no-check-overflow.md'); const out = path.join(tmp, 'no-check-overflow.html');
  fs.writeFileSync(md, SAMPLE);
  const r = run([md, out, '--no-check', '--allow-overflow']);
  assert.equal(r.status, 0, r.stdout + r.stderr);
  assert.equal(r.receipt.ok, true);
  assert.doesNotMatch(fs.readFileSync(out, 'utf8'), /<p class="clip-note">/);
});
