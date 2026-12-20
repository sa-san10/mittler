"""Settings and AI handoff on a disposable project. No external generation.
  python -X utf8 tools/smoke_connectors.py --render-python <python> [--shots <folder>]
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright
import smoke_api as sa


def test_preferences():
    # Exercise the VS Code bridge without changing this PC's actual configuration.
    script = """
    const assert = require('node:assert/strict'), p = require('./server/preferences');
    const values = { 'bake.jobs': 0 }, old = { 'render.python': 'legacy' };
    let accept = false;
    const vscode = {
      workspace: { getConfiguration: section => ({
        inspect: k => ({ globalValue: (section === 'mittler' ? values : old)[k],
          workspaceValue: k === 'master.scale' ? 2 : undefined }),
        update: async (k, value, target) => {
          assert.equal(target, 1);
          if (value === 'fail') throw Error('test');
          values[k] = value;
        }
      }) },
      window: { showWarningMessage: async (text, options, ok) => accept ? ok : undefined },
      ConfigurationTarget: { Global: 1 },
    };
    (async () => {
      const preferences = p.bridge(vscode, k => k), opts = { preferences };
      assert.equal(p.list(opts).find(f => f.key === 'render.python').value, 'legacy');
      assert.equal(p.list(opts).find(f => f.key === 'bake.jobs').value, 0);
      for (const bad of [{'master.scale': 3}, {'bake.jobs': -1}, {'image.engine': 'bad'}, {'other': 'bad'}])
        assert.equal(p.validate(opts, bad), false);
      const changes = {'bake.jobs': 2, 'image.engine': 'openai'};
      assert(p.validate(opts, changes));
      assert.equal(await preferences.save(changes), false);
      assert.equal(values['bake.jobs'], 0);
      accept = true;
      await preferences.save(changes);
      assert.deepEqual(values, changes);
      await assert.rejects(preferences.save({'bake.jobs': 4, 'codex.path': 'fail'}));
      assert.equal(values['bake.jobs'], 2);
      await preferences.save({'image.engine': null});
      assert.equal(values['image.engine'], undefined);
    })().catch(e => { console.error(e); process.exitCode = 1; });
    """
    subprocess.run(sa.node_cmd() + ['-e', script], cwd=sa.ROOT, check=True)
    sa.check(True, 'VS Code の設定を模擬して保存・キャンセル・入力検査・失敗時の復元を確認')


def main():
    test_preferences()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        os.environ['MITTLER_PREFERENCES_DIR'] = str(work / 'preferences')
        proj = work / 'sample'
        f = sa.make_project(proj)
        server = sa.Server(f, work / 'server.log', 'http://127.0.0.1:9')
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                page = browser.new_page(viewport={'width': 1250, 'height': 800})
                page.set_default_timeout(10000)
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                page.goto(server.url)
                page.wait_for_function(sa.READY, timeout=120000)
                check = sa.check
                ev = page.evaluate
                click = lambda a: page.click(f'#prefs [data-act="{a}"]')
                field = lambda k: page.locator(f'#prefs [name="{k}"]')
                post = lambda q: page.request.post(server.base + '/api/connectors', data=q,
                                                   headers={'X-Mittler-Token': server.token}).json()

                def shot(name):
                    if sa.opt('--shots'):
                        page.screenshot(path=str(Path(sa.opt('--shots')) / (name + '.png')))

                check(page.request.get(server.base + '/api/connectors').status == 403, '接続設定の読み込みにはトークンが必要')
                # 拡張ホストの終了と同じ通信エラー。片方だけ失敗してもほかの項目を使える。
                def offline(route):
                    route.abort('connectionrefused')

                prefs, connectors = '**/api/preferences', '**/api/connectors'
                page.route(connectors, offline)
                page.click('#prefsBtn')
                page.wait_for_selector('#prefs [data-act="retry"]')
                click('page-project')
                check(field('image_engine').is_visible(), '接続先が読めなくても作品設定を開ける')
                click('page-connections')
                page.route(prefs, offline)
                click('retry')
                page.wait_for_selector('#prefs .pf-recovery [role="alert"]')
                check('未保存の変更はありません' in page.inner_text('#prefs') and 'Failed to fetch' not in page.inner_text('#prefs'),
                      '切断時に再試行と開き直しを案内する')
                click('close')
                before = ev('() => S.tl.name')
                ev("() => { S.tl.name = 'unsaved-draft'; }")
                page.click('#prefsBtn')
                click('backup')
                check(ev("""() => {
                    const box = document.querySelector('#prefs textarea');
                    return box.selectionStart === 0 && box.selectionEnd === box.value.length &&
                      JSON.parse(box.value).name === 'unsaved-draft' && S.lastSaved !== JSON.stringify(S.tl);
                }""") and 'unsaved-draft' not in f.read_text(encoding='utf8'), '未保存のタイムラインを保存扱いにせずに取り出せる')
                page.evaluate('name => { S.tl.name = name; }', before)
                page.unroute(connectors, offline)
                click('retry')
                click('page-render')
                check(page.locator('#prefs [data-act="retry"]').is_visible(), 'PC 設定だけ読めない場合も再試行できる')
                page.unroute(prefs, offline)
                click('retry')
                field('render.python').wait_for()
                check(field('render.python').is_visible(), '通信が戻れば再試行で同じ項目に復帰する')
                click('close')
                page.click('#prefsBtn')
                page.wait_for_selector('#prefs [data-act="add"]')
                shot('connections')
                check(page.locator('.pf-state').count() >= 9, '組み込みエンジン一覧')
                click('probe')
                # 既に警告がある PC でも、接続確認が終わってから次のページを開く。
                page.wait_for_selector('#prefs:not([aria-busy]) .pf-state[data-tone="warn"]')
                click('page-general')
                field('scale').select_option('0.25')
                field('follow').uncheck()
                click('save')
                check(ev('() => S.pvScale === 0.25 && !MITTLER_FOLLOW.on'), '編集画面の設定')
                click('page-project')
                field('image_engine').select_option('nanobanana')
                # 指示書の更新は設定の保存とは独立。旧版から移行し、追記と原本を残す。
                original = ('# 既存の作品（Mittler の作品）\n\nMittler の作品フォルダです（2025-02-01 作成）。\n'
                            '## 正本と中身\n## この作品での操作\n独自の決まり\n'
                            '- 指示がなければ、人の変更と AI の変更を分けて作業ごとにコミットします。プッシュは依頼時だけです。\n'
                            '## 作品メモ\n末尾の追記\n')
                agents = proj / 'AGENTS.md'
                agents.write_bytes(original.encode())
                guide = proj / '.mittler/guide.md'
                guide.write_bytes(b'old guide')
                initial = f.read_bytes()
                assert page.request.post(server.base + '/api/project/instructions', data={}).status == 403
                click('instructions')
                page.wait_for_function("() => document.querySelector('#pfInstructions').textContent.includes('バックアップ')")
                shot('instructions')
                updated = agents.read_text(encoding='utf8')
                check(all(s in updated for s in ['既存の作品', '2025-02-01', '末尾の追記', '独自の決まり', '共通プロンプト', f.name])
                      and '{{' not in updated and updated.count('## この作品での操作') == 1, '作品名と作成日と追記を残して指示書を更新')
                check('@AGENTS.md' in (proj / 'CLAUDE.md').read_text(encoding='utf8') and '共通プロンプト' in guide.read_text(encoding='utf8'),
                      'Claude の入口と AI ガイドを更新')
                backups = list((proj / '.mittler').glob('instructions-*'))
                check(len(backups) == 1 and (backups[0]/'AGENTS.md').read_bytes() == original.encode()
                      and (backups[0]/'guide.md').read_bytes() == b'old guide', '元のファイルのバックアップ')
                click('instructions')
                page.wait_for_function("() => document.querySelector('#pfInstructions').textContent.includes('すでに')")
                check(f.read_bytes() == initial and field('image_engine').input_value() == 'nanobanana'
                      and list((proj / '.mittler').glob('instructions-*')) == backups, '再実行は変更なし・設定編集中の値とタイムラインを維持')
                field('frames_gb').fill('12')
                click('save')
                page.wait_for_function("() => !S.saveTimer && !S.saving && S.tl.settings?.image_engine === 'nanobanana'")
                check(json.loads(f.read_text(encoding='utf8'))['settings']['cache']['frames_gb'] == 12, '作品設定を通常の保存経路で反映')
                keys = []
                for name in ('generation', 'master', 'render'):
                    click('page-' + name)
                    keys += ev("() => [...document.querySelectorAll('#prefs [name]')].map(x=>x.name)")
                    check(ev("() => !document.querySelector('#prefs form :enabled')"), '単体起動の引数は表示のみ ' + name)
                check(len(set(keys)) == 26, '言語を除く全 PC 設定')
                click('page-connections')
                click('add')
                field('name').fill('試しの音楽')
                field('type').select_option('mcp')
                field('endpoint').fill('demo.create')
                field('instructions').fill('曲を作り、WAV を取得する。')
                shot('add')
                click('save')
                page.wait_for_selector('#prefs [data-act^="edit-"]')
                page.wait_for_function("() => document.querySelector('#prefs .pf-message').textContent.includes('保存')")
                check('prefs.' not in page.inner_text('#prefs'), '保存直後の状態の翻訳')
                page.keyboard.press('Escape')
                page.wait_for_selector('#prefs', state='hidden')
                page.reload()
                page.wait_for_function(sa.READY, timeout=120000)
                ev("() => MITTLER_I18N.set('en')")
                page.set_viewport_size({'width': 800, 'height': 650})
                page.click('#prefsBtn')
                page.wait_for_selector('#prefs [data-act^="edit-"]')
                shot('compact')
                check(ev("() => document.querySelector('#prefs .pf-main').scrollWidth <= document.querySelector('#prefs .pf-main').clientWidth"), '狭い画面で横にはみ出さない')
                check('試しの音楽' in page.inner_text('#prefs') and 'Custom connectors' in page.inner_text('#prefs'), '再読込後も使える・英語')
                page.keyboard.press('Escape')
                j = json.loads(subprocess.check_output([sys.executable, '-X', 'utf8', '.mittler/api.py', '.', 'connectors', '--json'], cwd=proj))
                check(j.get('items', [{}])[0].get('name') == '試しの音楽' and 'instructions' not in str(j), 'AI の一覧は概要だけ')
                catalog = post({'action': 'status'})
                cfg = catalog['items'][0]
                rev = catalog['revision']
                check(not post(dict(action='save', revision=rev, connector=cfg))['ok'], '名前の重複を拒否')
                check(not post(dict(action='delete', revision='', id=cfg['id']))['ok'], '古い画面の削除を拒否')
                check(not post(dict(action='save', revision=rev, connector=dict(cfg, name='bad', type='api', endpoint='https://example.org/?token=bad')))['ok'], '認証付き URL を拒否')
                for dest in catalog['destinations']:
                    if dest != 'music':
                        cfg = dict(cfg, name='sample ' + dest, destination=dest)
                        rev = post(dict(action='save', revision=rev, connector=cfg))['revision']
                    opts = ['--clip', 'tts_1'] if dest == 'tts' else ['--clip', 'plan_1'] if dest in ('start_frame', 'end_frame', 'video_take') else []
                    if dest == 'video_take':
                        # 直前の 2 回の取り込みで開始・終了の絵が両方入った。生成前に AI にだけ通知する。
                        page.wait_for_function("() => OPS.planErrors(S.tl, $t).length === 1")
                        page.wait_for_timeout(1000)
                        issue = sa.api(proj, 'state')['state']['plan_errors'][0]
                        check(issue['clip'] == 'plan_1' and 'docs/AI/動画化.md' in issue['error'], '両方を配置した時点で担当の AI に知らせる')
                        hook = subprocess.check_output([sys.executable, '-X', 'utf8', '.mittler/hook.py', f.name], cwd=proj)
                        check(issue['error'] in hook.decode('utf8'), 'フックがルールの読み直しを伝える')
                        for args in [('video', 'plan_1', '--dry'), ('video', 'plan_1', '--draft', '--dry'),
                                     ('plan-resolve', 'plan_1', 'video'), ('connector', cfg['name'], *opts)]:
                            failed = sa.api(proj, *args)
                            check(failed['_code'] == 1 and 'docs/AI/動画化.md' in str(failed) and 'plan_1' in str(failed),
                                  '両端の絵があると AI の依頼を止める ' + str(args))
                        assert not list((proj / 'work/jobs').glob('job_*.json'))
                        plan = next(c for _, c in clips if c['id'] == 'plan_1')
                        plan['start_frame']['src'] = None
                        f.write_text(json.dumps(tl), encoding='utf8')
                        page.wait_for_function("() => OPS.planErrors(S.tl, $t).length === 0")
                        page.wait_for_timeout(1000)
                        check('plan_errors' not in sa.api(proj, 'state')['state'], '終了の絵だけに戻したらエラーを消す')
                    task = sa.api(proj, 'connector', cfg['name'], '--prompt', 'sample', '--at', 2, *opts)
                    assert task.get('ok') and task['connector']['instructions'] == cfg['instructions'], task
                    source = {'png': 'frames/plan_1_start_t1.png', 'mp4': 'videos/withsound.mp4', 'wav': 'voice/tts_3_t1.wav'}[task['extensions'][0]]
                    original = proj / 'assets' / source
                    result = proj / task['outputDir'] / ('result' + original.suffix)
                    receive = lambda: sa.api(proj, 'connector-receive', task['id'], '--src', result.name)
                    if dest == 'music':
                        check(not post(dict(action='receive', id=task['id'], src='../result.wav'))['ok'], '受け取り用フォルダの外を拒否')
                        shutil.copy(proj / 'assets/frames/plan_1_start_t1.png', result)
                        check(not receive()['ok'], '音声に偽装した絵を拒否')
                    shutil.copy(original, result)
                    got = receive()
                    assert got.get('ok'), got
                    check((proj / got['src']).read_bytes() == original.read_bytes(), '新しい素材にコピー ' + dest)
                    tl = json.loads(f.read_text(encoding='utf8'))
                    clips = [(tr, c) for tr in tl['tracks'] for c in tr['clips']]
                    if dest in ('music', 'sfx'):
                        tr, c = next((tr, c) for tr, c in clips if c.get('src') == got['src'])
                        check(tr['role'] == ('bgm' if dest == 'music' else 'sfx') and c['start'] == 2 and c['dur'] == 1, '音の配置 ' + dest)
                    elif opts:
                        c = next(c for tr, c in clips if c['id'] == opts[-1])
                        field = c if dest == 'tts' else c['video' if dest == 'video_take' else dest]
                        check(field['activeTake'] == got['take'] and field['takes'][-1]['src'] == got['src'], 'テイクを選択 ' + dest)
                    check(receive().get('duplicate') and tl == json.loads(f.read_text(encoding='utf8')), '二重取り込みなし ' + dest)
                check('demo.create' not in str(tl) and cfg['instructions'] not in str(tl), '接続データを作品に書かない')
                stale = sa.api(proj, 'connector', 'sample tts', '--clip', 'tts_1')
                shutil.copy(proj / 'assets/voice/tts_3_t1.wav', proj / stale['outputDir'] / 'result.wav')
                next(c for _, c in clips if c['id'] == 'tts_1')['text'] = '新しい文'
                f.write_text(json.dumps(tl), encoding='utf8')
                refused = sa.api(proj, 'connector-receive', stale['id'], '--src', 'result.wav')
                check(not refused.get('ok') and json.loads(f.read_text(encoding='utf8')) == tl, '生成中に変わったセリフを保護')
                disabled = post(dict(action='save', id=catalog['items'][0]['id'], revision=rev, connector=dict(catalog['items'][0], enabled=False)))
                check(disabled['ok'] and not sa.api(proj, 'connector', '試しの音楽')['ok'], '無効化した接続を呼べない')
                removed = post(dict(action='delete', id=catalog['items'][0]['id'], revision=disabled['revision']))
                check(removed['ok'] and not any(c['name'] == '試しの音楽' for c in removed['items']), '登録を削除')
                check(not errors, 'ページエラーなし ' + str(errors[:2]))
                browser.close()
        finally:
            server.quit()
    if sa.fails:
        raise SystemExit(1)
    print('ALL OK')


if __name__ == '__main__':
    main()
