import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { parseExplainer, stripForDeck, buildDeck } from './build_deck.mjs';
import { FIXTURE } from './fixture.mjs';


test('parseExplainer extracts title from masthead data-title, not <title>', () => {
  const p = parseExplainer(FIXTURE);
  assert.equal(p.title, 'T');
  assert.match(p.answer, /结论文字/);
  assert.deepEqual(p.panels.map(x => x.id), ['panel-p1']);
  assert.equal(p.panels[0].guided, true);
  assert.equal(p.panels[0].title, 'P1');
  assert.match(p.sources, /source-a/);
  assert.match(p.footnotes, /fn1/);
  assert.match(p.styles, /\.preview-d/);
});

test('stripForDeck removes interactive, layout and dark-mode pieces, keeps SVG', () => {
  const out = stripForDeck(parseExplainer(FIXTURE).panels[0].html, 1);
  assert.doesNotMatch(out, /diagram-actions|data-open-diagram|data-copy/);
  assert.doesNotMatch(out, /diagram-semantics/);
  assert.doesNotMatch(out, /class="panel-id"/);
  assert.doesNotMatch(out, /href="#diagram-/);
  assert.doesNotMatch(out, /\bspan\d+|data-row=|data-span-/);
  assert.doesNotMatch(out, /board-spacer/);
  assert.doesNotMatch(out, /prefers-color-scheme:dark/);
  assert.match(out, /<svg[\s\S]*<\/svg>/);
  assert.match(out, /panel-no">1</);
  assert.match(out, /data-theme="light"/, 'preview is pinned to light theme');
});

test('buildDeck emits html-style shell: stage, cover, nav, keyboard script, one page per panel', () => {
  const html = buildDeck(parseExplainer(FIXTURE), { date: '2026-11-30' });
  assert.match(html, /id="stage"/);
  assert.match(html, /<section class="page cover(?: on)?" data-title="封面"/);
  assert.match(html, /id="nav"/);
  assert.match(html, /ArrowRight/);
  assert.match(html, /id="counter"/);
  const pages = [...html.matchAll(/<section class="page[^"]*" data-title="([^"]+)"/g)].map(m => m[1]);
  assert.deepEqual(pages, ['封面', '结论', 'P1', '来源']);
  assert.doesNotMatch(html, /prefers-color-scheme:dark|diagram-semantics|diagram-actions/);
});

test('deck defaults to clean style and offers a four-style dropdown', () => {
  const html = buildDeck(parseExplainer(FIXTURE), { date: '2026-11-30' });
  assert.match(html, /<html lang="zh-CN" data-style="clean"/);
  assert.match(html, /<select id="style-select"[^>]*aria-label="视觉风格"/);
  for (const s of ['clean', 'editorial', 'product', 'swiss']) assert.match(html, new RegExp(`<option value="${s}">`));
  assert.match(html, /elinux-deck-style/);
  assert.match(html, /try\{[^\n]*localStorage/); // 持久化有兜底
  assert.match(html, /ArrowRight/); // 翻页键盘未丢
  assert.match(html, /#p/);         // hash 定位未丢
});

test('deck exposes a fullscreen toggle', () => {
  const html = buildDeck(parseExplainer(FIXTURE), { date: '2026-11-30' });
  assert.match(html, /<button type="button" id="fullscreen"[^>]*aria-label="全屏"/);
  assert.match(html, /requestFullscreen/);
  assert.match(html, /exitFullscreen/);
  assert.match(html, /fullscreenchange/);
});

test('parseExplainer throws a located error when archify anchors are missing', () => {
  assert.throws(() => parseExplainer('<html><body><p>nothing</p></body></html>'), /archify 结构变化/);
  assert.throws(() => parseExplainer('<html data-archify-artifact="explainer"><body><main id="board"></main></body></html>'), /archify 结构变化/);
});

test('CLI: exit 2 on bad args', () => {
  const r = spawnSync(process.execPath, [fileURLToPath(new URL('./build_deck.mjs', import.meta.url))], { encoding: 'utf8' });
  assert.equal(r.status, 2);
});
