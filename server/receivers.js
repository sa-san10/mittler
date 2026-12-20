// Provider-independent media delivery. Each request owns one inbox and one new asset.
'use strict';
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const atomic = require('./atomic');
const ops = require('../editor/ops');
const destinations = {
  music: { kind: 'audio', folder: 'music', role: 'bgm' },
  sfx: { kind: 'audio', folder: 'sfx', role: 'sfx' },
  image: { kind: 'image', folder: 'images' },
  video: { kind: 'video', folder: 'videos' },
  tts: { kind: 'audio', folder: 'voice', clip: 'tts' },
  start_frame: { kind: 'image', folder: 'frames', clip: 'plan' },
  end_frame: { kind: 'image', folder: 'frames', clip: 'plan' },
  video_take: { kind: 'video', folder: 'videos', clip: 'plan' },
};
const formats = {
  audio: ['wav', 'mp3', 'm4a', 'ogg', 'flac'],
  image: ['png', 'jpg', 'jpeg', 'webp'],
  video: ['mp4', 'mov', 'webm', 'mkv'],
};
function create({ project, timelineFile, stateDir, readTimeline, withTimeline, opsEnvFor, run, notify, error }) {
  const pending = new Set();
  const requests = path.join(stateDir(), 'connector_requests');
  const record = id => path.join(requests, id + '.json');
  const inbox = id => 'work/connectors/' + id;
  const root = tl => path.resolve(project, tl.root || '.');
  const hash = value => crypto.createHash('sha256').update(JSON.stringify(value)).digest('hex');
  function directory(base, rel) {
    let dir = base;
    for (const part of rel.split('/')) {
      dir = path.join(dir, part);
      if (!fs.existsSync(dir)) fs.mkdirSync(dir);
      const st = fs.lstatSync(dir);
      if (!st.isDirectory() || st.isSymbolicLink()) throw error('prefs.badFile');
    }
    return dir;
  }
  function target(tl, d, req) {
    if (d.clip) {
      const c = ops.findClip(tl, req.clip)?.clip;
      if (!c || c.type !== d.clip) throw error('prefs.badTarget');
      return c;
    }
    if (req.track) {
      const tr = tl.tracks.find(v => v.id === req.track);
      if (!d.role || tr?.kind !== 'audio' || tr.role !== d.role) throw error('prefs.badTarget');
      return tr;
    }
  }
  function prepare(connector, q) {
    const d = destinations[connector.destination], tl = readTimeline();
    const id = crypto.randomBytes(12).toString('hex');
    const req = { name: connector.name, destination: connector.destination, clip: q.clip || '', at: q.at ?? 0,
      track: q.track || '', timeline: path.basename(timelineFile), root: tl.root || '.' };
    if (!d || !Number.isFinite(req.at) || req.at < 0 || (req.clip && !d.clip) || (req.track && !d.role)) throw error('prefs.badTarget');
    const c = target(tl, d, req);
    if (req.destination === 'video_take' && ops.bothPlanFrames(c)) throw error('pl.bothFrames', { id: c.id });
    if (d.clip) req.fingerprint = hash(c);
    directory(project, inbox(id));
    directory(stateDir(), 'connector_requests');
    atomic.write(record(id), JSON.stringify(req));
    return { id, connector, prompt: String(q.prompt || ''), at: req.at, clip: req.clip, track: req.track,
      text: d.clip === 'tts' ? c.text : undefined, outputDir: inbox(id), extensions: formats[d.kind],
      receive: 'python ' + path.relative(project, stateDir()).split(path.sep)[0] + '/api.py "./' + path.basename(timelineFile) + '" connector-receive ' + id + ' --src result.' + formats[d.kind][0] };
  }
  async function probe(file, kind, ext) {
    try {
      const data = JSON.parse(await run('ffprobe', ['-v', 'error', '-protocol_whitelist', 'file', '-show_entries',
        'format=duration,format_name:stream=codec_type,codec_name,width,height:stream_disposition=attached_pic', '-of', 'json', file]));
      const video = data.streams.find(s => s.codec_type === 'video' && !s.disposition?.attached_pic && s.width && s.height);
      const audio = data.streams.some(s => s.codec_type === 'audio');
      const dur = Number(data.format.duration);
      if (kind === 'image') {
        const codec = ({ jpg: 'mjpeg', jpeg: 'mjpeg' })[ext] || ext;
        if (video?.codec_name === codec && !audio && /^(image2|png_pipe|jpeg_pipe|webp_pipe)$/.test(data.format.format_name)) return {};
      } else if (dur > 0 && Number.isFinite(dur) && (kind === 'audio' ? audio && !video : video)) return { dur };
    } catch { /* invalid or incomplete media */ }
    throw error('prefs.badFile');
  }
  function place(tl, req, d, asset, env) {
    const c = target(tl, d, req);
    if ((tl.root || '.') !== req.root || (d.clip && hash(c) !== req.fingerprint)) throw error('prefs.targetChanged');
    if (d.role) {
      let tr = c || tl.tracks.find(t => t.kind === 'audio' && t.role === d.role && !t.muted && !t.hidden);
      if (!tr) {
        tr = { id: env.uid('t_audio'), kind: 'audio', role: d.role, name: env.t('prefs.dest.' + req.destination), clips: [] };
        tl.tracks.push(tr);
      }
      const clip = { id: env.uid('audio'), type: 'audio', ...asset, label: req.name, start: req.at, in: 0, gain: 0, fade_in: 0, fade_out: 0 };
      tr.clips.push(clip);
      tr.clips.sort((a, b) => a.start - b.start);
      return { clip: clip.id, track: tr.id };
    }
    const now = new Date().toISOString();
    if (d.clip === 'tts') {
      const take = env.uid('take');
      ops.ttsAddTake(c, { ...asset, id: take }, { engine: 'custom', custom: { name: req.name }, text: c.text }, now);
      return { clip: c.id, take, overlap: ops.ttsOverlaps(tl).get(c.id) || null };
    }
    if (d.clip === 'plan') {
      const take = ops.planAddTake(c, req.destination === 'video_take' ? 'video' : req.destination,
        { ...asset, engine: req.name, created: now }, tl.settings?.video_engine);
      return { clip: c.id, take: take.id };
    }
    return {};
  }
  async function receive({ id, src }) {
    if (!/^[a-f0-9]{24}$/.test(id) || !fs.existsSync(record(id))) throw error('prefs.notFound');
    if (pending.has(id)) throw error('prefs.busy');
    pending.add(id);
    try {
      const req = JSON.parse(fs.readFileSync(record(id), 'utf8'));
      if (req.timeline !== path.basename(timelineFile) || !Object.hasOwn(destinations, req.destination)) throw error('prefs.notFound');
      if (req.result) return { ...req.result, duplicate: true };
      const d = destinations[req.destination], ext = String(src).split('.').pop().toLowerCase();
      if (!/^result\.[a-z0-9]+$/i.test(src) || !formats[d.kind].includes(ext)) throw error('prefs.badFile');
      const file = path.join(directory(project, inbox(id)), src);
      if (!fs.existsSync(file) || !fs.lstatSync(file).isFile()) throw error('prefs.badFile');
      const media = await probe(file, d.kind, ext);
      const env = await opsEnvFor(), name = 'gen_' + id + '.' + ext;
      const asset = { src: 'assets/' + d.folder + '/' + name, ...media };
      const base = root(readTimeline());
      if (base !== path.resolve(project, req.root)) throw error('prefs.targetChanged');
      const dst = path.join(directory(base, 'assets/' + d.folder), name);
      await fs.promises.copyFile(file, dst, fs.constants.COPYFILE_EXCL);
      let result;
      try {
        result = await withTimeline(tl => place(tl, req, d, asset, env));
      } catch (e) {
        // Only remove the new copy made for this request. The original remains in its inbox.
        await fs.promises.unlink(dst).catch(() => {});
        throw e;
      }
      req.result = { ...result, ...asset, destination: req.destination };
      atomic.write(record(id), JSON.stringify(req));
      notify('asset');
      return req.result;
    } finally { pending.delete(id); }
  }
  return { prepare, receive };
}
module.exports = { destinations, create };
