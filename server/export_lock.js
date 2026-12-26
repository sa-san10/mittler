// One marker per running export, shared across timeline servers and the engine CLI.
// This is UI state only. No permission check or file lock on the project itself.
'use strict';
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const atomic = require('./atomic');

function create(project, state, timeline, clients) {
  const dir = path.join(project, state, 'export-locks');
  const key = s => process.platform === 'win32' ? s.toLowerCase() : s;
  const current = key(path.basename(timeline));
  // Manual choices belong to this timeline and these jobs, never to future exports.
  const overrides = new Map();
  let last = '';
  function update(locked) {
    let files = [];
    try { files = fs.readdirSync(dir); } catch { /* no exports yet */ }
    const active = new Map();
    for (const id of files) {
      if (!/^[a-f0-9]{32}\.json$/.test(id)) continue;
      try {
        const job = JSON.parse(fs.readFileSync(path.join(dir, id), 'utf8'));
        if (!Number.isSafeInteger(job.pid) || job.pid < 1 || !job.cuts.some(c => key(c) === current)) continue;
        // A terminated CLI or extension host can leave a marker behind.
        try { process.kill(job.pid, 0); } catch (e) { if (e.code !== 'EPERM') continue; }
        if (typeof locked === 'boolean') overrides.set(id, locked);
        active.set(id, overrides.get(id) ?? (job.lock !== false));
      } catch { /* finished while reading */ }
    }
    for (const id of overrides.keys()) if (!active.has(id)) overrides.delete(id);
    const result = { active: active.size > 0, locked: [...active.values()].some(Boolean) };
    const json = JSON.stringify(result);
    if (last !== json) {
      last = json;
      for (const c of clients) c.write('event: export-lock\ndata: ' + json + '\n\n');
    }
    return result;
  }

  function begin(o) {
    let cuts = [path.basename(timeline)];
    if (o.setlist) {
      const { items } = JSON.parse(fs.readFileSync(path.join(project, o.setlist), 'utf8').replace(/^\uFEFF/, ''));
      cuts = Array.isArray(items) ? items.map(i => typeof i === 'string' ? i : i?.cut)
        .filter(c => typeof c === 'string' && path.basename(c) === c && /\.cut\.json$/i.test(c)) : [];
    }
    fs.mkdirSync(dir, { recursive: true });
    const file = path.join(dir, crypto.randomBytes(16).toString('hex') + '.json');
    atomic.write(file, JSON.stringify({ pid: process.pid, cuts: [...new Set(cuts)], lock: o.lock !== false }));
    update();
    return () => {
      fs.rmSync(file, { force: true });
      update();
    };
  }
  // fs.watch can drop events during a busy render. Also recover after a crashed CLI.
  const timer = setInterval(() => { if (clients.size) update(); }, 1500);
  timer.unref();
  return { begin, update, close() { clearInterval(timer); } };
}

module.exports = { create };
