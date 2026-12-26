// Settings for this view, this timeline and this PC each use their existing save path.
(() => {
  const panel = $('prefs'), icon = MITTLER_ICON;
  const T = (k, v) => $t('prefs.' + k, v);
  const pages = { connections: 'link', general: 'mouse-pointer-2', project: 'clapperboard', generation: 'sparkles', render: 'film', master: 'trophy' };
  const group = k => k.startsWith('master.') ? 'master' : /^(codex|openai|image|gemini|voicevox|pih3)\.|^presetsDir$/.test(k) ? 'generation' : 'render';
  const kinds = { image: 'image', video: 'film', music: 'music', sfx: 'drum', tts: 'mic', start_frame: 'image', end_frame: 'image', video_take: 'film' };
  let page, settings, catalog, form, initial, editing, busy, pending, serial = 0;
  let settingsError, catalogError;
  const option = (v, title, value) => `<option value="${esc(v)}" ${v === value ? 'selected' : ''}>${esc(title)}</option>`;
  const select = (name, value, choices, label = v => v || T('default')) =>
    `<select name="${name}">${choices.map(v => option(v, label(v), value)).join('')}</select>`;
  const check = (name, value) => `<input type="checkbox" name="${name}" ${value ? 'checked' : ''}>`;
  const input = (name, value, attrs = '') => `<input name="${name}" value="${esc(value ?? '')}" ${attrs}>`;
  const row = (label, field, hint = '') => `<label class="pf-row"><span>${esc(label)}${hint ? `<small>${esc(hint)}</small>` : ''}</span>${field}</label>`;
  const btn = (act, label, glyph = '', cl = '') => `<button type="button" data-act="${act}" class="${cl}">${glyph ? icon(glyph) : ''}${esc(label)}</button>`;
  function message(text = '', bad = false) {
    const m = panel.querySelector('footer .pf-message');
    if (m) { m.textContent = text; m.classList.toggle('bad', bad); }
  }
  async function request(path, data) {
    const opts = data ? { method: 'POST', body: JSON.stringify(data), headers: { 'Content-Type': 'application/json' } } : {};
    // 読み込みだけに上限を設ける。保存中は VS Code の確認を待つ。
    if (!data || data.action === 'status') opts.signal = AbortSignal.timeout(15000);
    let r, j;
    try {
      r = await api('/api/' + path, opts);
      j = await r.json();
    } catch {
      throw new Error(T('disconnected'));
    }
    if (r.status === 403) throw new Error(T('expired'));
    if (!r.ok || !j.ok) throw new Error(j.error || T('storageError'));
    return j;
  }
  const values = () => Object.fromEntries(Array.from(form.elements).filter(el => el.name && !el.disabled)
    .map(el => [el.name, el.type === 'checkbox' ? el.checked : el.value]));
  function dirty() { return form && initial && JSON.stringify(initial) !== JSON.stringify(values()); }
  function footer(confirm) {
    panel.querySelector('footer').innerHTML = `<span class="pf-message" role="status"></span>` +
      (confirm ? btn('stay', T('cancel')) + btn('yes', T(confirm), '', 'primary') :
      btn('close', T('close')) + (form && page !== 'connections' && (['connector', 'project', 'general'].includes(page) || settings?.writable) ?
        btn('save', T('save'), 'check', 'primary') : ''));
    if (!confirm) updateSave();
  }
  function ask(callback, remove = false) {
    if (!remove && !dirty()) return callback();
    pending = callback;
    footer(remove ? 'delete' : 'discard');
    message(remove ? T('deleteAsk', { name: editing.name }) : T('discardAsk'), true);
    panel.querySelector('[data-act=stay]').focus();
  }
  function updateSave() {
    const b = panel.querySelector('[data-act=save]');
    if (b) b.disabled = !dirty();
  }
  function general() {
    return `<p>${T('generalHint')}</p>` +
      row(T('language'), select('lang', MITTLER_I18N.lang, ['ja', 'en'], v => v === 'ja' ? '日本語' : 'English')) +
      row(T('scale'), select('scale', String(S.pvScale), ['1', '0.5', '0.25'], v => ({ 1: '100%', 0.5: '50%', 0.25: '25%' })[v])) +
      row(T('bake'), check('bake', !MITTLER_CACHE.state().off)) +
      row(T('follow'), check('follow', MITTLER_FOLLOW.on)) +
      row(T('link'), check('link', S.linkOn)) +
      `<h4>${T('snap')}</h4>` + Object.entries(S.snap).filter(([k]) => ['on','clips','cuts','playhead','beats','edges'].includes(k))
        .map(([k, v]) => row(T('snap.' + k), check('snap.' + k, v))).join('');
  }
  function project() {
    const s = S.tl.settings || {};
    const engine = kind => {
      const k = kind + '_engine', keys = Object.keys(settings.engines.engines).filter(x => settings.engines.engines[x].kind === kind);
      if (s[k] && !keys.includes(s[k])) keys.push(s[k]);
      return row(T(k), select(k, s[k] || '', ['', ...keys]));
    };
    return `<p>${esc(S.file)} · ${T('projectHint')}</p>` + engine('image') + engine('video') +
      row(T('upscale'), select('upscale', s.master?.upscale || '', ['', 'anime', 'real', 'none'], k => k ? T('up.' + k) : T('default'))) +
      row(T('cacheGb'), input('frames_gb', s.cache?.frames_gb, 'type="number" step="any" min="0" placeholder="40"')) +
      `<h4>${T('instructionsTitle', { version: esc(settings.version) })}</h4>
       <p>${T('instructionsHint', { state: esc(settings.stateDir) })}</p>
       ${btn('instructions', T('instructions'), 'refresh-cw')}
       <div role="status" class="pf-message" id="pfInstructions"></div>`;
  }
  function pc() {
    return `<p>${T(settings.writable ? 'pcHint' : 'standalone')}</p>` +
      settings.fields.filter(f => group(f.key) === page).map(f => {
        const k = f.key;
        const field = f.choices ? select(k, f.value, f.choices) : f.type === 'boolean' ? check(k, f.value) :
          input(k, f.value, (f.type === 'number' ? 'type="number" step="any" min="0" ' : '') + `placeholder="${esc(T('default'))}"`);
        return row(T('field.' + k), field, 'mittler.' + k + (f.locked && settings.writable ? ' · ' + T('workspace') : ''));
      }).join('');
  }
  function route(c, custom) {
    const dest = c.destination || (c.kind === 'video' ? 'video_take' : c.kind);
    const tone = ['online', 'found', 'key'].includes(c.status) ? 'ok' : ['missing', 'offline', 'noEnv', 'noKey'].includes(c.status) ? 'warn' : c.status === 'agent' ? 'info' : '';
    const action = custom ? btn('edit-' + esc(c.id), T('edit')) : c.check === 'voicevox' ? btn('probe', T('probe')) :
      c.setting && settings ? btn('goto-' + c.setting, T('title')) : '';
    const title = !custom && ({ codex: 'Codex CLI', openai: 'OpenAI', nanobanana: 'Nano Banana' })[c.name];
    return `<div class="pf-route"><span>${icon(kinds[dest])}${esc(title || c.name)}</span><span class="pf-sub">${T('type.' + c.type)}</span>
      <span>${T(!custom && dest === 'image' ? 'frames' : 'dest.' + dest)}</span><span class="pf-state" data-tone="${tone}">${T('state.' + c.status)}</span>${action}</div>`;
  }
  function connections() {
    const cols = `<div class="pf-route pf-cols">${['source','method','destination','status'].map(k => `<span>${T(k)}</span>`).join('')}</div>`;
    return `<p>${T('statusHint')}</p><h4>${T('custom')}</h4>` +
      (catalog.items.length ? cols + catalog.items.map(c => route(c, true)).join('') : `<div class="pf-example">${T('empty')}</div>`) +
      `<h4>${T('builtin')}</h4>` + cols + catalog.sources.map(c => route(c, false)).join('') + `<p>${T('builtinHint')}</p>`;
  }
  function connector() {
    const c = editing;
    return `<p>${T('connectorHint')}</p>` + row(T('name'), input('name', c.name, 'required maxlength="60"')) +
      row(T('method'), select('type', c.type, catalog.types, v => T('type.' + v))) +
      row(T('endpoint'), input('endpoint', c.endpoint, 'required maxlength="1024"')) +
      row(T('credential'), input('credential', c.credential, 'maxlength="100" placeholder="SERVICE_API_KEY"'), T('optional')) +
      row(T('destination'), select('destination', c.destination, catalog.destinations, v => T('dest.' + v))) +
      `<label class="pf-stack">${T('instructions')}<textarea name="instructions" maxlength="6000" required placeholder="${esc(T('instructionExample'))}">${esc(c.instructions || '')}</textarea></label>` +
      row(T('enabled'), check('enabled', c.enabled !== false)) +
      `<div class="pf-example" id="pfExample"></div><div class="pf-actions">${c.id ? btn('delete', T('delete'), 'trash-2', 'pf-delete') : ''}${btn('back', T('back'))}</div>`;
  }
  function example() {
    const v = values();
    form.elements.endpoint.placeholder = T('endpoint.' + v.type);
    $('pfExample').textContent = T('ask.' + v.destination, { name: v.name.trim() || T('exampleName') });
  }
  function render(next, item) {
    page = next; editing = item; pending = null;
    const title = T(page === 'connector' ? editing.id ? 'editTitle' : 'add' : page);
    const error = page === 'connections' ? catalogError : ['general', 'connector'].includes(page) ? null : settingsError;
    panel.innerHTML = `<nav><h2 id="prefsTitle">${T('title')}</h2>${Object.entries(pages).map(([k, glyph]) =>
      (k === 'generation' ? '<hr>' : '') + btn('page-' + k, T(k), glyph)).join('')}</nav>
      <div class="pf-main"><div class="pf-head"><h3>${title}</h3>${page === 'connections' && catalog ?
        btn('refresh', T('refresh'), 'refresh-cw') + btn('add', T('add'), 'badge-plus', 'primary') : ''}</div>
      ${error ? `<p role="alert">${esc(error)}</p>${btn('retry', T('retry'), 'refresh-cw', 'primary')}` :
        `<form autocomplete="off">${({ connections, connector, general, project, generation: pc, render: pc, master: pc })[page]()}</form>`}</div><footer></footer>`;
    panel.querySelector('[data-act=page-' + (page === 'connector' ? 'connections' : page) + ']').setAttribute('aria-current', 'true');
    form = panel.querySelector('form');
    if (!form) { initial = null; footer(); panel.querySelector('[data-act=retry]').focus(); return; }
    form.onsubmit = e => { e.preventDefault(); if (dirty()) action('save'); };
    if (settings?.fields) for (const f of settings.fields) if (form.elements[f.key]) form.elements[f.key].disabled = f.locked;
    if (page === 'general' && MITTLER_CACHE.state().bake?.off) form.elements.bake.disabled = true;
    if (page === 'connector') example();
    initial = values(); footer();
    if (page === 'connector') form.elements.namedItem('name').focus();
    else panel.querySelector('[aria-current]').focus();
  }
  function applyGeneral(v, changed) {
    if (changed.scale) setPvScale(+v.scale);
    if ('bake' in changed) MITTLER_CACHE.setOff(!v.bake);
    if ('follow' in changed) MITTLER_FOLLOW.set(v.follow);
    if ('link' in changed) MITTLER_CUT.setLinkOn(v.link);
    for (const [k, x] of Object.entries(changed)) if (k.startsWith('snap.')) S.snap[k.slice(5)] = x;
    saveSnap();
    if (changed.lang) MITTLER_I18N.set(v.lang);
  }
  function applyProject(changed) {
    if (S.exportLocked) throw new Error($t('ex.locked'));
    change(() => {
      const s = S.tl.settings ||= {};
      for (const [k, v] of Object.entries(changed)) {
        const group = k === 'upscale' ? 'master' : k === 'frames_gb' ? 'cache' : '';
        const target = group ? s[group] ||= {} : s;
        if (v === '') delete target[k]; else target[k] = k === 'frames_gb' ? Number(v) : v;
        if (group && !Object.keys(target).length) delete s[group];
      }
    });
  }
  async function save(remove = false) {
    if (!remove && !form.reportValidity()) return;
    const v = values(), changes = Object.fromEntries(Object.entries(v).filter(([k, x]) => initial[k] !== x));
    if (page === 'connector') {
      const j = await request('connectors', { action: remove ? 'delete' : 'save', connector: v, id: editing.id, revision: catalog.revision });
      Object.assign(catalog, j);
      render('connections');
      return message(T(remove ? 'removed' : 'saved'));
    }
    if (page === 'general') applyGeneral(v, changes);
    else if (page === 'project') applyProject(changes);
    else {
      for (const f of settings.fields) if (f.key in changes) {
        const x = changes[f.key];
        changes[f.key] = x === '' ? null : f.type === 'number' ? Number(x) : x;
      }
      settings = await request('preferences', { changes });
      render(page);
      return message(T('reload'));
    }
    render(page);
    message(T('saved'));
  }
  async function refresh(probe) {
    catalog = await request('connectors', { action: 'status', probe });
    render('connections');
    if (probe) message(T('state.' + catalog.sources.find(c => c.check === probe).status));
  }
  async function action(a) {
    if (busy) return;
    if (a === 'retry') return load(page);
    if (a === 'backup') {
      const box = panel.querySelector('textarea');
      box.value = JSON.stringify(S.tl, null, 1);
      box.hidden = false; box.focus(); box.select();
      return;
    }
    busy = true;
    panel.setAttribute('aria-busy', 'true');
    try {
      if (a === 'yes' && pending) {
        const fn = pending; pending = null; footer(); await fn();
      } else if (a === 'stay') { pending = null; footer(); }
      else if (a === 'close') ask(() => panel.close());
      else if (a === 'back') ask(() => render('connections'));
      else if (a === 'instructions') {
        const notice = $('pfInstructions');
        notice.classList.remove('bad');
        notice.textContent = T('loading');
        try {
          const r = await request('project/instructions', {});
          notice.textContent = r.updated.length ?
            T('instructionsDone', { files: r.updated.join(', ') }) + (r.backup ? ' ' + T('instructionsBackup', { path: r.backup }) : '') :
            T('instructionsCurrent', { version: r.version });
        } catch (e) { notice.classList.add('bad'); notice.textContent = e.message; }
        notice.scrollIntoView({ block: 'nearest' });
      }
      else if (a === 'save') await save();
      else if (a === 'add') render('connector', { type: 'web', destination: 'music' });
      else if (a === 'delete') ask(() => save(true), true);
      else if (a === 'refresh' || a === 'probe') { message(T('loading')); await refresh(a === 'probe' ? 'voicevox' : ''); }
      else if (a.startsWith('edit-')) render('connector', catalog.items.find(c => c.id === a.slice(5)));
      else if (a.startsWith('page-')) ask(() => render(a.slice(5)));
      else if (a.startsWith('goto-')) {
        const key = a.slice(5); render(group(key)); form.elements[key].scrollIntoView({ block: 'center' }); form.elements[key].focus();
      }
    } catch (e) { message(e.message, true); }
    finally { busy = false; panel.removeAttribute('aria-busy'); }
  }
  async function load(next) {
    form = initial = pending = null;
    const seq = ++serial;
    panel.innerHTML = `<div class="pf-main pf-recovery"><h2 id="prefsTitle">${T('title')}</h2>
      <p role="status">${T('loading')}</p>${btn('close', T('close'))}</div>`;
    if (!panel.open) panel.showModal();
    const [pc, sources] = await Promise.allSettled([request('preferences'), request('connectors', { action: 'status' })]);
    if (seq !== serial || !panel.open) return;
    settings = pc.value; catalog = sources.value;
    settingsError = pc.reason?.message; catalogError = sources.reason?.message;
    if (settings || catalog) return render(next);

    // 拡張ホストの再起動などでサーバーが終了しても、未保存のタイムラインを取り出せるようにする。
    page = next;
    const unsaved = S.saveTimer || S.saving || S.lastSaved !== JSON.stringify(S.tl);
    panel.innerHTML = `<div class="pf-main pf-recovery"><h2 id="prefsTitle">${T('title')}</h2>
      <h3 role="alert">${esc(settingsError)}</h3><p>${T(unsaved ? 'keepOpen' : 'reopen')}</p>
      <div class="pf-actions">${btn('retry', T('retry'), 'refresh-cw', 'primary')}
      ${unsaved ? btn('backup', T('backup')) : ''}${btn('close', T('close'))}</div>
      <textarea hidden readonly aria-label="${esc(T('backup'))}"></textarea></div>`;
    panel.querySelector('[data-act=retry]').focus();
  }
  function open() {
    if (panel.open || !S.tl) return;
    if (S.playing) setPlaying(false);
    return load('connections');
  }
  panel.addEventListener('cancel', e => { e.preventDefault(); action('close'); });
  panel.addEventListener('keydown', e => {
    e.stopPropagation();
    if (e.key === 'Escape') { e.preventDefault(); action(pending ? 'stay' : 'close'); }
    if ((e.ctrlKey || e.metaKey) && e.key === 's') { e.preventDefault(); if (dirty()) action('save'); }
  });
  panel.addEventListener('click', e => { const a = e.target.closest('[data-act]')?.dataset.act; if (a) action(a); });
  panel.addEventListener('input', () => {
    if (pending) { pending = null; footer(); }
    if (page === 'connector') example();
    updateSave();
  });
  $('prefsBtn').onclick = open;
  window.MITTLER_PREFERENCES = { open };
})();
