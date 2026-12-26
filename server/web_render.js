// Preview-only jobs. Filenames, encoder and command arguments are chosen here, never by the phone.
'use strict';
const fs = require('fs'), path = require('path'), crypto = require('crypto');
const { spawn } = require('child_process');
const { createInterface } = require('readline');
const atomic = require('./atomic');
const ROOT = path.resolve(__dirname, '..');

function ensureCache(scene) {
  let dir = scene.root;
  for (const part of path.relative(scene.root, scene.cache).split(path.sep)) {
    dir = path.join(dir, part);
    if (!fs.existsSync(dir)) fs.mkdirSync(dir);
    if (path.relative(dir, fs.realpathSync(dir)) || !fs.statSync(dir).isDirectory()) throw Error('cache');
  }
}

function run(local, args, onLine, cacheEnv = {}) {
  const env = { ...process.env, ...cacheEnv, PYTHONUNBUFFERED: '1', PYTHONDONTWRITEBYTECODE: '1', MITTLER_NO_REVEAL: '1' };
  if (local.ffmpegDir) env.PATH = local.ffmpegDir + path.delimiter + env.PATH;
  return new Promise((resolve, reject) => {
    const child = spawn(local.python, ['-X', 'utf8', '-B', ...args], {
      cwd: path.join(ROOT, 'pyengine'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe']
    });
    let tail = '';
    child.stderr.on('data', b => { tail = (tail + b).slice(-2000); });
    createInterface({ input: child.stdout }).on('line', onLine);
    child.once('error', reject);
    child.once('close', code => code === 0 ? resolve() : reject(Error(tail || 'render failed')));
  });
}

// Only one full-scene render per hub. Cancel via the engine's own per-output marker.
let active;
function start(scene) {
  if (active) return false;
  const out = path.join(scene.cache, crypto.randomUUID() + '.mp4');
  const job = { state: 'rendering', done: 0, total: Math.round(scene.model.duration * scene.model.fps) };
  scene.job = job;
  active = { scene, out };
  active.finished = render(scene, out, job).finally(() => { active = null; });
  return true;
}

function cancel(scene) {
  if (!active || active.scene !== scene) return;
  scene.job.state = 'cancelling';
  if (active.started) {
    try { fs.writeFileSync(active.out + '.cancel', '', { flag: 'wx' }); } catch { /* discard result even if the marker failed */ }
  }
  return active.finished;
}

async function render(scene, out, job) {
  const { version, signature, tl } = scene;
  try {
    const local = await scene.probe();
    if (job.state === 'cancelling') return;
    ensureCache(scene);
    const scale = Math.min(1, 540 / Math.min(+tl.width || 960, +tl.height || 540));
    active.started = true;
    await run(local, ['-m', 'mittler', 'video', scene.file, out, '--draft', '--scale', String(scale),
      '--encoder', 'libx264', '--jobs', '2', '--no-lock', '--cancel-ready'], line => {
      const m = /^PROGRESS (\d+) (\d+)/.exec(line);
      if (m) { job.done = +m[1]; job.total = +m[2]; }
    }, scene.cacheEnv);
    if (job.state === 'cancelling') return;
    scene.refresh();
    if (version !== scene.version || signature !== scene.signature) { job.state = 'changed'; return; }
    if (!fs.statSync(out).size) throw Error('empty');
    // Publish a complete MP4 only. Leave the editor's proxy, output/ and original cut untouched.
    atomic.replace(out, path.join(scene.cache, 'preview.mp4'));
    atomic.write(path.join(scene.cache, 'preview.json'), JSON.stringify({ source: scene.sourceKey }), '.' + crypto.randomUUID());
    scene.refresh();
    job.state = 'ready';
  } catch (e) {
    if (job.state !== 'cancelling') {
      console.error(e.message);
      job.state = 'failed';
    }
  } finally {
    if (job.state === 'cancelling') job.state = 'cancelled';
    for (const f of [out, out + '.cancel']) {
      try { fs.unlinkSync(f); } catch { /* already gone */ }
    }
  }
}

// Convert only the selected take when native playback is unavailable.
const conversions = new Map();
async function playable(scene, file, key) {
  if (conversions.has(key)) return conversions.get(key);
  const out = path.join(scene.cache, 'take-' + key + '.mp4');
  ensureCache(scene);
  if (fs.existsSync(out)) return out;
  const task = (async () => {
    const local = await scene.probe();
    await run(local, [path.join(ROOT, 'tools', 'make_proxy.py'), scene.file, file, '--no-timeline',
      '--height', '720', '--out', out], () => {});
    return out;
  })().finally(() => conversions.delete(key));
  conversions.set(key, task);
  return task;
}
module.exports = { start, cancel, playable };
