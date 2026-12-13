// ためた絵（2026-11-16。pyengine/mittler/fcache.py・bake.py、server.js の /api/cachemap・/api/cframe・/api/bake）。
// 編集画面の側でやること：
// - 目盛りの下に、ためてあるコマの印（今のタイムラインの絵がためてある区間）。
// - 止めて手を離すと（IDLE_MS）、サーバーに裏で先に描いてもらう（再生位置から先。優先度の低いプロセス。直す・書き出すと止まる）。
// - ▶：再生位置から先 AHEAD_S 秒のコマがだいたいためてあり、音のトラックがあれば、書き出し版の動画ではなく、ためた絵（小さな JPEG）を時計で流す。
// - プレビューの下の「裏で描く」ボタン（裏で描くのを止められる。既定は切）：押すと切（今描いているものをすぐ止めて、
//   入に戻すまで自分では始めない。この PC のこの画面で覚える）・もう一度押すと入。描いているあいだは進み具合（一時停止中はそう出る）。
//   ためていないコマは、今までの「描けたコマから」と同じく描画サーバーに頼む。
(function () {
  const IDLE_MS = 2500, AHEAD_S = 2, NEED = 0.8, PRELOAD = 45, POLL_MS = 3000, MAX_CONC = 4;
  const C = { map: null, stamp: '', bake: null, lastInput: Date.now(), lastAsk: 0, imgs: new Map(), q: [], inflight: 0, gen: 0, refreshing: false, timer: null };
  // 既定は切。ボタンで入にしたら覚える（'0'）
  C.off = (() => { try { return localStorage.getItem('cc.bakeOff') !== '0'; } catch (e) { return true; } })();
  const stampNow = () => `${S.edits}:${S.ver}`;
  const url = k => `/api/cframe?k=${k}&v=${C.map.epoch || 0}&token=${TOKEN}`;

  async function refresh() {
    if (C.refreshing || !S.tl) return;
    C.refreshing = true;
    const stamp = stampNow();
    try {
      const r = await api(`/api/cachemap?from=0&to=${dur()}`, { cache: 'no-store' });
      const j = await r.json();
      if (stamp === stampNow() && j && Array.isArray(j.keys)) {
        if (C.stamp !== stamp || C.map?.epoch !== j.epoch) stopPlay();
        else for (const [i, item] of C.imgs) if (item.key !== j.keys[i]) discard(item);
        C.map = j; C.stamp = stamp; C.bake = j.bake || null; drawBar(); showBtn();
      }
    } catch (e) { }
    finally { C.refreshing = false; }
    clearTimeout(C.timer);
    if (stamp !== stampNow()) C.timer = setTimeout(refresh, 100);  // 取得中に編集されたら最新の地図を取り直す
    else if (C.bake && C.bake.state === 'running') C.timer = setTimeout(refresh, POLL_MS);  // 裏で描いているあいだは、印を伸ばしていく
  }
  const fresh = () => C.map && C.stamp === stampNow();

  // 目盛りの下の印（ためてある続きの区間ごとに 1 本）
  function drawBar() {
    const ru = $('ruler'); if (!ru) return;
    ru.querySelectorAll('.cbar').forEach(e => e.remove());
    if (!C.map || !fresh()) return;
    const { fps, n0, keys } = C.map; let h = '', a = -1;
    for (let i = 0; i <= keys.length; i++) {
      const on = i < keys.length && !!keys[i];
      if (on && a < 0) a = i;
      if (!on && a >= 0) { h += `<div class="cbar" style="left:${(n0 + a) / fps * S.pps}px;width:${Math.max(1, (i - a) / fps * S.pps)}px"></div>`; a = -1; }
    }
    if (h) ru.insertAdjacentHTML('beforeend', h);
    const n = keys.filter(Boolean).length;
    ru.title = $t('cache.barTip', { n, total: keys.length }) + (C.bake && C.bake.state === 'running' ? $t('cache.baking', { done: C.bake.done, total: C.bake.total }) : '');
  }

  // 止めて手を離したら、裏で先に描いてもらう（サーバーが動いているものは続ける。直す・書き出すとサーバーが止める）
  // 操作した瞬間に、裏で描いているものを一時停止してもらう（シーク・ドラッグの絵を先に。サーバーは静かになって 2.5 秒で続ける。プレビューの絵の頼みでも止まる）
  let lastPause = 0;
  const pauseBake = () => {
    C.lastInput = Date.now();
    if (!C.bake || C.bake.state !== 'running' || Date.now() - lastPause < 800) return;
    lastPause = Date.now();
    api('/api/bake/pause', { method: 'POST' }).catch(() => { });
  };
  ['pointerdown', 'pointermove', 'keydown', 'wheel'].forEach(ev => window.addEventListener(ev, e => {
    if (e.type === 'pointermove' && !e.buttons) return;  // ドラッグ（押したまま動かす）だけ
    pauseBake();
  }, { capture: true, passive: true }));
  setInterval(async () => {
    if (!S.tl || S.playing || S.dragging || S.saveTimer || S.saving) return;
    if (Date.now() - C.lastInput < IDLE_MS || Date.now() - C.lastAsk < 5000) return;
    if (C.off || (C.bake && (C.bake.state === 'running' || C.bake.off))) return;
    if (fresh() && C.map.keys.every(Boolean)) return;  // 全部ためてある
    C.lastAsk = Date.now();
    try {
      const j = await (await api('/api/bake', { method: 'POST', body: JSON.stringify({ from: S.t }), headers: { 'Content-Type': 'application/json' } })).json();
      C.bake = j; showBtn(); if (j.ok) refresh();
    } catch (e) { }
  }, 1000);

  // ▶ でためた絵を流せるか（今のタイムラインの地図で、再生位置から先 AHEAD_S 秒の NEED 以上がためてある）
  function canPlay(t) {
    if (!fresh()) return false;
    const { fps, n0, keys } = C.map, a = Math.round(t * fps) - n0, b = Math.min(keys.length, a + Math.round(AHEAD_S * fps));
    if (a < 0 || b <= a) return false;
    let n = 0; for (let i = a; i < b; i++) if (keys[i]) n++;
    return n / (b - a) >= NEED;
  }
  function pumpImgs() {
    const g = C.gen;
    while (C.inflight < MAX_CONC && C.q.length) {
      const item = C.q.shift();
      if (C.imgs.get(item.j) !== item) continue;
      C.inflight++;
      const done = () => {
        item.im.onload = item.im.onerror = null;
        if (C.gen === g) { C.inflight--; queueMicrotask(pumpImgs); }
        if (item.resolve) item.resolve();
      };
      item.im.onload = done;
      item.im.onerror = done;
      item.im.src = url(item.key);
    }
  }
  function discard(item) {
    C.imgs.delete(item.j);
    // シークで読み込み中の画像を捨てたときも、占有中の接続枠を必ず返す。
    const done = item.im.onload;
    item.im.onload = item.im.onerror = null;
    if (done) { item.im.removeAttribute('src'); done(); }
    else if (item.resolve) item.resolve();
  }
  function enqueueImg(j, key, wait) {
    let item = C.imgs.get(j);
    if (!item) {
      item = { j, key, im: new Image() };
      C.imgs.set(j, item);
      C.q.push(item);
      pumpImgs();
    }
    if (!wait) return null;
    const im = item.im;
    // キュー内でまだ src の無い Image も complete になる。実際の読み込みを待つ。
    if (!item.ready) {
      const loaded = im.src && im.complete ? Promise.resolve() : new Promise(resolve => { item.resolve = resolve; });
      item.ready = loaded.then(() => im.naturalWidth ? im.decode().catch(() => { }) : undefined);
    }
    return item.ready;
  }
  // 再生中の 1 コマ：ためてあれば（読めていれば）出して true、ためていなければ false（呼ぶ側が描画サーバーに頼む）
  function show(t) {
    if (!fresh()) return false;
    const { fps, n0, keys } = C.map, i = Math.round(t * fps) - n0, k = keys[i];
    const lo = i - 5, hi = Math.min(keys.length, i + PRELOAD);
    for (const [j, item] of C.imgs) if (j < lo || j > hi + 10) discard(item);
    for (let j = Math.max(0, i); j < hi; j++) {  // 先読み（同時接続 MAX_CONC=4 で制御）
      if (keys[j] && !C.imgs.has(j)) enqueueImg(j, keys[j], false);
    }
    if (!k) return false;
    const im = C.imgs.get(i)?.im;
    if (!im || !im.complete || !im.naturalWidth) return false;
    const img = $('frameImg'); if (img.src !== im.src) img.src = im.src; img.hidden = false;
    return true;
  }
  function stopPlay() {
    C.gen++; C.q = []; C.inflight = 0;
    for (const item of C.imgs.values()) discard(item);
  }
  // ▶ の前に、再生位置から先 PRIME_S 秒のためた絵を読み込んで（JPEG を絵にする decode まで）待つ（最大 PRIME_MS）。
  // 待たずに時計と音を動かすと、先読みが追いつくまで最初のコマが前の絵のまま止まって見えた（2026-11-29）
  const PRIME_S = 0.5, PRIME_MS = 1500;
  function prime(t) {
    if (!fresh()) return Promise.resolve();
    const { fps, n0, keys } = C.map, i = Math.round(t * fps) - n0, b = Math.min(keys.length, i + Math.max(1, Math.round(PRIME_S * fps)));
    const ps = [];
    for (let j = Math.max(0, i); j < Math.min(keys.length, i + PRELOAD); j++) {
      if (!keys[j]) continue;
      const p = enqueueImg(j, keys[j], j < b);
      if (p) ps.push(p);
    }
    return Promise.race([Promise.all(ps), new Promise(ok => setTimeout(ok, PRIME_MS))]);
  }

  // 「裏で描く」ボタン：入・切と、描いているあいだの進み具合
  function showBtn() {
    const b = $('bakeBtn'); if (!b) return;
    const bk = C.bake || {}, cfgOff = !!bk.off, run = !C.off && !cfgOff && bk.state === 'running';
    const pct = run && bk.total ? Math.floor(100 * bk.done / bk.total) : null;
    // ボタンはアイコン（再生の操作の並びを狭くしない）。描いているあいだだけ %・一時停止は ‖、切は斜線。状態の言葉はツールチップと aria-label
    $('bakeTxt').textContent = run ? (bk.paused ? '‖' : (pct == null ? '…' : pct + '%')) : '';
    const word = C.off || cfgOff ? $t('bake.off') : run ? (bk.paused ? $t('bake.paused') : $t('bake.run', { p: pct == null ? '…' : pct })) : $t('bake.on');
    b.classList.toggle('off', C.off || cfgOff); b.classList.toggle('run', run);
    b.disabled = cfgOff;
    b.title = word + ' — ' + (cfgOff ? $t('bake.cfgOff') : (C.off ? $t('bake.tipOff') : $t('bake.tipOn')) + (run ? $t('cache.baking', { done: bk.done, total: bk.total }) : ''));
    b.setAttribute('aria-label', word);
  }
  async function setOff(off) {
    C.off = !!off;
    try { localStorage.setItem('cc.bakeOff', C.off ? '1' : '0'); } catch (e) { }
    if (C.off) { try { const j = await (await api('/api/bake/stop', { method: 'POST' })).json(); C.bake = j; } catch (e) { } }
    else C.lastAsk = 0;
    showBtn();
    setStatus($L(C.off ? 'bake.stOff' : 'bake.stOn'), 'ok');
  }
  $('bakeBtn').addEventListener('click', () => setOff(!C.off));
  setInterval(() => { if (C.bake && C.bake.state === 'running') showBtn(); }, 1000);

  // 指定時刻 t のためた絵の鍵（最新地図にあれば返す。停止時の高速プレビュー表示用）
  function keyAt(t) {
    if (!fresh()) return null;
    const { fps, n0, keys } = C.map, i = Math.round(t * fps) - n0;
    return (i >= 0 && i < keys.length && keys[i]) ? keys[i] : null;
  }
  const prev = window.MITTLER_ON_CHANGE;
  window.MITTLER_ON_CHANGE = kinds => {
    if (prev) prev(kinds);
    const cleared = kinds.includes('cache-clear');
    if (cleared) { stopPlay(); C.map = null; drawBar(); }
    C.lastInput = Date.now(); clearTimeout(C.timer); C.timer = setTimeout(refresh, cleared ? 0 : 1500);
  };
  window.MITTLER_CACHE = { refresh, drawBar, canPlay, show, stopPlay, prime, setOff, keyAt, url, state: () => ({ map: C.map, fresh: fresh(), bake: C.bake, off: C.off }) };
  if (window.MITTLER_I18N) MITTLER_I18N.onChange(() => { showBtn(); drawBar(); });  // 言葉を切り替えたら入れ直す
  showBtn();
  setTimeout(refresh, 1500);
})();
