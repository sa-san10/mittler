// Detached preview hub. No editor routes or generic static file serving.
'use strict';
const fs = require('fs'), path = require('path'), http = require('http'), crypto = require('crypto');
const control = require('./web_control');
const { Scene, inside } = require('./web_scene');
const render = require('./web_render');
const loopback = '127.0.0.1';
function listenAddress() {
  if (control.testPort) return loopback;
  const exe = path.join(process.env.ProgramFiles || 'C:\\Program Files', 'Tailscale', 'tailscale.exe');
  try {
    const ip = require('child_process').execFileSync(fs.existsSync(exe) ? exe : 'tailscale.exe', ['ip', '-4'],
      { windowsHide: true, encoding: 'utf8', timeout: 3000, stdio: ['ignore', 'pipe', 'ignore'] }).trim();
    if (tailIP(ip) && Object.values(require('os').networkInterfaces()).flat().some(i => i.address === ip)) return ip;
  } catch {}
  return loopback;
}
function tailIP(ip) {
  return require('net').isIPv4(ip) && /^100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\./.test(ip);
}
const scenes = new Map(), viewers = new Map();
const prefix = '/' + crypto.randomBytes(18).toString('base64url') + '/';
let address, origin, closing = false;
const tabs = () => [...scenes.values()].map(s => ({ id: s.id, name: s.name, project: path.basename(s.root),
  version: s.version, error: !!s.error, job: s.job }));
const stopping = new Set();
function stop(id) {
  for (const s of scenes.values()) {
    if (id && s.id !== id) continue;
    const done = render.cancel(s);
    if (done) {
      stopping.add(done);
      done.finally(() => stopping.delete(done));
    }
    s.close();
    s.takeFiles.clear();
    scenes.delete(s.id);
    for (const [key, v] of viewers) if (v.id === s.id) viewers.delete(key);
  }
  if (!scenes.size && !closing) {
    closing = true;
    local.close();
    web.close();
    Promise.allSettled(stopping).then(() => setTimeout(() => process.exit(), 500));
  }
}
const find = file => [...scenes.values()].find(s => !path.relative(s.file, file));
let ready;
const listening = new Promise(resolve => { ready = resolve; });
async function dispatch({ action, file, local, image }) {
  await listening;
  if (!origin || closing) return { ok: false };
  let s = file && find(file);
  if (action === 'start' && !s) {
    if (!/\.cut\.json$/i.test(file)) return { ok: false };
    file = fs.realpathSync(file);
    s = find(file) || new Scene(file, local);
    scenes.set(s.id, s);
  }
  if (action === 'stop' && s) stop(s.id);
  if (action === 'stop-all') stop();
  const state = [...viewers.values()].filter(v => action !== 'state' || v.id === s?.id)
    .sort((a, b) => b.updated - a.updated)
    .map(({ jpeg, ...v }) => ({ ...v, file: scenes.get(v.id)?.file, connected: Date.now() - v.updated < 8000,
      ...(image && jpeg ? { jpeg } : {}) }));
  return { ok: true, running: scenes.size > 0, url: scenes.size ? origin + prefix : null, localOnly: address === loopback,
    current: scenes.has(s?.id) ? s.id : null, scenes: tabs().map(t => ({ ...t, file: scenes.get(t.id).file })), viewers: state };
}

// A viewer reports a position, never a filename or an operation on a clip.
function report(s, q) {
  if (!/^[a-f0-9]{16}$/.test(q.device) || typeof q.device !== 'string') return;
  if (!Number.isSafeInteger(q.seq) || q.seq <= 0) return;
  if (q.leave) return viewers.delete(q.device);
  if (q.version !== s.version || !Number.isFinite(q.time)) return;
  const t = Math.max(0, Math.min(q.time, s.model.duration));
  const track = s.model.tracks.find(tr => tr.id === q.track);
  const clip = track?.clips.find(c => c.id === q.clip);
  const frame = Math.min(Math.round(s.model.duration * s.model.fps) - 1, Math.floor(t * s.model.fps + 1e-6));
  const take = s.takeFiles.get(q.take);
  const reviewing = take && take.track === track?.id && take.clip === clip?.id ? { group: take.group, id: take.id } : null;
  const prev = viewers.get(q.device);
  if (prev && prev.seq >= q.seq) return;
  if (viewers.size >= 32 && !prev) viewers.delete(viewers.keys().next().value);
  const jpeg = typeof q.jpeg === 'string' && q.jpeg.length % 4 === 0 && /^\/9j\/[A-Za-z0-9+/]+=*$/.test(q.jpeg) ? q.jpeg : null;
  const same = prev?.id === s.id && prev.frame === frame && prev.version === s.version;
  viewers.set(q.device, { device: q.device, id: s.id, seq: Number(q.seq), time: t, frame,
    version: s.version, playing: q.playing === true, track: track?.id || null,
    clip: track?.meta ? null : clip?.id || null, metaIndex: clip?.index ?? null, reviewing,
    updated: Date.now(), jpeg: jpeg || (same ? prev.jpeg : null) });
}
const files = new Map();
const editor = path.resolve(__dirname, '../editor');
for (const name of ['index.html', 'preview.css', 'preview.js', 'player.js', 'review.js']) {
  files.set(name, [name.split('.')[1] === 'js' ? 'application/javascript' : 'text/' + name.split('.')[1],
    fs.readFileSync(path.join(editor, 'web', name))]);
}
for (const icon of ['play', 'pause', 'skip-back', 'skip-forward', 'step-back', 'step-forward', 'settings', 'eye', 'folder-open', 'film', 'x']) {
  files.set(icon + '.svg', ['image/svg+xml', fs.readFileSync(path.join(editor, 'icons', icon + '.svg'))]);
}
for (const lang of ['en', 'ja']) {
  const dict = require('../editor/i18n/' + lang + '.json');
  files.set(lang + '.json', ['application/json', JSON.stringify(Object.fromEntries(Object.entries(dict).filter(([k]) => k.startsWith('web.'))))]);
}
async function route(req, res) {
  const send = (status, data = '', type = 'application/json') => {
    res.writeHead(status, { 'Content-Type': type });
    res.end(typeof data === 'string' || Buffer.isBuffer(data) ? data : JSON.stringify(data));
  };
  res.setHeader('Cache-Control', 'no-store');
  res.setHeader('Referrer-Policy', 'no-referrer');
  res.setHeader('X-Content-Type-Options', 'nosniff');
  res.setHeader('Content-Security-Policy', "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'");
  if (closing || 'http://' + req.headers.host !== origin || !req.url.startsWith(prefix) ||
      (address !== loopback && !tailIP(req.socket.remoteAddress)) ||
      (req.headers.origin && req.headers.origin !== origin)) return send(403);
  const name = req.url.slice(prefix.length) || 'index.html';
  if (req.method === 'POST') {
    if (req.headers.origin !== origin || !['position', 'stop', 'open', 'render', 'cancel', 'takes'].includes(name)) return send(403);
    const q = await control.body(req, name === 'position' ? 400000 : 4096);
    const s = scenes.get(q.id);
    if (!s) return send(404);
    if (name === 'position') report(s, q);
    else if (req.headers['x-mittler-preview'] !== name) return send(403);
    else if (name === 'stop') stop(q.all === true ? null : s.id);
    else if (name === 'open') {
      // Resolve only an entry in the current project's freshly enumerated directory.
      const entry = s.projectFiles().find(f => f.key === q.key);
      const file = entry && inside(s.root, entry.name);
      if (!file) return send(404);
      const next = find(file) || new Scene(file, s.local);
      scenes.set(next.id, next);
      return send(200, { id: next.id, tabs: tabs() });
    } else if (name === 'cancel') render.cancel(s);
    else {
      s.refresh();
      if (q.version !== s.version) return send(409);
      if (name === 'takes') return send(200, s.takes(q.track, q.clip));
      if (name === 'render' && !render.start(s)) return send(429);
    }
    return send(200, tabs());
  }
  if (!['GET', 'HEAD'].includes(req.method)) return send(405);
  if (files.has(name)) {
    const [type, data] = files.get(name);
    return send(200, data, type);
  }
  if (name === 'tabs') return send(200, tabs());
  const [id, op, key] = name.split('/');
  const s = scenes.get(id);
  if (s && op === 'files') return send(200, s.projectFiles().map(f => ({ ...f, id: find(path.join(s.root, f.name))?.id })));
  if (!s || s.error) return send(404);
  if (op === 'take' || op === 'converted') return s.take(req, res, key, op === 'converted');
  if (op === 'timeline') return send(200, s.model);
  if (op === 'media') return s.stream(req, res, key);
  if (op === 'still' && !s.movie && /^\d+$/.test(key)) {
    if (s.busy) return send(429);
    const data = await s.still(+key);
    return data ? send(200, data, 'image/jpeg') : send(503);
  }
  send(404);
}

const web = http.createServer((req, res) => route(req, res).catch(() => {
  if (!res.headersSent) res.writeHead(400);
  res.end();
}));
const local = control.listen(dispatch, () => {
  address = listenAddress();
  web.listen(0, address, () => { origin = 'http://' + address + ':' + web.address().port; ready(); });
  setTimeout(() => { if (!scenes.size) stop(); }, 15000);
  setInterval(() => {
    for (const s of scenes.values()) {
      try { s.refresh(); } catch { s.error = true; }
    }
    for (const [id, v] of viewers) if (Date.now() - v.updated > 300000) viewers.delete(id);
  }, 1000);
});
