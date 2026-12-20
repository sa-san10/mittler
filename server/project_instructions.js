// AI 指示書の正本はインストール済みのひな形。操作対象は作品共通の 3 ファイルに限定する。
'use strict';
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const atomic = require('./atomic');
const names = require('./names');
const env = require('./project_env');
const fail = require('./i18n').keyedError;

const FILES = ['AGENTS.md', 'CLAUDE.md'];
const BEGIN = '<!-- mittler:begin ', END = '<!-- mittler:end -->';
const titleRE = /^# (.+)（Mittler の作品）\r?$/m;
const claudeRE = /^# (.+)（Claude Code 向けの入口）\r?$/m;

function render(file, vars, state = names.STATE_DIR, version = env.about().version) {
  const template = fs.readFileSync(path.join(env.ROOT, 'templates', 'project', file), 'utf8');
  if (!template.trim() || !version) throw fail('prefs.instructionsFailed');
  const body = template.replaceAll(names.STATE_DIR + '/', state + '/')
    .replace(/\{\{(\w+)\}\}/g, (_, key) => String(vars[key]).replace(/[\r\n]+/g, ' ')).trimEnd();
  return BEGIN + version + ' -->\n' + body + '\n' + END;
}

function merge(file, text, block) {
  const begin = text.indexOf(BEGIN), end = text.indexOf(END);
  if (begin >= 0 || end >= 0) {
    if (begin < 0 || end < begin || begin !== text.lastIndexOf(BEGIN) || end !== text.lastIndexOf(END))
      throw fail('prefs.instructionsMarkers', { file });
    return text.slice(0, begin) + block + text.slice(end + END.length);
  }
  // 0.13 までの作品には区切りがない。標準の見出しと末尾が両方ある範囲だけを置き換える。
  const agents = file === 'AGENTS.md';
  const head = (agents ? titleRE : claudeRE).exec(text);
  if (head) {
    const tail = agents ? /^(?:- 指示がなければ、人の変更と AI の変更を分けて作業ごとにコミットします。プッシュは依頼時だけです。|- \*\*管理対象外ファイルに触れない\*\*：[^\r\n]*)$/m
      : /^@[^/\r\n]+\/guide\.md$/m;
    const rest = text.slice(head.index);
    const last = tail.exec(rest);
    if (last && (agents ? rest.includes('## 正本と中身') : rest.includes('@AGENTS.md'))) {
      const after = last.index + last[0].length;
      let notes = '';
      // 最近の区切りなしひな形では途中に足した行も標準部分の外に移す。
      if (!agents || rest.includes('## この作品での操作')) {
        const standard = new Set(block.split(/\r?\n/).map(s => s.trim()));
        const extra = rest.slice(0, after).split(/\r?\n/).filter(s => !standard.has(s.trim()));
        if (extra.length) notes = '\n\n' + extra.join('\n');
      }
      return text.slice(0, head.index) + block + notes + rest.slice(after);
    }
  }
  // 古い Claude Code の入口から、同梱ガイドと二重に読み込む行だけを外す。
  if (!agents) {
    const imports = new Set(['@AGENTS.md', ...names.STATE_DIRS.map(dir => '@' + dir + '/guide.md')]);
    text = text.split('\n').filter(line => !imports.has(line.trim()) &&
      !/^@.*[\\/]docs[\\/]スターターガイド（AI用）\.md$/.test(line.trim())).join('\n');
  }
  // 独自の文書は中身を残す。次からは区切りの内側だけを更新する。
  return (text ? text + (text.endsWith('\n') ? '\n' : '\n\n') : '') + block + '\n';
}

function variables(project, stateDir, agents, claude) {
  const id = path.basename(project);
  const cuts = fs.readdirSync(project, { withFileTypes: true })
    .filter(e => e.isFile() && /\.cut\.json$/i.test(e.name)).map(e => e.name).sort();
  // 別のシーンのタブで押しても作品名と案内先が切り替わらないようにする。
  const previous = agents.match(/^\| [\x60]([^\x60\r\n]+\.cut\.json)[\x60] \|/mi)?.[1];
  let primary;
  try { primary = JSON.parse(fs.readFileSync(path.join(stateDir, 'primary.json'), 'utf8')).timeline; } catch { /* 旧作品 */ }
  const timeline = [previous, id + '.cut.json', primary, cuts[0]].find(f => cuts.includes(f));
  if (!timeline) throw fail('prefs.instructionsFailed');
  const source = path.join(project, timeline);
  const title = agents.match(titleRE)?.[1] || claude.match(claudeRE)?.[1];
  const date = agents.match(/（(\d{4}-\d\d-\d\d) 作成）/)?.[1];
  const tl = title && date ? {} : JSON.parse(fs.readFileSync(source, 'utf8').replace(/^\uFEFF/, ''));
  return {
    TITLE: title || tl.name || id,
    DATE: date || tl.created || fs.statSync(source).birthtime.toISOString().slice(0, 10),
    ID: id, TIMELINE: timeline,
  };
}

function read(file) {
  const st = fs.lstatSync(file, { throwIfNoEntry: false });
  if (!st) return null;
  if (!st.isFile()) throw fail('prefs.instructionsFailed');
  const data = fs.readFileSync(file);
  const text = data.toString('utf8');
  if (text.includes('\0') || !Buffer.from(text).equals(data)) throw fail('prefs.instructionsFailed');
  return text;
}

function update(project) {
  const state = names.stateDirName(project), dir = path.join(project, state);
  if (!fs.lstatSync(dir).isDirectory()) throw fail('prefs.instructionsFailed');
  const info = env.about();
  const files = [...FILES, state + '/guide.md'].map(name => {
    const file = path.join(project, name);
    return { name, file, old: read(file) };
  });
  const vars = variables(project, dir, files[0].old || '', files[1].old || '');
  for (const f of files) {
    f.next = f.name === state + '/guide.md' ? env.guideText(state, info)
      : merge(f.name, f.old || '', render(f.name, vars, state, info.version));
  }
  const changed = files.filter(f => f.next !== f.old);
  const result = { version: info.version, updated: changed.map(f => f.name), backup: '' };
  if (!changed.length) return result;
  // 最初の置き換えより前に原本を全部退避。サーバーの別タブも同じフォルダを使う。
  const id = new Date().toISOString().replace(/[:.]/g, '-') + '-' + crypto.randomBytes(5).toString('hex');
  if (changed.some(f => f.old !== null)) {
    result.backup = state + '/instructions-' + id;
    const backup = path.join(project, result.backup);
    fs.mkdirSync(backup);
    for (const f of changed) if (f.old !== null)
      fs.writeFileSync(path.join(backup, path.basename(f.file)), f.old, { flag: 'wx' });
  }
  const written = [];
  try {
    for (const f of changed) {
      if (read(f.file) !== f.old) throw fail('prefs.instructionsChanged');
      atomic.write(f.file, f.next, '.' + id + '.part');
      written.push(f);
    }
    return result;
  } catch (err) {
    for (const f of written.reverse()) {
      if (read(f.file) !== f.next) continue;
      if (f.old === null) fs.unlinkSync(f.file);
      else atomic.write(f.file, f.old, '.' + id + '.part');
    }
    throw err;
  }
}

module.exports = { FILES, render, update };
