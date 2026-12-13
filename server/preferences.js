// 設定の型・選択肢・既定値は拡張の宣言と共有する。旧名や任意の VS Code 設定は書き込まない。
'use strict';
const NAMES = require('./names');
const fields = Object.entries(require('../package.json').contributes.configuration.properties)
  .filter(([key]) => key.startsWith('mittler.') && key !== 'mittler.language')
  .map(([key, spec]) => ({ key: key.slice(8), type: Array.isArray(spec.type) ? spec.type[0] : spec.type,
    choices: spec.enum, default: spec.default }));
const keyOf = k => ({
  'render.python': 'local.python', 'render.ffmpegDir': 'local.ffmpegDir', 'analysis.python': 'analysisPython',
  'analysis.modelsDir': 'analysisModels', 'tools.python': 'python', 'voicevox.url': 'voicevoxUrl',
  'blender.path': 'blenderPath', 'codex.path': 'codexPath', 'codex.model': 'codexModel',
  'image.engine': 'imageEngine', 'openai.imageModel': 'openaiImageModel', 'openai.imageQuality': 'openaiImageQuality',
  'gemini.imageModel': 'geminiImageModel', 'gemini.imageSize': 'geminiImageSize', 'pih3.dir': 'pih3Dir',
  'cache.dir': 'cacheDir', 'bake.jobs': 'bakeJobs',
})[k] || k;

function list(opts) {
  const values = opts.preferences?.read();
  return fields.map(f => {
    const entry = values?.[f.key], v = entry ? entry.value : keyOf(f.key).split('.').reduce((a, k) => a?.[k], opts);
    return { ...f, value: v == null || v === '' ? f.default : v, locked: !values || entry.locked };
  });
}

function validate(opts, changes) {
  const schema = list(opts);
  if (!changes || Array.isArray(changes) || typeof changes !== 'object') return false;
  return Object.entries(changes).every(([k, v]) => {
    const f = schema.find(x => x.key === k);
    if (!f || f.locked) return false;
    if (v === null) return true; // ユーザー設定を解除
    if (typeof v !== f.type || (f.choices && !f.choices.includes(v))) return false;
    if (f.type === 'number') return Number.isFinite(v) && (['master.scale', 'master.fps'].includes(k) ? v > 0 : v >= 0)
      && (!['bake.jobs', 'master.outHeight'].includes(k) || Number.isInteger(v));
    if (f.type === 'string' && (v.length > 2048 || /[\0\r\n]/.test(v))) return false;
    if (k === 'voicevox.url' && v) {
      try { const u = new URL(v); return /^https?:$/.test(u.protocol) && !u.username && !u.password && !u.search && !u.hash; }
      catch { return false; }
    }
    return true;
  });
}

function bridge(vscode, t) {
  const config = () => vscode.workspace.getConfiguration(NAMES.SETTINGS);
  function read() {
    const now = config(), old = vscode.workspace.getConfiguration(NAMES.OLD_SETTINGS);
    return Object.fromEntries(fields.map(({ key }) => {
      const n = now.inspect(key), o = old.inspect(key);
      const locked = n?.workspaceValue !== undefined || n?.workspaceFolderValue !== undefined;
      return [key, { value: NAMES.pickSetting(n, o), locked }];
    }));
  }
  async function save(changes) {
    const keys = Object.keys(changes);
    if (!keys.length) return true;
    // 実行ファイルの変更を含みうる。Webview の外でユーザーが変更内容を確かめる。
    const apply = t('prefs.save');
    const detail = keys.map(k => 'mittler.' + k + ' = ' + (changes[k] ?? t('prefs.default'))).join('\n');
    if (await vscode.window.showWarningMessage(t('prefs.confirmPC'), { modal: true, detail }, apply) !== apply) return false;
    const old = new Map();
    const update = (k, v) => config().update(k, v, vscode.ConfigurationTarget.Global);
    try {
      for (const k of keys) {
        const prev = config().inspect(k)?.globalValue;
        await update(k, changes[k] ?? undefined);
        old.set(k, prev);
      }
    } catch (err) {
      for (const [k, v] of old) await update(k, v);
      throw err;
    }
    return true;
  }
  return { read, save };
}
module.exports = { list, validate, bridge };
