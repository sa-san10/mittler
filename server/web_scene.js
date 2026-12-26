// Read model for a published cut. Never serialize the source document, renderer settings or paths.
'use strict';
const fs = require('fs'), path = require('path'), crypto = require('crypto');
const names = require('./names'), defaults = require('./defaults');
const hash = (s, algorithm = 'sha256') => crypto.createHash(algorithm).update(s).digest('hex');
const proxyRecord = (dir, file) => path.join(dir, 'proxy_' + hash(path.basename(file), 'sha1') + '.json');
const proxyHash = tl => hash(JSON.stringify({ ...tl, preview: undefined }));
const read = file => JSON.parse(fs.readFileSync(file, 'utf8'));
const label = v => typeof v === 'string' ? v.slice(0, 256) : '';
const stamp = file => {
  const st = file && fs.statSync(file, { throwIfNoEntry: false });
  return st && st.isFile() ? [st.ino, st.size, st.mtimeMs, st.ctimeMs].join('-') : '';
};

// Only allow files referenced by this scene, with no traversal or linked directories.
function inside(root, relative) {
  if (typeof relative !== 'string' || !relative || relative.includes(':') || path.isAbsolute(relative)) return;
  const file = path.resolve(root, relative);
  const outside = f => {
    const rel = path.relative(root, f);
    return rel.startsWith('..') || path.isAbsolute(rel);
  };
  if (outside(file)) return;
  try {
    const real = fs.realpathSync(file);
    if (!outside(real) && path.relative(file, real) === '') return file;
  } catch {}
}

const types = {
  video: { mp4: 'video/mp4', webm: 'video/webm', mov: 'video/quicktime', mkv: 'video/x-matroska' },
  audio: { wav: 'audio/wav', mp3: 'audio/mpeg', m4a: 'audio/mp4', aac: 'audio/aac', ogg: 'audio/ogg',
    flac: 'audio/flac', opus: 'audio/ogg', webm: 'audio/webm' },
  image: { png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp', avif: 'image/avif' }
};

class Scene {
  constructor(file, local) {
    this.id = crypto.randomBytes(8).toString('hex');
    this.file = file;
    this.root = path.dirname(file);
    this.name = path.basename(file);
    const state = path.join(this.root, names.stateDirName(this.root));
    const scope = names.timelineScope(file);
    this.state = path.join(state, scope);
    this.cache = path.join(this.root, 'work', scope, 'web-preview');
    this.record = proxyRecord(this.state, file);
    this.local = local || {};
    this.cacheEnv = this.local.cacheDir ? { MITTLER_CACHE_DIR: this.local.cacheDir } : {};
    this.takeFiles = new Map();
    this.streams = new Set();
    this.version = 0;
    this.refresh();
    this.probe = require('./pyrender').localProbe({ local: this.local, render: this.tl.render || {},
      defaultPython: defaults.renderPython, defaultFfmpegDirs: defaults.ffmpegDirs });
  }

  projectFiles() {
    return fs.readdirSync(this.root, { withFileTypes: true })
      .filter(e => e.isFile() && /\.cut\.json$/i.test(e.name))
      .map(e => ({ name: e.name, key: hash(this.id + '/' + e.name).slice(0, 24) }))
      .sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
  }

  takes(track, id) {
    const c = this.tl.tracks.find(tr => tr.id === track)?.clips?.find(clip => clip.id === id);
    if (!c || !['tts', 'plan'].includes(c.type)) return [];
    const result = [];
    const add = (group, kind, field) => {
      if (!field) return;
      const list = [...(field.takes || [])];
      if (kind === 'image' && field.src && !list.some(k => k.src === field.src)) list.unshift({ src: field.src });
      for (const item of list) {
        let key = null;
        const ext = path.extname(label(item.src)).slice(1).toLowerCase();
        const mime = Object.hasOwn(types[kind], ext) && types[kind][ext];
        const relative = typeof item.src === 'string' && !path.isAbsolute(item.src) &&
          path.join(this.tl.root || '.', item.src);
        const file = mime && inside(this.root, relative);
        const revision = stamp(file);
        if (revision) {
          const cacheKey = hash([file, revision, kind].join('|')).slice(0, 24);
          key = hash([this.id, this.version, track, id, group, item.id, cacheKey].join('|')).slice(0, 24);
          this.takeFiles.set(key, { relative, revision, mime, kind, cacheKey, track, clip: id, group, id: label(item.id) });
        }
        result.push({ key, group, kind, id: label(item.id), dur: +item.dur || 0,
          active: !!(item.id && item.id === field.activeTake) || !!(item.src && item.src === field.src) });
      }
    };
    if (c.type === 'tts') add('tts', 'audio', c);
    else {
      add('video', 'video', c.video);
      add('startFrame', 'image', c.start_frame);
      add('endFrame', 'image', c.end_frame);
    }
    return result;
  }

  async take(req, res, key, convert) {
    const item = this.takeFiles.get(key);
    let file = item && inside(this.root, item.relative);
    if (!file || stamp(file) !== item.revision) { res.writeHead(404); return res.end(); }
    if (convert && item.kind === 'video') {
      const cached = await require('./web_render').playable(this, file, item.cacheKey);
      file = inside(this.root, path.relative(this.root, cached));
      if (!file || !this.takeFiles.has(key)) { res.writeHead(404); return res.end(); }
      return this.sendFile(req, res, file, 'video/mp4');
    }
    this.sendFile(req, res, file, item.mime);
  }

  wave(c) {
    const src = c.type === 'tts' ? c.takes?.find(t => t.id === c.activeTake)?.src : c.src;
    const file = inside(this.root, Array.isArray(src) ? src[0] : src);
    if (!file) return;
    const st = fs.statSync(file);
    const key = hash([file, st.size, st.mtimeMs, 'wave1'].join('|'), 'sha1').slice(0, 16);
    const png = path.join(this.state, 'waves', key + '.png');
    if (!stamp(png)) return;
    try {
      const { dur } = read(png.replace(/png$/, 'json'));
      this.waves.set(key, path.relative(this.root, png));
      return { key, dur: +dur, offset: +c.in || 0 };
    } catch {}
  }

  refresh() {
    const fileStamp = stamp(this.file);
    if (!fileStamp || path.relative(this.file, fs.realpathSync(this.file))) throw Error('missing');
    const changed = fileStamp !== this.fileStamp;
    const tl = changed ? read(this.file) : this.tl;
    if (!names.formatOk(tl.format) || !Array.isArray(tl.tracks) || !(tl.duration > 0)) throw Error('format');
    const proxy = tl.preview?.proxy;
    const movie = /\.(mp4|webm)$/i.test(proxy) && inside(this.root, proxy);
    const media = stamp(movie), record = stamp(this.record);
    const sourceKey = hash([this.name, fileStamp, record, media].join('/'));
    const cached = inside(this.root, path.relative(this.root, path.join(this.cache, 'preview.mp4')));
    const info = inside(this.root, path.relative(this.root, path.join(this.cache, 'preview.json')));
    const signature = [sourceKey, stamp(cached), stamp(info)].join('/');
    if (signature === this.signature && !this.error) return;
    const digest = changed ? proxyHash(tl) : this.digest;
    if (record) this.base = read(this.record);
    else if (!this.base || this.media !== media || this.base.proxy !== proxy) this.base = { proxy, hash: digest };
    let web = false;
    try { web = !!(cached && info && read(info).source === sourceKey); } catch { /* interrupted cache write */ }
    const editorStale = !!proxy && (this.base.proxy !== proxy || this.base.hash !== digest);
    const stale = !web && (editorStale || (!media && !!cached));
    this.takeFiles.clear();
    this.waves = new Map();
    const tracks = tl.tracks.map(tr => ({
      id: label(tr.id), name: label(tr.name || tr.id), kind: label(tr.kind), off: !!(tr.hidden || tr.mute || tr.muted),
      clips: (tr.clips || []).map(c => ({
        id: label(c.id), type: label(c.type), start: +c.start || 0, dur: +c.dur || 0, off: !!c.disabled,
        label: label(c.label || c.text || c.effect || c.script || path.basename(label(c.src)) || c.id),
        wave: ['audio', 'tts'].includes(tr.kind) ? this.wave(c) : undefined
      }))
    }));
    for (const m of tl.meta || []) {
      if (m.kind === 'pulse_grid') continue;
      const items = m.items || m.times || [];
      tracks.push({ id: label(m.id), name: label(m.name || m.id), kind: label(m.kind), meta: true,
        clips: items.map((it, index) => {
          const beat = m.kind === 'beats';
          const start = beat ? +(Array.isArray(it) ? it[0] : it) : +it.start;
          return { id: '#' + (index + 1), index, type: beat ? 'beat' : 'meta', start,
            dur: beat ? 0 : Math.max(0, (+it.end || start) - start),
            label: beat ? '' : label([it.label, it.who, it.text || it.togaki || it.lyric, it.value].filter(v => v != null).join(' ')) };
        }) });
    }
    if (this.signature !== signature) this.close();
    if (this.sourceKey !== sourceKey && !['rendering', 'cancelling'].includes(this.job?.state)) this.job = null;
    this.version++;
    this.sourceKey = sourceKey;
    this.movie = web ? cached : media && !stale ? movie : null;
    this.movieStamp = stamp(this.movie);
    this.model = { id: this.id, version: this.version, fps: +tl.fps || 30, duration: +tl.duration,
      tracks, stale, video: this.movie ? hash(this.movieStamp + this.movie).slice(0, 16) : null };
    Object.assign(this, { tl, fileStamp, media, digest, signature, error: false });
  }

  // Lazy, separate renderer. No forwarding to the editing server.
  async still(frame) {
    if (this.movie || this.error || !Number.isInteger(frame) || frame < 0 || frame >= Math.ceil(this.model.fps * this.model.duration)) return;
    if (this.busy) return;
    this.busy = true;
    clearTimeout(this.idle);
    if (!this.renderer) {
      this.renderer = require('./pyrender').start({
        project: this.root, timelineName: this.name, local: this.local, render: this.tl.render || {}, cacheEnv: this.cacheEnv,
        defaultPython: defaults.renderPython, defaultFfmpegDirs: defaults.ffmpegDirs
      });
    }
    const renderer = this.renderer;
    try {
      await renderer.waitReady();
      if (this.renderer !== renderer) return;
      const result = await renderer.frame(frame / this.model.fps, 85, 'jpg', { scale: Math.min(1, 960 / (+this.tl.width || 960)) });
      if (renderer === this.renderer && result.status === 200) return result.body;
    } finally {
      this.busy = false;
      if (renderer === this.renderer) this.idle = setTimeout(() => this.releaseRenderer(), 60000);
    }
  }

  close() {
    for (const res of this.streams) res.destroy();
    this.streams.clear();
    this.releaseRenderer();
  }

  releaseRenderer() {
    clearTimeout(this.idle);
    this.renderer?.close();
    this.renderer = null;
  }

  stream(req, res, key) {
    const movie = key === this.model.video && this.movie;
    const file = inside(this.root, movie ? path.relative(this.root, movie) : this.waves.get(key));
    if (!file || (movie && (movie !== file || stamp(file) !== this.movieStamp))) {
      res.writeHead(404); return res.end();
    }
    this.sendFile(req, res, file, movie ? (/\.webm$/i.test(file) ? 'video/webm' : 'video/mp4') : 'image/png');
  }

  sendFile(req, res, file, mime) {
    const size = fs.statSync(file).size;
    const headers = { 'Accept-Ranges': 'bytes', 'Content-Type': mime };
    let start = 0, end = size - 1;
    const range = req.headers.range;
    if (range) {
      const m = /^bytes=(\d*)-(\d*)$/.exec(range);
      if (m) {
        start = m[1] ? Number(m[1]) : Math.max(0, size - Number(m[2]));
        if (m[1] && m[2]) end = Math.min(end, Number(m[2]));
      }
      if (!m || start > end) {
        res.writeHead(416, { 'Content-Range': 'bytes */' + size }); return res.end();
      }
      headers['Content-Range'] = 'bytes ' + start + '-' + end + '/' + size;
    }
    res.writeHead(range ? 206 : 200, { ...headers, 'Content-Length': end - start + 1 });
    if (req.method === 'HEAD') return res.end();
    const src = fs.createReadStream(file, { start, end });
    src.on('error', () => res.destroy());
    this.streams.add(res);
    res.on('close', () => { this.streams.delete(res); src.destroy(); });
    src.pipe(res);
  }
}
module.exports = { Scene, proxyHash, proxyRecord, inside };
