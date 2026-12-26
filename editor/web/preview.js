'use strict';
const $ = id => document.getElementById(id);
const movie = $('movie'), still = $('still'), timeline = $('timeline'), seekBar = $('seek');
const memory = new Map(), pointers = new Map();
const device = Array.from(crypto.getRandomValues(new Uint8Array(8)), b => b.toString(16).padStart(2, '0')).join('');
const locale = navigator.language.startsWith('ja') ? 'ja' : 'en';
let dict, tabs = [], data, view, ended = false, seq = 0, epoch = 0, requestStill, lastSend = 0;
let lastRuler, lastTabs, animation, gesture, polling = false, snapshotAt = -1, reviewing = null;
const t = name => dict['web.' + name];
const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
const frame = () => Math.min(Math.round(data.duration * data.fps) - 1, Math.floor(view.time * data.fps + 1e-6));
function time(s, ms = true) {
  const v = Math.round(s * 1000), pad = n => String(n).padStart(2, '0');
  return pad(Math.floor(v / 60000)) + ':' + pad(Math.floor(v / 1000) % 60) + (ms ? '.' + String(v % 1000).padStart(3, '0') : '');
}
function element(tag, text, cls) {
  const el = document.createElement(tag);
  if (text) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function icon(button, key = button.id) {
  button.style.setProperty('--icon', 'url(' + button.dataset.icon + '.svg)');
  button.setAttribute('aria-label', t(key));
}
async function get(url) {
  const res = await fetch(url);
  if (!res.ok) throw Error(String(res.status));
  return res.json();
}
function snapshot() {
  const src = data.video ? movie : still;
  const w = src.videoWidth || src.naturalWidth, h = src.videoHeight || src.naturalHeight;
  if (!w || !h || (data.video ? movie.seeking : snapshotAt !== frame())) return;
  const canvas = document.createElement('canvas'), scale = Math.min(1, 800 / Math.max(w, h));
  canvas.width = w * scale;
  canvas.height = h * scale;
  canvas.getContext('2d').drawImage(src, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL('image/jpeg', .78).split(',')[1];
}
function report(image = false, leave = false) {
  if (!data || ended) return;
  lastSend = performance.now();
  const body = JSON.stringify({ device, seq: ++seq, id: data.id, version: data.version, time: view.time,
    playing: !movie.paused, clip: view.clip, track: view.track, take: reviewing, jpeg: image ? snapshot() : undefined, leave });
  fetch('position', { method: 'POST', body, keepalive: leave }).catch(() => {});
}
function selection() {
  const tr = data.tracks.find(x => x.id === view.track), c = tr?.clips.find(x => x.id === view.clip);
  view.track = tr?.id || null;
  view.clip = c?.id || null;
  for (const el of $('rows').querySelectorAll('button')) {
    el.classList.toggle('selected', !!tr && tr.id === el.dataset.track && el.dataset.clip === c?.id);
  }
  const line = element('div');
  if (!tr) line.textContent = t('hint');
  else {
    line.append(element('b', tr.name + (c ? ' · ' + c.id : '')));
    if (c) line.append(element('time', time(c.start) + ' – ' + time(c.start + c.dur)));
  }
  $('detail').replaceChildren(line);
  if (c) {
    $('detail').append(element('p', c.label));
    if (hasTakes(c)) {
      const button = element('button', t('takes'));
      button.onclick = () => reviewClip(tr, c);
      $('detail').append(button);
    }
  }
}
function rows() {
  const fragment = document.createDocumentFragment();
  for (const tr of data.tracks) {
    const row = element('div', '', 'row' + (tr.off ? ' off' : ''));
    const name = element('button', tr.name, 'track'), lane = element('div', '', 'lane'), tape = element('div', '', 'tape');
    name.dataset.track = tr.id;
    for (const c of tr.clips) {
      const b = element('button', c.label, 'clip' + (c.off ? ' off' : ''));
      Object.assign(b.dataset, { track: tr.id, clip: c.id, type: c.type, start: c.start, dur: c.dur });
      if (c.wave && c.dur) {
        const img = element('img');
        img.alt = '';
        img.src = data.id + '/media/' + c.wave.key;
        img.style.width = 100 * c.wave.dur / c.dur + '%';
        img.style.left = -100 * c.wave.offset / c.dur + '%';
        b.append(img);
      }
      tape.append(b);
    }
    lane.append(tape); row.append(name, lane); fragment.append(row);
  }
  $('rows').replaceChildren(fragment);
  $('rows').scrollTop = view.scroll;
  view.tapes = [...$('rows').querySelectorAll('.tape')];
  selection();
  scale(view.pps);
}
function scale(pps) {
  view.pps = clamp(pps, 3, 600);
  for (const el of $('rows').querySelectorAll('.clip')) {
    const w = Math.max(3, el.dataset.dur * view.pps);
    el.style.left = el.dataset.start * view.pps + 'px';
    el.style.width = w + 'px';
    el.style.paddingInline = w < 16 ? '0' : '5px';
  }
  for (const tape of view.tapes) tape.style.width = data.duration * view.pps + 'px';
  lastRuler = '';
  paint();
}
function paint() {
  const pps = view.pps, width = $('ruler').clientWidth, x = width / 2 - view.time * pps;
  const step = [.2, .5, 1, 2, 5, 10, 15, 30, 60].find(s => s * pps >= 72);
  const first = Math.max(0, Math.floor(-x / (step * pps)) - 1);
  const key = first + '/' + width;
  if (lastRuler !== key) {
    lastRuler = key;
    const marks = document.createDocumentFragment();
    for (let i = first * 5; i <= (first + Math.ceil(width / (step * pps)) + 3) * 5; i++) {
      const s = i * step / 5;
      if (s > data.duration + .00001) break;
      const tick = element('span', i % 5 ? '' : time(s, step < 1));
      tick.dataset.x = s * pps;
      marks.append(tick);
    }
    $('ruler').replaceChildren(marks);
  }
  for (const mark of $('ruler').children) mark.style.left = +mark.dataset.x + x + 'px';
  for (const tape of view.tapes) tape.style.transform = 'translateX(' + x + 'px)';
  $('now').textContent = time(view.time);
  seekBar.value = view.time;
  seekBar.style.setProperty('--pct', 100 * view.time / data.duration + '%');
}
function drawStill() {
  clearTimeout(requestStill);
  $('note').textContent = t(data.stale ? 'stale' : 'still');
  const tag = epoch, f = frame();
  still.hidden = true;
  snapshotAt = -1;
  requestStill = setTimeout(async function load() {
    if (epoch !== tag || f !== frame()) return;
    try {
      const res = await fetch(data.id + '/still/' + f);
      if (epoch !== tag || f !== frame()) return;
      if (res.status === 429) { requestStill = setTimeout(load, 250); return; }
      if (!res.ok) throw Error();
      const url = URL.createObjectURL(await res.blob());
      if (epoch !== tag || f !== frame()) { URL.revokeObjectURL(url); return; }
      still.onload = () => {
        URL.revokeObjectURL(url);
        if (epoch !== tag || f !== frame()) return;
        still.hidden = false;
        snapshotAt = f;
        report(true);
      };
      still.src = url;
    } catch { if (epoch === tag && f === frame()) $('note').textContent = t('failed'); }
  }, 180);
}
function seek(s, notify = true) {
  if (!data) return;
  movie.pause();
  view.time = clamp(s, 0, data.duration);
  if (data.video) movie.currentTime = view.time;
  else drawStill();
  paint();
  if (notify) report();
}
function playback() {
  cancelAnimationFrame(animation);
  if (!data?.video) return;
  view.time = Math.min(data.duration, movie.currentTime);
  paint();
  if (!movie.paused) {
    animation = requestAnimationFrame(playback);
    if (performance.now() - lastSend > 350) report();
  }
}
function toggle() {
  if (!data?.video) return;
  if (movie.paused) movie.play().catch(() => { if (data?.video) $('note').textContent = t('failed'); });
  else movie.pause();
}
function playIcon() {
  $('play').dataset.icon = movie.paused ? 'play' : 'pause';
  icon($('play'), $('play').dataset.icon);
}
movie.onplay = () => { playIcon(); playback(); report(); };
movie.onpause = () => {
  cancelAnimationFrame(animation);
  playIcon();
  if (data?.video && !movie.seeking && movie.readyState >= 2) { playback(); report(true); }
};
movie.onseeked = movie.onloadeddata = () => { if (data?.video && movie.paused) report(true); };
movie.onerror = () => { if (data?.video) $('note').textContent = t('failed'); };
movie.onloadedmetadata = () => {
  if (!data?.video) return;
  $('note').textContent = Math.abs(movie.duration - data.duration) > 1 / data.fps ? t('range') : '';
  movie.currentTime = view.time;
};
$('play').onclick = toggle;
seekBar.oninput = () => seek(+seekBar.value);
$('first').onclick = () => seek(0);
$('last').onclick = () => seek((Math.round(data.duration * data.fps) - 1) / data.fps);
$('prev').onclick = () => seek((frame() - 1) / data.fps);
$('next').onclick = () => seek(Math.min(frame() + 1, Math.round(data.duration * data.fps) - 1) / data.fps);
$('zoomIn').onclick = () => scale(view.pps * 1.5);
$('zoomOut').onclick = () => scale(view.pps / 1.5);
window.onresize = () => { if (data) paint(); };

function distance() {
  const [a, b] = pointers.values();
  return Math.max(1, Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY));
}
timeline.onpointerdown = e => {
  if (!data || e.target.closest('#scale')) return;
  timeline.setPointerCapture(e.pointerId);
  pointers.set(e.pointerId, e);
  if (pointers.size === 1) gesture = { x: e.clientX, y: e.clientY, time: view.time, top: $('rows').scrollTop, target: e.target };
  if (pointers.size === 2) Object.assign(gesture, { mode: 'zoom', distance: distance(), pps: view.pps });
};
timeline.onpointermove = e => {
  if (!pointers.has(e.pointerId)) return;
  pointers.set(e.pointerId, e);
  const g = gesture, dx = e.clientX - g.x, dy = e.clientY - g.y;
  if (!g.mode && Math.hypot(dx, dy) > 5) g.mode = Math.abs(dx) > Math.abs(dy) ? 'seek' : 'scroll';
  if (g.mode === 'zoom' && pointers.size === 2) scale(g.pps * distance() / g.distance);
  if (g.mode === 'scroll') $('rows').scrollTop = g.top - dy;
  if (g.mode === 'seek') seek(g.time - dx / view.pps, false);
};
let tapped;
timeline.onpointercancel = e => { tapped = null; pointers.delete(e.pointerId); };
timeline.onpointerup = e => {
  if (!pointers.delete(e.pointerId) || pointers.size) return;
  if (!gesture.mode) {
    const b = gesture.target.closest('button');
    view.clip = b?.dataset.clip;
    view.track = b?.dataset.track;
    if (!b) {
      const r = $('ruler').getBoundingClientRect();
      seek(view.time + (e.clientX - r.left - r.width / 2) / view.pps, false);
    }
    selection();
    const now = performance.now();
    if (view.clip && tapped?.button === b && now - tapped.time <= 400) {
      const tr = data.tracks.find(x => x.id === view.track);
      reviewClip(tr, tr.clips.find(c => c.id === view.clip));
      tapped = null;
    } else tapped = view.clip ? { button: b, time: now } : null;
  } else tapped = null;
  report(movie.paused);
};
function showTabs() {
  const key = JSON.stringify(tabs.map(s => s.id)) + data?.id;
  if (lastTabs === key) return;
  lastTabs = key;
  $('tabs').replaceChildren(...tabs.map(s => {
    const duplicate = tabs.some(o => o !== s && o.name === s.name);
    const b = element('button', (duplicate ? s.project + ' / ' : '') + s.name.replace(/\.cut\.json$/i, ''));
    b.setAttribute('aria-pressed', String(s.id === data?.id));
    b.onclick = () => loadScene(s);
    return b;
  }));
  $('tabs').querySelector('[aria-pressed=true]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
}
async function loadScene(s) {
  const tag = ++epoch;
  try {
    const model = await get(s.id + '/timeline');
    if (tag !== epoch) return;
    reviewing = null;
    tapped = null;
    screenBack(true);
    pointers.clear();
    movie.pause();
    if (data) {
      view.scroll = $('rows').scrollTop;
      delete view.tapes;
    }
    data = model;
    $('transport').inert = timeline.inert = false;
    view = memory.get(s.id) || { time: 0, pps: 48, scroll: 0 };
    view.time = Math.min(view.time, data.duration);
    memory.set(s.id, view);
    $('name').textContent = s.name;
    $('total').textContent = time(data.duration);
    seekBar.max = data.duration;
    $('expand').disabled = $('play').disabled = !data.video;
    $('note').textContent = t(data.video ? 'loading' : data.stale ? 'stale' : 'still');
    movie.hidden = !data.video;
    still.hidden = true;
    snapshotAt = -1;
    movie.removeAttribute('src');
    if (data.video) movie.src = s.id + '/media/' + data.video;
    movie.load();
    if (!data.video) drawStill();
    playIcon();
    showTabs();
    showJob();
    rows();
    report();
  } catch { if (tag === epoch) $('note').textContent = t('failed'); }
}
function end() {
  ended = true;
  epoch++;
  movie.pause();
  $('menu').close();
  $('fileMenu').close();
  screenBack(true);
  $('end').hidden = false;
}
async function refresh(list) {
  tabs = list;
  for (const id of memory.keys()) if (!tabs.some(s => s.id === id)) memory.delete(id);
  if (!tabs.length) return end();
  const current = tabs.find(s => s.id === data?.id) || tabs[0];
  showTabs();
  showJob();
  if (current.error) {
    movie.pause();
    $('note').textContent = t('failed');
  } else if (current.id !== data?.id || current.version !== data?.version) await loadScene(current);
}
async function poll() {
  if (ended || polling) return;
  polling = true;
  try {
    const list = await get('tabs');
    if (!ended) await refresh(list);
    $('status').textContent = t('read');
    $('status').classList.remove('warn');
  } catch {
    $('status').textContent = t('waiting');
    $('status').classList.add('warn');
  } finally { polling = false; }
}
$('settings').onclick = () => $('menu').showModal();
$('close').onclick = () => $('menu').close();
async function stop(all) {
  if (!data || !confirm(t(all ? 'confirmAll' : 'confirm'))) return;
  try {
    const res = await fetch('stop', { method: 'POST', headers: { 'X-Mittler-Preview': 'stop' }, body: JSON.stringify({ id: data.id, all }) });
    if (!res.ok) throw Error();
    $('menu').close();
    await refresh(await res.json());
  } catch { $('note').textContent = t('fail'); }
}
$('stop').onclick = () => stop(false);
$('all').onclick = () => stop(true);
window.onpagehide = () => report(false, true);
document.addEventListener('visibilitychange', () => {
  if (document.hidden) {
    movie.pause();
    $('player').querySelector('video,audio')?.pause();
  } else poll();
});

async function init() {
  $('transport').inert = timeline.inert = true;
  dict = await get(locale + '.json');
  document.documentElement.lang = locale;
  document.querySelectorAll('[data-t]').forEach(el => { el.textContent = t(el.dataset.t); });
  document.querySelectorAll('[data-icon]').forEach(b => icon(b, b.dataset.icon === 'x' ? 'close' : b.id));
  for (const id of ['expand', 'reviewClose']) $(id).setAttribute('aria-label', t(id));
  sizeLabel();
  for (const id of ['zoomIn', 'zoomOut', 'tabs', 'seek']) $(id).setAttribute('aria-label', t(id === 'seek' ? 'time' : id));
  await poll();
  setInterval(poll, 1500);
  setInterval(() => { if (!document.hidden && performance.now() - lastSend > 1800) report(); }, 2000);
}
window.addEventListener('DOMContentLoaded', init);
