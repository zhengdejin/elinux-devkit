import { test } from 'node:test';
import assert from 'node:assert/strict';
import { buildDeck, parseExplainer, deckCss } from './build_deck.mjs';
import { FIXTURE } from './fixture.mjs';

test('deckCss maps the native SVG accent to html-style teal and keeps text on ink/muted', () => {
  const css = deckCss();
  assert.match(css, /\.diagram-preview\[data-theme="light"\]\{[^}]*--arrow-emphasis:var\(--accent\)/);
  assert.match(css, /--reader-accent:var\(--accent\)/);
  assert.match(css, /--mask:var\(--surface\)/);
  assert.doesNotMatch(css, /prefers-color-scheme/);
});

test('deckCss sizes the SVG to fill the page without scroll', () => {
  const css = deckCss();
  assert.match(css, /\.diagram-preview>svg\{[^}]*width:100%/);
  assert.match(css, /\.diagram-preview>svg\{[^}]*max-height:100%/);
  assert.match(css, /\.diagram-preview\{[^}]*overflow:hidden/);
});

test('deckCss has guided two-column rule without JS variable', () => {
  const css = deckCss();
  assert.match(css, /\.guided\{[^}]*display:flex/);
  assert.match(css, /\.guided>\.guide-figure\{[^}]*flex:1 1 58%/);
  assert.match(css, /\.guided>\.guide-text\{[^}]*flex:1 1 38%/);
  assert.doesNotMatch(css, /--guide-figure/);
});

test('deckCss carries archify clean tokens and drops the old elinux look', () => {
  const css = deckCss();
  for (const v of ['--paper:#f4f5f7', '--panel:#fff', '--ink:#111318', '--secondary:#2c3038',
    '--muted:#6a707c', '--accent:#2457d6', '--accent-soft:#eaf0fd', '--good:#13834b',
    '--bad:#c4321f', '--rule:#e5e7eb', '--shadow:']) assert.ok(css.includes(v), v);
  assert.match(css, /--sans:-apple-system,BlinkMacSystemFont/);
  assert.ok(!css.includes('Alibaba PuHuiTi'), 'no PuHuiTi');
  assert.ok(!css.includes('DIN Alternate'), 'no DIN');
  assert.ok(!css.includes('#0d9488'), 'no teal');
  assert.ok(!css.includes('#0b1220'), 'no deep-blue');
});

test('deck pages sit as archify cards on the paper background', () => {
  const css = deckCss();
  assert.match(css, /\.page\{[^}]*background:var\(--paper\)/);
  assert.match(css, /\.page-body\{[^}]*background:var\(--panel\)/);
  assert.match(css, /\.page-body\{[^}]*border:1px solid var\(--rule\)/);
  assert.match(css, /\.page-body\{[^}]*border-radius:12px/);
  assert.match(css, /\.page-body\{[^}]*box-shadow:var\(--shadow\)/);
});

test('deckCss styles explainer components that reader.css used to provide', () => {
  const css = deckCss();
  for (const sel of ['.verdict', '.reasons li', '.steps li', '.callout', '.facts', 'table', 'thead th', 'td', '.snippet', '.metric-value', '.good', '.caution', '.bad', '.panel-head h2', '.diagram-title']) {
    assert.ok(css.includes(sel), sel);
  }
});

test('deckCss embeds the four archify light palettes verbatim', () => {
  const css = deckCss();
  assert.match(css, /\[data-style=editorial\]\{[^}]*--accent:#9c2f1f/);
  assert.match(css, /\[data-style=product\]\{[^}]*--accent:#5b4bf5/);
  assert.match(css, /\[data-style=swiss\]\{[^}]*--accent:#ff4f00/);
  assert.match(css, /\[data-style=swiss\]\{[^}]*--rule-strong:#000/);
  assert.match(css, /\[data-style=editorial\]\{[^}]*--paper:#f6f2ea/);
});

test('cover uses archify masthead styling, not the dark gradient', () => {
  const css = deckCss();
  assert.match(css, /\.page\.cover\{[^}]*background:var\(--paper\)/);
  assert.match(css, /\.cover-body h1\{[^}]*color:var\(--ink\)/);
  assert.match(css, /\.cover-body \.kicker\{[^}]*color:var\(--accent\)/);
  assert.ok(!/linear-gradient\(135deg,#0b1220/.test(css), 'no dark cover gradient');
  const html = buildDeck(parseExplainer(FIXTURE), { date: '2026-11-30' });
  assert.doesNotMatch(html, /cover-grid/, 'no grid texture element');
  assert.match(html, /<section class="page cover(?: on)?" data-title="封面">[\s\S]*class="cover-body"[\s\S]*class="kicker"[\s\S]*<h1>/);
});

test('explainer components are re-themed to archify tokens', () => {
  const css = deckCss();
  assert.match(css, /\.verdict\{[^}]*background:var\(--accent-soft\)/);
  assert.match(css, /\.verdict\{[^}]*inset[^;]*var\(--accent\)/);
  assert.match(css, /\.panel-no\{[^}]*background:var\(--badge\)/);
  assert.match(css, /\.panel-no\{[^}]*color:var\(--badge-ink\)/);
  assert.match(css, /thead th\{[^}]*color:var\(--muted\)/);
  assert.ok(!css.includes('#0f172a'), 'no hardcoded dark table head');
});

test('native diagram node/lane tokens follow the active style', () => {
  const css = deckCss();
  assert.match(css, /\.diagram-preview\.diagram-preview\[data-theme="light"\]\{[^}]*--frontend-stroke:var\(--rule-strong\)/);
  assert.match(css, /\.diagram-preview\.diagram-preview\[data-theme="light"\]\{[^}]*--backend-fill:var\(--accent-soft\)/);
  assert.match(css, /\.diagram-preview\.diagram-preview\[data-theme="light"\]\{[^}]*--backend-stroke:color-mix\(in srgb,var\(--accent\) 50%,var\(--rule\)\)/);
  assert.match(css, /\.diagram-preview\.diagram-preview\[data-theme="light"\]\{[^}]*--database-stroke:var\(--rule-strong\)/);
});

test('charts use archify series and accent tokens', () => {
  const css = deckCss();
  assert.match(css, /\.chart\{[^}]*--pele-series-1:var\(--accent\)/);
  assert.match(css, /\.chart\{[^}]*--pele-series-2:var\(--caution\)/);
  assert.match(css, /\.chart\{[^}]*--pele-border:var\(--rule-strong\)/);
  assert.match(css, /\[data-style=editorial\] \.chart,\[data-style=swiss\] \.chart\{[^}]*--pele-series-1:color-mix/);
});

test('table and sources sizes match the html-style scale', () => {
  const css = deckCss();
  assert.match(css, /table\{[^}]*font-size:18px/);
  assert.match(css, /\.sources li,\.typical-footnotes li\{[^}]*font-size:15px/);
});

test('style dropdown and fullscreen button are styled in the header', () => {
  const css = deckCss();
  assert.match(css, /\.styles select\{[^}]*background:var\(--panel\)/);
  assert.match(css, /#fullscreen\{[^}]*border-radius:8px/);
  assert.match(css, /:fullscreen[^{]*\{[^}]*background:var\(--paper\)/);
  assert.ok(!css.includes('.styles button'), 'old style buttons removed');
});

test('built deck has one .page per panel with data-title for nav', () => {
  const html = buildDeck(parseExplainer(FIXTURE), { date: '2026-11-30' });
  const pages = [...html.matchAll(/<section class="page[^"]*" data-title="([^"]+)"/g)].map(m => m[1]);
  assert.deepEqual(pages, ['封面', '结论', 'P1', '来源']);
});
