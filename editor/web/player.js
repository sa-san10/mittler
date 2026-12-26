// Keep the playing video in place. Only the control bar moves between the two screens.
'use strict';
const controls = $('controls'), videoSeek = $('videoSeek');
let cinema, hideTimer, controlled, events, scrollTopBefore;

function showControls() {
  clearTimeout(hideTimer);
  cinema?.classList.remove('quiet');
  if (cinema && controlled && !controlled.paused && !controls.matches(':active')) {
    hideTimer = setTimeout(() => cinema?.classList.add('quiet'), 2500);
  }
}
function updateBar() {
  const duration = Number.isFinite(controlled.duration) ? controlled.duration : 0;
  const at = controlled.currentTime;
  $('elapsed').textContent = time(at, false);
  $('length').textContent = time(duration, false);
  videoSeek.disabled = !duration;
  videoSeek.max = duration || 1;
  videoSeek.value = at;
  videoSeek.style.setProperty('--pct', 100 * at / videoSeek.max + '%');
}
function updateButton() {
  const key = controlled.paused ? 'play' : 'pause';
  $('videoPlay').dataset.icon = key;
  icon($('videoPlay'), key);
  showControls();
}
function controlVideo(video) {
  events?.abort();
  controlled = video;
  controls.hidden = !video;
  if (!video) return;
  events = new AbortController();
  const opts = { signal: events.signal };
  for (const name of ['timeupdate', 'durationchange', 'seeked']) video.addEventListener(name, updateBar, opts);
  for (const name of ['play', 'pause']) video.addEventListener(name, updateButton, opts);
  videoSeek.setAttribute('aria-label', t('time'));
  updateBar();
  updateButton();
}
function sizeLabel() {
  $('videoSize').setAttribute('aria-label', t(cinema ? 'shrink' : 'expand'));
}
function expandVideo(container) {
  if (cinema) return;
  if (container === $('stage')) {
    if (!data?.video) return;
    container.append(controls);
    controlVideo(movie);
  }
  if (!controlled) return;
  cinema = container;
  scrollTopBefore = $(cinema === $('stage') ? 'rows' : 'takeList').scrollTop;
  cinema.classList.add('cinema');
  for (const el of cinema.parentElement.children) if (el !== cinema) el.inert = true;
  sizeLabel();
  showControls();
  history.pushState({ screen: 'cinema' }, '');
  // Some phone browsers only allow fullscreen for native video. The fixed layout works there too.
  if (cinema.requestFullscreen) cinema.requestFullscreen({ navigationUI: 'hide' }).catch(() => {});
}
function shrinkVideo() {
  clearTimeout(hideTimer);
  const scroller = $(cinema === $('stage') ? 'rows' : 'takeList'), top = scrollTopBefore;
  const scene = data;
  const exit = document.fullscreenElement === cinema ? document.exitFullscreen() : null;
  cinema.classList.remove('cinema', 'quiet');
  for (const el of cinema.parentElement.children) el.inert = false;
  if (cinema === $('stage')) {
    controlVideo(null);
    $('watch').append(controls);
  }
  cinema = null;
  sizeLabel();
  // The native fullscreen layer stays out of flow until exitFullscreen resolves.
  const restore = () => { if (!cinema && data === scene) scroller.scrollTop = top; };
  if (exit) exit.then(restore, restore);
  else restore();
}
function screenBack(all = false, popped = false) {
  let count = 0;
  if (cinema) { shrinkVideo(); count++; }
  if ((!count || all) && !$('review').hidden) { closeReview(); count++; }
  if (count && !popped) history.go(-count);
}
window.addEventListener('popstate', e => {
  if (e.state?.screen !== 'cinema') screenBack(!e.state?.screen, true);
});
document.addEventListener('fullscreenchange', () => {
  if (cinema && !document.fullscreenElement) screenBack();
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && (cinema || !$('review').hidden)) screenBack();
});
$('expand').onclick = () => expandVideo($('stage'));
$('videoSize').onclick = () => cinema ? screenBack() : expandVideo($('watch'));
controls.onclick = e => e.stopPropagation();
controls.onpointerdown = () => clearTimeout(hideTimer);
controls.onpointerup = controls.onpointercancel = () => requestAnimationFrame(showControls);
$('videoPlay').onclick = () => {
  if (controlled === movie) toggle();
  else if (controlled.paused) controlled.play().catch(() => { $('takeNote').textContent = t('takeError'); });
  else controlled.pause();
};
videoSeek.oninput = () => {
  if (controlled === movie && movie.paused) seek(+videoSeek.value);
  else controlled.currentTime = +videoSeek.value;
  updateBar();
};
$('stage').onclick = $('watch').onclick = e => {
  if (cinema) {
    if (cinema.classList.contains('quiet') || controlled.paused) showControls();
    else cinema.classList.add('quiet');
  } else if (e.currentTarget === $('stage')) toggle();
  else if (controlled) $('videoPlay').click();
};
