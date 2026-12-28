import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { pickDiagram, pickExplainer, splitSections } from './pick_ref.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const CLI = path.join(here, 'pick_ref.mjs');

function run(args) {
  return spawnSync(process.execPath, [CLI, ...args], { encoding: 'utf8' });
}

test('pickDiagram returns only the requested diagram example', () => {
  const r = pickDiagram('sequence');
  assert.ok(!r.error, r.error);
  assert.match(r.text, /## `sequence`/);
  assert.match(r.text, /i2c probe/i);
  assert.doesNotMatch(r.text, /## `architecture`/);
  assert.match(r.text, /速查/);
});

test('pickDiagram rejects unknown type', () => {
  const r = pickDiagram('nope');
  assert.ok(r.error && /architecture/.test(r.error));
});

test('pickExplainer defaults to the four skill-named sections', () => {
  const r = pickExplainer();
  assert.ok(!r.error, r.error);
  assert.match(r.text, /^## Draft/m);
  assert.match(r.text, /^## Compact native diagrams/m);
  assert.match(r.text, /^## Directive reference/m);
  assert.match(r.text, /^## Delivery/m);
  assert.doesNotMatch(r.text, /^## Charts/m);
  assert.doesNotMatch(r.text, /^## Writing/m);
});

test('pickExplainer accepts section names (normalized)', () => {
  const r = pickExplainer(['Writing']);
  assert.ok(!r.error, r.error);
  assert.match(r.text, /^## Writing/m);
  // prefix match
  const r2 = pickExplainer(['panels-and-layout']);
  assert.ok(!r2.error, r2.error);
  assert.match(r2.text, /^## Panels and layout/m);
  // 前缀有歧义时报错提示
});

test('pickExplainer reports ambiguity for a short prefix', () => {
  const r = pickExplainer(['panel']);
  assert.ok(r.error && /歧义/.test(r.error));
});

test('pickExplainer rejects unknown section and lists valid ones', () => {
  const r = pickExplainer(['nonexistent']);
  assert.ok(r.error && /available|没有节/.test(r.error));
});

test('splitSections is fence-aware', () => {
  const secs = splitSections('## A\n```\n## not a heading\n```\n## B\n');
  assert.deepEqual(secs.map(s => s.norm), ['a', 'b']);
});

test('CLI list, diagram, explainer, error exits', () => {
  let r = run(['list']);
  assert.equal(r.status, 0);
  assert.match(r.stdout, /architecture/);
  assert.match(r.stdout, /compact-native-diagrams/);

  r = run(['diagram', 'workflow']);
  assert.equal(r.status, 0);
  assert.match(r.stdout, /## `workflow`/);

  r = run(['explainer', 'delivery']);
  assert.equal(r.status, 0);
  assert.match(r.stdout, /## Delivery/);

  r = run(['diagram', 'zzz']);
  assert.equal(r.status, 2);

  r = run([]);
  assert.equal(r.status, 0); // usage to stderr
});
