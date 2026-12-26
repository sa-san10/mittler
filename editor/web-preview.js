'use strict';
(() => {
  const dlg = $('webDialog'), url = $('webURL'), qr = $('webQR'), copy = $('webCopy'), stop = $('webStop');
  let running = false, confirming = false;
  async function request(action) {
    const response = await api('/api/web-preview', { method: 'POST', body: JSON.stringify({ action }) });
    const data = await response.json();
    if (!data.ok) throw Error('web-preview');
    return data;
  }
  function display(data) {
    running = !!data.current;
    $('webBtn').setAttribute('aria-pressed', String(running));
    url.hidden = copy.hidden = stop.hidden = !running;
    url.value = data.url || '';
    qr.hidden = !running || data.localOnly;
    if (!qr.hidden) previewQR(url.value, qr);
    $('webCount').textContent = $t('web.count', { n: data.count });
    $('webMessage').textContent = !running ? $t('web.ended') : data.localOnly ? $t('web.local') : $t('web.share');
  }
  $('webBtn').onclick = async () => {
    confirming = false;
    dlg.showModal();
    $('webMessage').textContent = $t('web.busy');
    $('webCount').textContent = '';
    url.hidden = qr.hidden = copy.hidden = stop.hidden = true;
    copy.textContent = $t('web.copy');
    try { display(await request('start')); } catch { $('webMessage').textContent = $t('web.fail'); }
  };
  dlg.addEventListener('keydown', e => e.stopPropagation());
  $('webClose').onclick = () => dlg.close();
  copy.onclick = async () => {
    url.select();
    try { await navigator.clipboard.writeText(url.value); }
    catch { if (!document.execCommand('copy')) return; }
    copy.textContent = $t('web.copied');
  };
  stop.onclick = async () => {
    if (!confirming) {
      confirming = true;
      $('webMessage').textContent = $t('web.confirm');
      url.hidden = qr.hidden = copy.hidden = true;
      $('webClose').focus();
      return;
    }
    confirming = false;
    try { display(await request('stop')); } catch { $('webMessage').textContent = $t('web.fail'); }
  };
  setInterval(async () => {
    if (!running || !dlg.open || confirming) return;
    try { display(await request('list')); } catch { $('webMessage').textContent = $t('web.fail'); }
  }, 3000);
})();
