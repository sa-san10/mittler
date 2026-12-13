// Connection definitions are local to the PC. Only the calling AI interprets instructions.
'use strict';
const fs = require('fs');
const path = require('path');
const os = require('os');
const crypto = require('crypto');
const { promisify } = require('util');
const exec = promisify(require('child_process').execFile);
const names = require('./names');
const atomic = require('./atomic');
const { destinations } = require('./receivers');

const types = ['web', 'api', 'mcp', 'cli', 'folder'];
const id = () => crypto.randomBytes(12).toString('hex');
const normalize = s => String(s || '').trim().normalize('NFKC').toLowerCase();
const adapters = {
  codex_jobs: ['cli', 'codex', 'codex.path'],
  openai_image_jobs: ['api', 'openai', 'openai.imageModel'],
  gemini_image_jobs: ['api', 'gemini', 'gemini.imageModel'],
  h3_jobs: ['folder', 'h3'],
  pih3_jobs: ['cli', 'pih3', 'pih3.dir'],
};
function create({ opts, engines, pih3Dir, toolsPython, voicevoxUrl, error }) {
  const file = path.join(process.env.MITTLER_PREFERENCES_DIR || path.join(process.env.APPDATA || os.homedir(), 'Mittler'), 'connectors.json');
  const builtins = Object.entries(engines.engines).filter(([, e]) => !e.alias_of).map(([name, e]) => {
    const [type, check, setting] = adapters[e.adapter] || ['cli'];
    return { name, kind: e.kind, type, check, setting };
  }).concat([
    { name: 'Gemini TTS', kind: 'tts', type: 'api', check: 'gemini' },
    { name: 'VOICEVOX', kind: 'tts', type: 'api', check: 'voicevox', setting: 'voicevox.url' },
    { name: 'Suno', kind: 'music', type: 'web', check: 'manual' },
  ]);
  function load() {
    if (!fs.existsSync(file)) return { revision: '', items: [] };
    const data = JSON.parse(fs.readFileSync(file, 'utf8'));
    if (!Array.isArray(data.items)) throw error('prefs.storageError');
    return data;
  }
  function save(q) {
    const data = load();
    if (q.revision !== data.revision) throw error('prefs.conflict');
    const i = data.items.findIndex(c => c.id === q.id);
    if (q.id && i < 0) throw error('prefs.notFound');
    if (q.action === 'delete') {
      if (i < 0) throw error('prefs.notFound');
      data.items.splice(i, 1);
    } else {
      const c = q.connector || {};
      const name = String(c.name || '').trim(), endpoint = String(c.endpoint || '').trim();
      const instructions = String(c.instructions || '').trim(), credential = String(c.credential || '').trim();
      if (!name || name.length > 60 || /[\x00-\x1f]/.test(name) || !endpoint || endpoint.length > 1024 ||
          !instructions || instructions.length > 6000 || !types.includes(c.type) || !Object.hasOwn(destinations, c.destination) ||
          (credential && !/^[A-Za-z_][A-Za-z0-9_]{0,99}$/.test(credential))) throw error('prefs.invalid');
      if (builtins.concat(data.items).some(x => (!x.id || x.id !== q.id) && normalize(x.name) === normalize(name))) throw error('prefs.duplicate');
      if (/(?:\bBearer\s+\S+|(?:password|api[_-]?key|token|secret)\s*["']?\s*[:=]\s*["']?[^\s$<{]|sk-[\w-]{16,}|AIza[\w-]{20,})/i.test([name, endpoint, instructions, credential].join('\n'))) throw error('prefs.secret');
      if (['web', 'api'].includes(c.type)) {
        let u;
        try { u = new URL(endpoint); } catch { throw error('prefs.invalidUrl'); }
        if (!/^https?:$/.test(u.protocol) || u.username || u.password || u.search || u.hash) throw error('prefs.invalidUrl');
      }
      const entry = { id: q.id || id(), name, type: c.type, endpoint, credential, destination: c.destination, instructions, enabled: c.enabled !== false };
      if (i < 0) data.items.push(entry); else data.items[i] = entry;
    }
    data.revision = id();
    fs.mkdirSync(path.dirname(file), { recursive: true });
    atomic.write(file, JSON.stringify(data, null, 2) + '\n', '.' + id() + '.tmp');
    return { revision: data.revision, items: custom(data) };
  }
  const custom = (data = load()) => data.items.map(c => ({ ...c, status: !c.enabled ? 'disabled' :
    c.credential && !process.env[c.credential] ? 'noEnv' : 'agent' }));
  function lookup(name) {
    const c = custom().find(x => normalize(x.name) === normalize(name));
    if (!c || !c.enabled) throw error('prefs.notFound');
    return c;
  }
  async function status(probe) {
    let local = {};
    try {
      const script = path.resolve(__dirname, '../tools/connection_status.py');
      const r = await exec(toolsPython(), ['-X', 'utf8', '-B', script, opts.codexPath || names.env('CODEX') || ''],
        { cwd: path.dirname(script), windowsHide: true, timeout: 6000 });
      local = JSON.parse(r.stdout);
    } catch { /* unavailable tools Python */ }
    local.pih3 = !!pih3Dir;
    const state = { manual: 'manual', voicevox: 'unchecked' };
    if (probe === 'voicevox') {
      try {
        const res = await fetch(voicevoxUrl() + '/speakers', { redirect: 'error', signal: AbortSignal.timeout(3000) });
        state.voicevox = res.ok && Array.isArray(await res.json()) ? 'online' : 'offline';
      } catch { state.voicevox = 'offline'; }
    }
    const sources = builtins.map(({ check, ...b }) => {
      const flag = local[check], key = ['openai', 'gemini'].includes(check);
      const status = state[check] || (flag == null ? 'unknown' : key ? (flag ? 'key' : 'noKey') : flag ? 'found' : 'missing');
      return { ...b, status, check };
    });
    const data = load();
    return { sources, revision: data.revision, items: custom(data), types, destinations: Object.keys(destinations) };
  }
  return { status, lookup, save, custom };
}
module.exports = { create };
