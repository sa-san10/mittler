// Read-only review tools. Selection on this screen never changes activeTake.
'use strict';
async function action(name, args = {}) {
  const result = await fetch(name, { method: 'POST', headers: { 'X-Mittler-Preview': name },
    body: JSON.stringify({ id: data.id, version: data.version, ...args }) });
  if (!result.ok) throw Error(String(result.status));
  return result.json();
}

$('fileClose').onclick = () => $('fileMenu').close();
$('files').onclick = async () => {
  if (!data) return;
  movie.pause();
  const source = data.id, menu = $('fileMenu');
  $('project').textContent = tabs.find(s => s.id === source)?.project || '';
  $('fileList').replaceChildren();
  $('fileHelp').textContent = t('loading');
  menu.showModal();
  try {
    const items = await get(source + '/files');
    if (data.id !== source || !menu.open) return;
    $('fileHelp').textContent = t('filesHelp');
    for (const item of items) {
      const button = element('button', item.name);
      if (item.id) button.append(element('small', t(item.id === source ? 'current' : 'opened')));
      button.setAttribute('aria-current', String(item.id === source));
      button.onclick = async () => {
        if (item.id === data.id) return menu.close();
        if (data.id !== source) return menu.close();
        $('fileList').inert = true;
        try {
          const opened = await action('open', { key: item.key });
          if (!menu.open) return;
          tabs = opened.tabs;
          menu.close();
          await loadScene(tabs.find(s => s.id === opened.id));
        } catch { $('fileHelp').textContent = t('openFail'); }
        finally { $('fileList').inert = false; }
      };
      $('fileList').append(button);
    }
  } catch { $('fileHelp').textContent = t('openFail'); }
};

let jobKey = '', noticeTimer, submitting = false;
function notice(message) {
  clearTimeout(noticeTimer);
  $('job').hidden = false;
  $('progress').textContent = message;
  $('cancel').hidden = true;
  noticeTimer = setTimeout(() => { $('job').hidden = true; }, 6000);
}
$('job').onclick = e => e.stopPropagation();
function showJob() {
  if (!data) return;
  const scene = tabs.find(s => s.id === data.id), job = scene?.job;
  const busy = job && ['rendering', 'cancelling'].includes(job.state);
  $('render').disabled = !scene || scene.error || !!busy || submitting;
  $('render').title = t('renderTip');
  const key = data.id + JSON.stringify(job);
  if (jobKey === key) return;
  jobKey = key;
  clearTimeout(noticeTimer);
  $('job').hidden = !job;
  if (!job) return;
  if (!busy) return notice(t(job.state === 'failed' ? 'renderFailed' : job.state));
  $('cancel').hidden = job.state !== 'rendering';
  $('progress').textContent = t(job.state) + (job.total && job.state === 'rendering' ?
    ' · ' + Math.floor(100 * job.done / job.total) + '%' : '');
}
async function renderAction(name) {
  if (submitting || !data) return;
  const scene = data.id;
  submitting = $('render').disabled = true;
  try {
    const list = await action(name);
    if (scene === data.id) await refresh(list);
  } catch (e) {
    if (scene === data.id) notice(t(e.message === '429' ? 'busyRender' : e.message === '409' ? 'changed' : 'renderFailed'));
  } finally { submitting = false; showJob(); }
}
$('render').onclick = () => renderAction('render');
$('cancel').onclick = () => renderAction('cancel');

const hasTakes = clip => clip.type === 'plan' || clip.type === 'tts';
let reviewNumber = 0;
function clearPlayer() {
  controlVideo(null);
  const media = $('player').querySelector('video,audio');
  if (media) {
    media.onerror = null;
    media.pause();
    media.removeAttribute('src');
    media.load();
  }
  $('player').replaceChildren();
}
$('reviewClose').onclick = () => screenBack();
function closeReview() {
  reviewNumber++;
  clearPlayer();
  reviewing = null;
  $('review').hidden = true;
  $('editor').hidden = false;
  paint();
  report();
}
function setPlayer(kind, url, autoplay = false, alt = '') {
  clearPlayer();
  const player = element(kind === 'image' ? 'img' : kind);
  $('player').append(player);
  if (kind === 'image') player.alt = alt;
  else {
    player.controls = kind === 'audio';
    if (kind === 'video') controlVideo(player);
    player.playsInline = true;
    player.preload = 'metadata';
    player.autoplay = autoplay;
    player.setAttribute('controlsList', 'nodownload');
  }
  player.onerror = () => {
    if (player.isConnected) $('takeNote').textContent = t('takeError');
  };
  player.src = url;
  return player;
}
function chooseTake(item, button, play) {
  reviewing = item.key;
  report();
  for (const b of $('takeList').querySelectorAll('button')) b.setAttribute('aria-pressed', String(b === button));
  $('takeNote').textContent = t('takeTip');
  const base = data.id + '/';
  const player = setPlayer(item.kind, base + 'take/' + item.key, play, item.id);
  if (item.kind === 'video') {
    player.onerror = () => {
      if (!player.isConnected) return;
      $('takeNote').textContent = t('loading');
      const converted = setPlayer('video', base + 'converted/' + item.key, play);
      converted.onloadedmetadata = () => { $('takeNote').textContent = t('takeTip'); };
    };
  }
}

async function reviewClip(track, clip) {
  movie.pause();
  const request = ++reviewNumber;
  $('reviewTitle').textContent = t(hasTakes(clip) ? 'takes' : 'details') + ' · ' + track.name;
  $('clipInfo').textContent = clip.label + '  /  ' + time(clip.start) + ' – ' + time(clip.start + clip.dur);
  $('takeList').replaceChildren();
  clearPlayer();
  history.pushState({ screen: 'review' }, '');
  $('editor').hidden = true;
  $('review').hidden = false;
  if (!hasTakes(clip)) {
    $('takeNote').textContent = t(data.video ? 'interval' : 'needRender');
    if (data.video) {
      const player = setPlayer('video', data.id + '/media/' + data.video);
      player.onloadedmetadata = () => { player.currentTime = clip.start; };
      player.onplay = () => {
        if (player.currentTime >= clip.start + clip.dur || player.currentTime < clip.start) player.currentTime = clip.start;
      };
      player.ontimeupdate = () => {
        if (clip.dur && player.currentTime >= clip.start + clip.dur) player.pause();
      };
    }
    return;
  }
  $('takeNote').textContent = t('loading');
  try {
    const takes = await action('takes', { track: track.id, clip: clip.id });
    if (request !== reviewNumber || $('review').hidden) return;
    let group, first, selected;
    for (const item of takes) {
      if (item.group !== group) {
        group = item.group;
        $('takeList').append(element('h3', t(group)));
      }
      const b = element('button', item.id || t(group));
      const details = [];
      if (item.active) details.push(t('active'));
      if (!item.key) details.push(t('missing'));
      else if (item.dur) details.push(time(item.dur));
      b.append(element('small', details.join(' · ')));
      b.disabled = !item.key;
      b.onclick = () => chooseTake(item, b, true);
      $('takeList').append(b);
      if (item.key && !first) first = [item, b];
      if (item.key && item.active && !selected && item.group === first[0].group) selected = [item, b];
    }
    if (first) chooseTake(...(selected || first), false);
    else $('takeNote').textContent = t('noTakes');
  } catch { if (request === reviewNumber) $('takeNote').textContent = t('takeError'); }
}
