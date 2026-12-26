"""Mobile preview, temporary projects and private loopback test listener only."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright
from smoke_api import free_port, Server, READY, ROOT
from smoke_multicut import run, scene, write


def video(d, color):
    path = d / 'demo.mp4'
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', f'color={color}:s=160x90:r=30:d=6',
                    '-f', 'lavfi', '-i', 'sine=f=500:d=6', '-c:v', 'libx264', '-threads', '2',
                    '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(path)], check=True)
    return json.loads(run(ROOT / 'tools/make_proxy.py', d / 'トーク.cut.json', path, '--no-timeline'))['proxy']


def check(d):
    os.environ['MITTLER_WEB_TEST_PORT'] = str(free_port())
    os.environ['MITTLER_WEB_PYTHON'] = sys.executable
    a = d / 'トーク.cut.json'
    b = d / '別作品/漫才.cut.json'
    b.parent.mkdir()
    scene(a, 'green', 180, 0)
    scene(b, 'red', 180, 0)
    (d / 'effects').mkdir()
    (d / 'effects/subtitle.py').write_bytes((ROOT / 'effects_lib/common/subtitle.py').read_bytes())
    tl = json.loads(a.read_bytes())
    tl['preview']['proxy'] = video(d, 'green')
    tl['tracks'][0]['clips'] = [dict(id='line23', start=1, dur=2.3, type='subtitle', text='ちょっとまってよ！')]
    tl['settings']['secret'] = 'private-value'
    write(a, tl)
    before = a.read_bytes()
    api = ROOT / 'tools/mittler_api.py'

    def call(file, action, *args):
        return json.loads(run(api, file, 'web-preview', action, *args, '--json'))

    try:
        result = call(a, 'start')
        assert result['localOnly'] and result['url'].startswith('http://127.0.0.1:')
        url, aid = result['url'], result['current']
        assert call(a, 'start')['current'] == aid
        with sync_playwright() as pl:
            browser = pl.chromium.launch()
            p = browser.new_page(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True, locale='ja-JP')
            errors = []
            p.on('pageerror', lambda e: errors.append(str(e)))
            p.on('console', lambda m: print(m.text, flush=True) if m.type == 'error' else None)
            p.set_default_timeout(12000)
            p.goto(url)
            p.wait_for_function('() => document.querySelector("video").readyState >= 2')
            req = p.request
            model = req.get(url + aid + '/timeline')
            assert 'private-value' not in model.text() and str(d) not in model.text()
            media = url + aid + '/media/' + model.json()['video']
            assert req.get(media, headers={'Range': 'bytes=0-99'}).status == 206
            assert len(req.get(media, headers={'Range': 'bytes=-80'}).body()) == 80
            assert req.get(media, headers={'Range': 'bytes=999999-'}).status == 416
            assert req.get(url + 'api/state').status == 404
            assert req.get(url + 'project/' + a.name).status == 404
            assert req.get(url.split('://')[0] + '://' + url.split('/')[2] + '/tabs').status == 403
            assert req.post(url + 'stop', data={'id': aid}).status == 403
            p.tap('#play')
            p.wait_for_function('() => movie.currentTime > .45')
            p.tap('#play')
            assert p.evaluate('movie.paused && Math.abs(movie.currentTime-view.time)<.04')
            p.evaluate('seek(1.2)')
            p.tap('#next')
            p.wait_for_function('() => !movie.seeking && frame()===37')
            p.tap('[data-clip=line23]')
            p.wait_for_timeout(200)
            viewer = call(a, 'state', '--frame')['viewers'][0]
            assert viewer['connected'] and viewer['clip'] == 'line23' and viewer['frame'] == 37, viewer
            assert Image.open(viewer['frame_image']).size == (160, 90)
            assert a.read_bytes() == before
            print('OK read-only routes, range playback, selection and frame', flush=True)
            assert call(b, 'start')['url'] == url
            p.wait_for_selector('#tabs button:nth-child(2)')
            if os.getenv('MITTLER_WEB_SHOT'):
                p.screenshot(path=os.environ['MITTLER_WEB_SHOT'])
            p.tap('#tabs button:nth-child(2)')
            p.wait_for_selector('#still:not([hidden])')
            assert p.evaluate('view.time===0 && !view.clip')
            p.tap('#tabs button:first-child')
            p.wait_for_function("() => view.clip==='line23' && frame()===37 && movie.readyState>=2")
            tl['name'] = 'changed'
            write(a, tl)
            p.wait_for_function("() => data.stale && !still.hidden")
            video(d, 'blue')
            p.wait_for_function('() => !data.stale && movie.readyState>=2')
            assert p.evaluate("frame()===37 && view.clip==='line23'")
            p.tap('#zoomIn')
            p.mouse.move(310, 469)
            p.mouse.down()
            p.mouse.move(238, 469, steps=5)
            p.mouse.up()
            assert p.evaluate("frame()===67 && view.clip==='line23'")
            p.tap('#prev')
            assert p.evaluate('frame()===66')
            p.tap('#last')
            assert p.evaluate('frame()===179')
            p.tap('#first')
            assert p.evaluate('frame()===0')
            p.set_viewport_size({'width': 320, 'height': 568})
            assert p.evaluate('document.body.scrollWidth<=320 && document.body.scrollHeight<=568')
            p.mouse.move(235, 446)
            p.mouse.down()
            p.mouse.move(235, 300, steps=5)
            p.mouse.up()
            assert p.evaluate("document.getElementById('rows').scrollTop > 0")
            print('OK independent tabs, headless stills, stale and refreshed video', flush=True)
            p.on('dialog', lambda dialog: dialog.accept())
            p.tap('#settings')
            p.tap('#stop')
            p.wait_for_function("() => tabs.length===1 && !data.video")
            assert not call(a, 'state')['current']
            p.tap('#settings')
            p.tap('#all')
            p.wait_for_selector('#end:not([hidden])')
            assert not call(b, 'list')['running']
            assert not errors, errors
            p.close()
            print('OK stop scene and stop server', flush=True)
            srv = Server(a, d / 'editor.log', '', render_python=sys.executable)
            try:
                editor = browser.new_page()
                editor.goto(srv.url)
                editor.wait_for_function(READY)
                editor.click('#webBtn')
                editor.wait_for_selector('#webURL:not([hidden])', timeout=10000)
                assert editor.input_value('#webURL') == call(a, 'list')['url']
                editor.evaluate("previewQR($('webURL').value, $('webQR')); $('webQR').hidden=false")
                if os.getenv('MITTLER_WEB_SHOT'):
                    editor.locator('#webQR').screenshot(path=os.environ['MITTLER_WEB_SHOT'] + '.qr.png')
                editor.click('#webStop')
                assert editor.is_hidden('#webURL') and call(a, 'state')['current']
                editor.click('#webStop')
                editor.wait_for_selector('#webStop', state='hidden')
                assert not call(a, 'list')['running']
                editor.click('#webClose')
                editor.click('#webBtn')
                editor.wait_for_selector('#webURL:not([hidden])', timeout=10000)
                editor.close()
            finally:
                srv.quit()
            assert call(a, 'state')['current']
            assert not call(a, 'stop')['running']
            print('OK editor launch and independent lifetime', flush=True)
            browser.close()
    finally:
        call(a, 'stop', '--all')
        time.sleep(.8)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='mittler-preview-') as temp:
        check(Path(temp))
