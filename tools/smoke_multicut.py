"""Two independent editors and a repeated, frame-accurate setlist. Temporary project only."""
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright
from smoke_api import READY, ROOT, Server


def run(*args, fail=False):
    r = subprocess.run([sys.executable, '-X', 'utf8', *args], capture_output=True, text=True,
                       encoding='utf-8', timeout=120)
    assert bool(r.returncode) == fail, (args, r.stdout[-600:], r.stderr[-1200:])
    return (r.stderr + r.stdout) if fail else r.stdout


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding='utf-8')


def scene(path, color, frames, freq):
    tl = json.loads((ROOT / 'templates/project/project.cut.json').read_text(encoding='utf-8'))
    tl.update(name=color, width=160, height=90, fps=30, duration=frames/30)
    Image.new('RGB', (160, 90), color).save(path.parent / (color + '.png'))
    video = next(t for t in tl['tracks'] if t['kind'] == 'video')
    video['clips'] = [dict(id='shared_id', type='image', start=0, dur=frames/30, src=color+'.png')]
    tl['meta'][0]['items'] = [dict(label='1', start=0, end=frames/30)]
    if freq:
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'sine=f={freq}:d=1',
                        str(path.parent / 'tone.wav')], check=True)
        tr = next(t for t in tl['tracks'] if t['kind'] == 'audio')
        tr['clips'] = [dict(id='tone', type='audio', src='tone.wav', start=0, dur=frames/30, gain=0)]
    write(path, tl)


def setlist_button(page, d, a, b):
    page.click('#setlistBtn')
    page.wait_for_function("() => document.querySelector('#exportPanel').textContent.includes('*.setlist.json')")
    page.click('#exportPanel [data-x=close]')
    write(d/'test.setlist.json', {'items': [b.name]})
    write(d/'本番.setlist.json', {'items': [a.name, b.name, a.name]})
    page.click('#setlistBtn')
    page.select_option('#xSetlist', '本番.setlist.json')
    assert page.input_value('#xName') == '本番'
    page.click('#exportPanel .xadv summary')
    page.fill('#xJobs', '1')
    page.fill('#xName', '../outside')
    page.click('[data-x=sstart]')
    page.wait_for_selector('#xProgramError')
    page.fill('#xName', '本番')
    page.click('[data-x=sstart]')
    page.wait_for_selector('#exportPanel [data-x=again]', timeout=90000)
    assert page.locator('#exportPanel .xpath').count(), page.inner_text('#exportPanel')
    assert page.inner_text('#exportPanel .xpath') == 'output/本番.mp4'
    out = d/'output/本番.mp4'
    frames = subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                                      '-show_entries', 'stream=nb_frames', '-of', 'csv=p=0', str(out)])
    assert int(frames) == 27
    page.click('[data-x=again]')
    page.wait_for_selector('#xSetlist')
    assert page.input_value('#xName') == '本番_2'
    page.fill('#xName', '本番')
    page.click('[data-x=sstart]')
    page.wait_for_selector('#xProgramError')
    page.fill('#xName', '本番_2')
    page.click('[data-x=sstart]')
    page.wait_for_function("async () => (await (await fetch('/api/export')).json()).scene === 1")
    page.click('#exportPanel [data-x=cancel]')
    page.wait_for_selector('#exportPanel [data-x=again]', timeout=30000)
    assert page.evaluate("async () => (await (await fetch('/api/export')).json()).state") == 'cancelled'
    assert not (d/'output/本番_2.mp4').exists() and not list(d.rglob('*.cancel'))
    page.click('#exportPanel [data-x=close]')
    print('OK setlist button, selection, repeated scenes, output protection and cancellation', flush=True)


def tabs(d, a, b):
    api = d / '.mittler/api.py'

    def call(tl, *args):
        return json.loads(run(api, tl, *args, '--json'))

    # 作品内の保存先に全タブの中間画像が入る場合も、素材の変更と区別する。
    env = {'MITTLER_CACHE_DIR': str(d/'scratch')}
    first = Server(a, d/'a.log', '', render_python=sys.executable, env_overrides=env)
    try:
        assert call(d, 'status')['timeline'] == a.name
        scene(b, 'blue', 13, 0)
        second = Server(b, d/'b.log', '', render_python=sys.executable, env_overrides=env)
        try:
            assert '複数' in run(api, d, 'status', fail=True)
            assert call(a, 'status')['server'] != call(b, 'status')['server']
            with sync_playwright() as pl, concurrent.futures.ThreadPoolExecutor(2) as pool:
                browser = pl.chromium.launch()
                pages = [browser.new_page() for _ in (a, b)]
                for page, server in zip(pages, [first, second]):
                    page.goto(server.url)
                    page.wait_for_function(READY)
                    page.evaluate('MITTLER_FOLLOW.set(false)')
                # 別のタブからも作品共通の指示書を更新。片方のタイムラインに案内先を切り替えない。
                def update_instructions(page):
                    return page.evaluate("async () => (await api('/api/project/instructions', {method:'POST'})).json()")
                originals = [t.read_bytes() for t in (a, b)]
                assert update_instructions(pages[1])['updated'] == ['AGENTS.md', 'CLAUDE.md']
                assert a.name in (d/'AGENTS.md').read_text(encoding='utf8')
                assert update_instructions(pages[0])['updated'] == []
                assert originals == [t.read_bytes() for t in (a, b)]
                for cmds in [[(a, 'cut-rename', '1', '101'), (b, 'cut-rename', '1', '202')],
                             [(a, 'ui', 'seek', '0.1'), (b, 'ui', 'seek', '0.3')]]:
                    results = list(pool.map(lambda args: call(*args), cmds))
                    assert all(r['ok'] for r in results), results
                for page, label in zip(pages, ['101', '202']):
                    page.wait_for_function('s => MITTLER_EDITOR.tl.meta[0].items[0].label === s', arg=label)
                pages[0].wait_for_timeout(1300)
                states = [call(t, 'state') for t in (a, b)]
                assert states[0]['state_file'] != states[1]['state_file']
                for st, tl, expected in zip(states, (a, b), (0.1, 0.3)):
                    assert Path(st['state']['timeline_file']) == tl
                    assert abs(st['state']['time']['t']-expected) < 0.01, st
                hook = d / '.mittler/hook.py'
                assert '複数' in run(hook)
                assert b.name in run(hook, b)
                jobs = d / 'work/jobs'
                jobs.mkdir(exist_ok=True, parents=True)
                write(jobs/'job_demo.json', dict(id='job_demo', clip='shared_id', timeline=b.name, state='failed'))
                assert call(a, 'status')['jobs'] == 0 and call(b, 'status')['jobs'] == 1
                assert run(api, a, 'job-cancel', 'job_demo', fail=True)
                # 他のタブだけが使う画像と書き出しの中間画像で、手前の DOM は作り直さない。
                front, back = pages
                front.evaluate("""() => {
                    window.savedLane = document.querySelector('#laneList .clip');
                    window.changeLog = [];
                    const prev = window.MITTLER_ON_CHANGE;
                    window.MITTLER_ON_CHANGE = kinds => { changeLog.push(...kinds); prev(kinds); };
                }""")
                before = back.evaluate('S.assetVer')
                Image.new('RGB', (160, 90), 'blue').save(d/'blue.png', compress_level=0)
                back.wait_for_function('v => S.assetVer > v', arg=before)
                front.wait_for_function("() => changeLog.includes('asset')")
                assert front.evaluate("savedLane.isConnected && !changeLog.includes('media')")
                front.evaluate('changeLog.length = 0')
                result = call(b, 'export', '--name', 'background', '--jobs', '1', '--wait')
                assert result['ok'] and list((d/'scratch').rglob('*.png'))
                # API 完了後、裏の画面が次のポーリングで完了を反映してから操作する。
                back.wait_for_selector('#exportBtn:not(.busy)', state='attached')
                setlist_button(back, d, a, b)
                front.wait_for_timeout(500)
                assert front.evaluate('savedLane.isConnected')
                assert not set(front.evaluate('changeLog')) & {'timeline', 'media', 'proxy', 'proxy-dirty', 'asset', 'effect'}
                # 担当の素材が実際に変わったときは読み直す。
                Image.new('RGB', (160, 90), 'red').save(d/'red.png', compress_level=0)
                front.wait_for_function("() => !savedLane.isConnected && changeLog.includes('media')")
                print('OK background exports leave the other timeline intact, real media edits refresh', flush=True)
                browser.close()
                # 同名出力で互いの完成品・停止ファイル・キャッシュに干渉しない。
                def export(t):
                    return call(t, 'export', '--name', 'same', '--jobs', '1', '--no-proxy', '--wait')['result']
                one, two = pool.map(export, (a, b))
                assert one['path'] != two['path'] and one['sha256'] != two['sha256']
                assert all((d / r['path']).is_file() for r in (one, two))
                cached = call(b, 'frame-cache')['frames']
                assert cached > 0 and call(a, 'frame-cache', 'clear')['frames'] > 0
                assert call(b, 'frame-cache')['frames'] == cached and call(a, 'frame-cache')['frames'] == 0

        finally:
            second.quit()
        assert call(a, 'status')['timeline'] == a.name
        assert call(b, 'state')['state']['open'] is False
        assert run(api, b, 'status', fail=True)
    finally:
        first.quit()
    print('OK independent edits, playheads, jobs, hooks and close', flush=True)


def program(d, a, b):
    f = d / '番組.setlist.json'
    out = d / 'output/番組.mp4'
    cmd = (d / '.mittler/engine.py', 'setlist', f)
    for bad in [[], [{'cut': '../other.cut.json'}], ['missing.cut.json'], [a.name, 'bad.cut.json']]:
        write(d/'bad.cut.json', dict(format='mittler/py1', width=160, height=90, fps=25, duration=1, tracks=[]))
        write(f, {'items': bad})
        run(*cmd, '--check', fail=True)
    write(f, {'items': [{'cut': a.name}, {'cut': b.name}, {'cut': a.name}]})
    assert json.loads(run(*cmd, '--check'))['frames'] == 27 and not out.exists()
    originals = [t.read_bytes() for t in (a, b)]
    log = run(*cmd, '--jobs', '2')
    assert log.count('SCENE ') == 2 and [t.read_bytes() for t in (a, b)] == originals
    assert '--force' in run(*cmd, fail=True)
    ff = ['ffmpeg', '-v', 'error', '-i', str(out)]
    rgb = subprocess.check_output(ff + ['-an', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'])
    frames = np.frombuffer(rgb, dtype=np.uint8).reshape((-1, 90, 160, 3))
    assert frames[:, 45, 80].argmax(axis=1).tolist() == [0]*7+[2]*13+[0]*7
    pcm = subprocess.check_output(ff + ['-vn', '-ac', '1', '-ar', '48000', '-f', 's16le', '-'])
    samples = np.frombuffer(pcm, dtype='<i2').astype(float)
    assert abs(len(samples)-27*1600) < 1024
    for i in range(27):
        peak = abs(samples[i*1600+400:i*1600+1200]).max()
        assert peak < 50 if 7 <= i < 20 else peak > 500, (i, peak)
    # 1コマのジングルと B フレームを使うシーンを交互に連結する。
    for tl, n in ((a, 1), (b, 14)):
        data = json.loads(tl.read_text(encoding='utf-8'))
        data.update(fps=29.97, duration=n/29.97)
        write(tl, data)
    write(f, {'items': [a.name, b.name, a.name, b.name, a.name]})
    run(*cmd, '--jobs', '3', '--force')
    probe = subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                                     '-show_entries', 'frame=pts_time', '-of', 'json', str(out)])
    pts = [float(frame['pts_time']) for frame in json.loads(probe)['frames']]
    assert len(pts) == 31 and all(abs(t-i/29.97) < .001 for i, t in enumerate(pts)), pts
    assert not list(out.parent.glob('mittler_program_*'))
    print('OK setlist, 2 renders, 27 frames, tone/silence/tone, 31 frames at 29.97, invalid inputs, no overwrite')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='mittler_multicut_') as tmp:
        os.environ.update(TMP=tmp, TEMP=tmp, MITTLER_NO_REVEAL='1')
        project = Path(tmp) / 'test'
        project.mkdir()
        first, second = project/'ジングル.cut.json', project/'talk.cut.json'
        scene(first, 'red', 7, 440)
        tabs(project, first, second)
        program(project, first, second)
