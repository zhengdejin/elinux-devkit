#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// pick_ref.mjs —— 按需取 ep-archify 参考文档的单个片段，避免整读大文件
//
// 用法:
//   node pick_ref.mjs list                        列出可用图型 / explainer 节名
//   node pick_ref.mjs diagram <type>              取 references/diagram-examples.md 中该图型的示例
//   node pick_ref.mjs explainer [section ...]     取 explainer-authoring.md 的指定节；
//                                                 缺省 = Draft / Compact native diagrams /
//                                                 Directive reference / Delivery（技能点名的四节）
//   node pick_ref.mjs explainer draft writing     （可一次取多节，按原文件顺序输出）
//
// 图型 <type>: architecture | workflow | sequence | dataflow | lifecycle | erd | class | tree | timeline | waterfall
// 节名归一化: 小写、非字母数字转 '-'，支持前缀匹配（如 draft / diagrams / directives / delivery / writing …）
// 退出码: 0 成功；2 参数错误或找不到匹配

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const DIAGRAM_EXAMPLES = path.resolve(here, '../references/diagram-examples.md');
const EXPLAINER_AUTHORING = path.resolve(here, '../../../external/archify/references/explainer-authoring.md');

const DIAGRAM_TYPES = ['architecture', 'workflow', 'sequence', 'dataflow', 'lifecycle',
                       'erd', 'class', 'tree', 'timeline', 'waterfall'];

// explainer-authoring 的缺省四节（el-archify SKILL.md 场景二点名）
const DEFAULT_EXPLAINER_SECTIONS = ['draft', 'compact-native-diagrams', 'directive-reference', 'delivery'];

const norm = s => String(s).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');

/** 按 fence 感知切分 `## ` 节；返回 [{ title, norm, lines: [...] }] */
export function splitSections(text) {
  const lines = text.replace(/\r\n?/g, '\n').split('\n');
  const sections = [];
  let fence = false;
  let cur = null;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (/^\s*(```|~~~)/.test(line)) fence = !fence;
    if (!fence && /^##\s+/.test(line)) {
      if (cur) sections.push(cur);
      const title = line.replace(/^##\s+/, '').trim();
      cur = { title, norm: norm(title.replace(/^(?:`[^`]+`\s*——?\s*)/, '')), lines: [line] };
    } else if (cur) {
      cur.lines.push(line);
    }
  }
  if (cur) sections.push(cur);
  return sections;
}

function readText(p) {
  if (!fs.existsSync(p)) throw new Error(`参考文档不存在: ${p}`);
  return fs.readFileSync(p, 'utf8');
}

/** 取单个图型示例；同时带上速查表那一行的“场景 / 起草要点”。 */
export function pickDiagram(type, file = DIAGRAM_EXAMPLES) {
  const t = String(type).toLowerCase().replace(/[`\s]/g, '');
  if (!DIAGRAM_TYPES.includes(t)) {
    return { error: `未知图型 "${type}"；可用: ${DIAGRAM_TYPES.join(', ')}` };
  }
  const text = readText(file);
  const lines = text.replace(/\r\n?/g, '\n').split('\n');
  // 速查表行：| `type` | 场景 | 要点 |
  const quickRe = new RegExp('^\\|\\s*`' + t + '`\\s*\\|');
  const quick = lines.find(l => quickRe.test(l));
  const sections = splitSections(text);
  const sec = sections.find(s => new RegExp('^`' + t + '`').test(s.title.replace(/^##\s*/, '')));
  if (!sec) return { error: `diagram-examples.md 中没有找到 "${t}" 的示例节` };
  const out = [];
  if (quick) {
    const cells = quick.replace(/^\||\|$/g, '').split('|').map(c => c.trim());
    out.push(`> 速查（图型 → 嵌入式场景）: 场景=${cells[1] || ''}；要点=${cells[2] || ''}`);
    out.push('');
  }
  out.push(sec.lines.join('\n').replace(/\s+$/, ''));
  return { text: out.join('\n') + '\n' };
}

/** 取 explainer-authoring 的指定节（归一化名精确或唯一前缀匹配），按原文件顺序输出。 */
export function pickExplainer(names = DEFAULT_EXPLAINER_SECTIONS, file = EXPLAINER_AUTHORING) {
  const text = readText(file);
  const sections = splitSections(text);
  const wanted = new Set();
  for (const raw of names) {
    const n = norm(raw);
    if (!n) continue;
    let hits = sections.filter(s => s.norm === n);
    if (!hits.length) hits = sections.filter(s => s.norm.startsWith(n) || s.norm.includes(n));
    if (!hits.length) {
      return { error: `explainer-authoring.md 中没有节 "${raw}"；可用: ${sections.map(s => s.norm).join(', ')}` };
    }
    if (hits.length > 1) {
      return { error: `节名 "${raw}" 有歧义（${hits.map(h => h.norm).join(' / ')}），写长一点` };
    }
    wanted.add(hits[0]);
  }
  const picked = sections.filter(s => wanted.has(s));
  return { text: picked.map(s => s.lines.join('\n').replace(/\s+$/, '')).join('\n\n---\n\n') + '\n' };
}

function listAll() {
  return [
    '图型（diagram <type>）: ' + DIAGRAM_TYPES.join(' '),
    'explainer 节（explainer [section...]，缺省四节已加 *）:',
    ...splitSections(readText(EXPLAINER_AUTHORING)).map(s =>
      `  ${DEFAULT_EXPLAINER_SECTIONS.includes(s.norm) ? '*' : ' '} ${s.norm}  —  ${s.title}`),
  ].join('\n');
}

function usage() {
  return 'Usage: node pick_ref.mjs list | diagram <type> | explainer [section ...]';
}

function main(argv) {
  const [cmd, ...rest] = argv;
  if (!cmd || cmd === '-h' || cmd === '--help') { console.error(usage()); return 0; }
  if (cmd === 'list') { console.log(listAll()); return 0; }
  if (cmd === 'diagram') {
    if (!rest[0]) { console.error(usage()); return 2; }
    const r = pickDiagram(rest[0]);
    if (r.error) { console.error('[pick_ref] ' + r.error); return 2; }
    process.stdout.write(r.text);
    return 0;
  }
  if (cmd === 'explainer') {
    const r = pickExplainer(rest.length ? rest : undefined);
    if (r.error) { console.error('[pick_ref] ' + r.error); return 2; }
    process.stdout.write(r.text);
    return 0;
  }
  console.error(usage());
  return 2;
}

if (process.argv[1] && /pick_ref\.mjs$/.test(process.argv[1])) {
  try { process.exitCode = main(process.argv.slice(2)); }
  catch (e) { console.error('[pick_ref] ' + e.message); process.exitCode = 2; }
}
