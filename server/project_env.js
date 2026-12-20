// Mittler：作品の状態フォルダ（.mittler/。前からの作品は .claude-cut/）に、その PC 用のファイルを書く（2026-11-13 パッケージ化）。Node の標準だけ。
// 作品のファイル（AGENTS.md・CLAUDE.md・.claude/settings.json）に Mittler の絶対パスを書かないため、PC ごとに変わるものはここに置く
// （状態フォルダは git に入らない。作品を別の PC に写しても、拡張の版が上がって置き場が変わっても、開けば書き直される）：
//   env.json  … Mittler の場所・版・描く python・ffmpeg・Blender・言葉など（エージェントと道具が読む。鍵・トークンは入れない：トークンは server.json）
//   guide.md  … Mittler の AI 用ガイド（docs/スターターガイド（AI用）.md）の写し。作品の CLAUDE.md が `@.mittler/guide.md` で読み込む
//               （作品の中なので Claude Code の取り込みの許可が要らない。git に入らないファイルでも取り込まれることを claude -p で確かめた）
//   hook.py・api.py・engine.py … templates/state/ の中継（env.json の場所の tools/mittler_state.py・tools/mittler_api.py・`python -m mittler` を呼ぶ）
// 書くとき：拡張（サーバー）が作品を開いたとき（server.js の start。描く python が決まったらもう一度）と、新しい作品を作ったとき（tools/new_project.js）。
// 中身が同じなら書かない（ファイルの時刻を変えない）。書けなくても作品は開く（ログに出すだけ）。
'use strict';
const fs = require('fs');
const path = require('path');
const NAMES = require('./names');
const ATOMIC = require('./atomic');

const ROOT = path.resolve(__dirname, '..');
const GUIDE = path.join(ROOT, 'docs', 'スターターガイド（AI用）.md');
const RELAYS = ['hook.py', 'api.py', 'engine.py'];  // templates/state/ から写す中継

function guideText(stateName, a = about()) {
  const guide = fs.readFileSync(GUIDE, 'utf8');
  if (!guide.trim()) throw new Error('Empty Mittler guide');
  const head = `<!-- Mittler ${a.version}（${a.kind}）の docs/スターターガイド（AI用）.md の写し。作品を開くたびに書き直す（直さない）。` +
    `この中の docs/・tools/・pyengine/ などは Mittler の場所（${stateName}/env.json の mittler_dir）から見た場所 -->\n`;
  return head + guide.replaceAll(NAMES.STATE_DIR + '/', stateName + '/');
}

// この Mittler の版と、配布版（VSIX。tools/build_vsix.py が mittler_build.json を入れる）か開発版（リポジトリ）か
function about() {
  let version = '', kind = 'dev', commit = '';
  try { version = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8')).version || ''; } catch (e) { }
  try { const b = JSON.parse(fs.readFileSync(path.join(ROOT, 'mittler_build.json'), 'utf8')); kind = 'vsix'; commit = b.commit || ''; } catch (e) { }
  return { dir: ROOT, version, kind, commit };
}

// pi-H3 のフォルダ（サーバーから渡されないとき＝新しい作品を作ったとき）：環境変数 MITTLER_PIH3_DIR → 既定（server/defaults.js の pih3Dir）。ai/pih3.py があるものだけ
function findPih3() {
  let def = '';
  try { def = require('./defaults').pih3Dir || ''; } catch (e) { }
  return [NAMES.env('PIH3_DIR'), def].find(d => d && fs.existsSync(path.join(d, 'ai', 'pih3.py'))) || '';
}

// 中身が違うときだけ書く（一時ファイルに書いて置きかえ）
function put(file, text) {
  try { if (fs.readFileSync(file, 'utf8') === text) return false; } catch (e) { }
  ATOMIC.write(file, text, '.' + process.pid + '.part');  // フックがちょうど読んでいる瞬間でも通るように（server/atomic.js）
  return true;
}

// project：作品のフォルダ。o：{ stateName（無ければ names.js の決まり）, renderPython, ffmpegDir, blender, pih3, language, by（'server'・'new_project'） }
// → { dir: 状態フォルダ, written: [書いたファイルの名前] }
function write(project, o = {}) {
  const stateName = o.stateName || NAMES.stateDirName(project);
  const dir = path.join(project, stateName);
  fs.mkdirSync(dir, { recursive: true });
  const a = about();
  const s = v => String(v || '');
  const env = {
    about: 'Mittler がこの PC 用に書くファイル（作品を開くたびに書き直す。直さない。git に入らない）。docs_dir・tools_dir・pyengine_dir は Mittler の中の場所',
    mittler_dir: a.dir, mittler_version: a.version, mittler_kind: a.kind,  // kind：vsix（配布版の拡張）・dev（リポジトリを読む開発版）
    docs_dir: path.join(a.dir, 'docs'), tools_dir: path.join(a.dir, 'tools'), pyengine_dir: path.join(a.dir, 'pyengine'),
    guide: `${stateName}/guide.md`, render_python: s(o.renderPython), ffmpeg_dir: s(o.ffmpegDir), cache_dir: s(o.cacheDir ?? process.env.MITTLER_CACHE_DIR), blender: s(o.blender), language: s(o.language),
    pih3_dir: s(o.pih3 !== undefined ? o.pih3 : findPih3()),  // pi-H3（この PC のローカルの H3 fl2va。動画化のエンジン pih3-fl2va）のフォルダ。空ならこの PC では使えない（AI 用ガイドの 7.52）
    commands: {
      hook: `python ${stateName}/hook.py`,
      api: `python ${stateName}/api.py <担当.cut.json> <コマンド>`,
      engine: `python ${stateName}/engine.py stills <タイムライン> --at <秒> --out work/<担当>/stills`,
      setlist: `python ${stateName}/engine.py setlist <番組.setlist.json> --check`,
    },
    written_by: s(o.by || 'server'),
  };
  // 2枚目のタブの起動途中に、1枚目で確定した描画環境を空にしない。
  if (!env.render_python && o.by === 'server') {
    try {
      const prev = JSON.parse(fs.readFileSync(path.join(dir, 'env.json'), 'utf8'));
      if (prev.mittler_dir === a.dir && prev.render_python && fs.existsSync(prev.render_python)) {
        env.render_python = prev.render_python;
        env.ffmpeg_dir = prev.ffmpeg_dir || '';
      }
    } catch { /* 未作成 */ }
  }
  if (a.commit) env.mittler_commit = a.commit;
  const written = [];
  if (put(path.join(dir, 'env.json'), JSON.stringify(env, null, 1) + '\n')) written.push('env.json');
  let guide = '';
  try { guide = guideText(stateName, a); } catch (e) { }
  if (guide && put(path.join(dir, 'guide.md'), guide)) written.push('guide.md');
  for (const n of RELAYS) {
    let t = ''; try { t = fs.readFileSync(path.join(ROOT, 'templates', 'state', n), 'utf8'); } catch (e) { continue; }
    if (put(path.join(dir, n), t)) written.push(n);
  }
  return { dir, written };
}

module.exports = { write, about, guideText, ROOT };
