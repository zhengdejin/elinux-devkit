import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { findChrome, measureDeck, cropSvgInDeck, buildDeck, parseExplainer } from './build_deck.mjs';

const here = fileURLToPath(new URL('.', import.meta.url));
const chrome = findChrome(process.env);
const skip = chrome ? false : 'no Chrome/Edge';
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'el-archify-test-'));
const CLI = path.join(here, 'build_deck.mjs');

// 夹具：fixtures/smoke.html（真实 explainer 产物，1 个图面板）；overflow.html 由 smoke 改大字号制造溢出
function fixture(name) { return path.join(here, 'fixtures', name); }

function run(input, output, extra = []) {
  const out = path.join(tmp, output);
  const r = spawnSync(process.execPath, [CLI, input, out, ...extra], { encoding: 'utf8', env: { ...process.env, ARCHIFY_UPDATE_CHECK_DISABLED: '1' } });
  const last = (r.stdout || '').trim().split('\n').pop();
  let receipt = null; try { receipt = JSON.parse(last); } catch { /* non-json */ }
  return { ...r, receipt, out };
}

test('findChrome returns an existing path or null', { skip }, () => {
  assert.ok(fs.existsSync(chrome), chrome);
});

test('measureDeck reports per-page scroll size and SVG boxes at 1920x1080', { skip }, () => {
  const deck = buildDeck(parseExplainer(fs.readFileSync(fixture('smoke.html'), 'utf8')), { date: '2026-11-30' });
  const m = measureDeck(deck, chrome);
  assert.equal(m.pages.length, 4);
  assert.ok(m.pages.every(p => typeof p.height === 'number' && p.height > 0));
  assert.ok(m.pages[2].svgBoxes.length >= 1, 'diagram page has svg boxes');
  const box = m.pages[2].svgBoxes[0];
  assert.equal(box.viewBox.length, 4); assert.equal(box.bbox.length, 4);
  assert.ok(box.bbox[2] > 0 && box.bbox[3] > 0, 'bbox has positive size');
});

test('cropSvgInDeck replaces viewBox with bbox and sets --native-width', () => {
  const deck = '<section class="page" data-title="P"><div class="diagram-preview" style="--native-width:560px"><svg viewBox="0 0 1000 800"><rect x="10" y="20" width="100" height="50"/></svg></div></section>';
  const out = cropSvgInDeck(deck, [{ i: 0, svgBoxes: [{ viewBox: [0, 0, 1000, 800], bbox: [10, 20, 100, 50], width: 1000 }] }]);
  assert.match(out, /viewBox="-2 8 124 74"/);   // bbox + 12 padding
  assert.match(out, /--native-width:124px/);
});

test('cropSvgInDeck keeps the scoped <style> between .diagram-preview and <svg> (SVG theme vars)', () => {
  const deck = '<section class="page" data-title="P"><div class="diagram-preview preview-x" data-theme="light"><style>.preview-x[data-theme="light"]{--text:#111}</style><svg viewBox="0 0 1000 800"><rect/></svg></div></section>';
  const out = cropSvgInDeck(deck, [{ i: 0, svgBoxes: [{ viewBox: [0, 0, 1000, 800], bbox: [10, 20, 100, 50] }] }]);
  assert.match(out, /<div class="diagram-preview preview-x" data-theme="light"[^>]*><style>\.preview-x\[data-theme="light"\]\{--text:#111\}<\/style><svg/);
});

test('CLI: smoke deck passes, crops SVG, no overflow', { skip }, () => {
  const r = run(fixture('smoke.html'), 'smoke.deck.html');
  assert.equal(r.status, 0, r.stdout + r.stderr);
  assert.equal(r.receipt.ok, true); assert.equal(r.receipt.checked, true); assert.equal(r.receipt.overflow.length, 0);
  assert.ok(r.receipt.cropped >= 1, 'at least one svg cropped');
  const html = fs.readFileSync(r.out, 'utf8');
  assert.doesNotMatch(html, /prefers-color-scheme:dark|diagram-semantics|diagram-actions/);
  assert.match(html, /id="nav"[\s\S]*probe 的调用顺序/);
});

test('CLI: overflowing deck exits 1 and names the panel', { skip }, () => {
  const r = run(fixture('overflow.html'), 'overflow.deck.html');
  assert.equal(r.status, 1, r.stdout + r.stderr);
  assert.equal(r.receipt.ok, false);
  assert.ok(r.receipt.overflow.length >= 1);
  assert.ok(r.receipt.overflow[0].title.length > 0);
  assert.ok(r.receipt.overflow[0].by > 0);
});

test('CLI: --no-check skips chrome and says so', () => {
  const r = run(fixture('smoke.html'), 'nocheck.deck.html', ['--no-check']);
  assert.equal(r.status, 0, r.stdout + r.stderr);
  assert.equal(r.receipt.checked, false);
  assert.equal(r.receipt.cropped, 0);
});

test('CLI: --allow-overflow emits a deck with a clipping notice', { skip }, () => {
  const r = run(fixture('overflow.html'), 'allow.deck.html', ['--allow-overflow']);
  assert.equal(r.status, 0, r.stdout + r.stderr);
  assert.ok(fs.existsSync(r.out));
  assert.match(fs.readFileSync(r.out, 'utf8'), /内容已裁剪/);
});
