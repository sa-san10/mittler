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


def full_screen(p):
    # Exercise native fullscreen when available, then use the phone fallback for the take.
    assert p.locator('#tabs').bounding_box()['height'] <= 32
    assert p.locator('#ruler').bounding_box()['height'] <= 28
    assert p.locator('#detail').bounding_box()['height'] <= 52
    p.tap('#expand')
    p.wait_for_selector('#stage.cinema')
    p.wait_for_function("() => movie.clientWidth===innerWidth && movie.clientHeight===innerHeight")
    p.locator('#videoSeek').evaluate("el => {el.value=0.25; el.dispatchEvent(new Event('input'))}")
    p.wait_for_function('() => Math.abs(view.time-.25)<.01 && movie.paused')
    p.tap('#videoPlay')
    p.wait_for_function("() => movie.currentTime > .45")
    p.wait_for_selector('#stage.quiet', timeout=5000)
    p.tap('#movie')
    p.tap('#videoPlay')
    p.wait_for_function("() => movie.paused")
    p.tap('#videoSize')
    p.wait_for_function("() => !document.fullscreenElement && !history.state && !cinema")
    assert p.evaluate("Math.abs(movie.currentTime-view.time)<.04 && !$('timeline').inert")
    print('OK compact timeline, full player, seek, hide controls and restore', flush=True)


def review(p, d, a, b, url, aid, call):
    # A new sibling appears after startup. Do not offer nested cuts or paths outside this project.
    c = d / 'テイク.cut.json'
    scene(c, 'blue', 180, 440)
    tl = json.loads(c.read_bytes())
    tl['preview'] = json.loads(a.read_bytes())['preview']
    tracks = tl['tracks']
    tracks[0]['clips'] = []
    tracks[2]['clips'] = [dict(id='story', type='plan', label='プラン', start=0, dur=6,
                              start_frame=dict(src='blue.png'),
                              video=dict(activeTake='v2', takes=[dict(id=f'v{i}', src='demo.mp4', dur=6)
                                                                 for i in range(1, 21)]))]
    tracks[3]['clips'] = [dict(id='speech', type='tts', text='テスト音声', start=0, dur=3,
                              activeTake='t1', takes=[dict(id='t1', src='tone.wav', dur=1),
                                                      dict(id='t2', src='tone.wav', dur=1),
                                                      dict(id='bad', src='../tone.wav')])]
    write(c, tl)
    original = c.read_bytes()
    req = p.request
    assert {s['name'] for s in req.get(url + aid + '/files').json()} == {a.name, c.name}
    assert req.post(url + 'render', data={'id': aid}).status == 403
    assert req.post(url + 'open', headers={'Origin': url.rstrip('/').rsplit('/', 1)[0], 'X-Mittler-Preview': 'open'},
                    data={'id': aid, 'key': '../' + b.name}).status == 404
    p.tap('#files')
    p.locator('#fileList button', has_text=c.name).tap()
    p.wait_for_selector('[data-clip=speech]')
    assert p.locator('#tabs button').count() == 2
    p.tap('[data-clip=speech]')
    p.tap('#detail button')
    p.wait_for_selector('#player audio')
    assert not p.locator('#editor').is_visible() and not p.locator('#controls').is_visible()
    assert p.locator('#takeList button:disabled').count() == 1
    p.locator('#takeList button').nth(1).tap()
    p.wait_for_function("() => document.querySelector('#player audio')?.currentTime > 0")
    p.tap('#reviewClose')
    p.tap('[data-clip=story]')
    p.tap('[data-clip=story]')
    p.wait_for_selector('#player video')
    assert p.locator('dialog[open]').count() == 0
    assert p.locator('#review').bounding_box()['height'] == 844
    assert p.locator('#takeList button[aria-pressed=true]').inner_text().startswith('v2')
    p.locator('#takeList button').first.tap()
    p.wait_for_function("() => document.querySelector('#player video')?.currentTime > 0")
    assert call(c, 'state')['viewers'][0]['reviewing'] == {'group': 'video', 'id': 'v1'}
    converted = p.locator('#player video').get_attribute('src').replace('/take/', '/converted/')
    assert req.get(url + converted, headers={'Range': 'bytes=0-63'}).status == 206
    if os.getenv('MITTLER_WEB_SHOT'):
        p.screenshot(path=os.environ['MITTLER_WEB_SHOT'] + '.review.png')
    p.set_viewport_size({'width': 390, 'height': 580})
    box = p.locator('#player video').bounding_box()
    assert box['width'] == 390 and abs(box['height'] - 390 * 9 / 16) < 1, box
    p.evaluate("document.getElementById('watch').requestFullscreen = undefined")
    p.tap('#videoSize')
    p.set_viewport_size({'width': 844, 'height': 390})
    p.wait_for_function("() => $('player').clientWidth===844 && $('player').clientHeight===390")
    assert p.evaluate("document.elementFromPoint(400,150).tagName==='VIDEO'")
    if os.getenv('MITTLER_WEB_SHOT'):
        p.screenshot(path=os.environ['MITTLER_WEB_SHOT'] + '.full.png')
    p.set_viewport_size({'width': 390, 'height': 844})
    p.go_back()
    p.wait_for_selector('#watch:not(.cinema)')
    assert p.locator('#takeList button[aria-pressed=true]').inner_text().startswith('v1')
    p.locator('#takeList button').last.tap()
    p.wait_for_function("() => document.querySelector('#player img')?.naturalWidth > 0")
    assert p.locator('#takeList').evaluate('el => el.scrollTop > 0')
    assert p.locator('#player').bounding_box()['y'] > 0
    p.go_back()
    p.wait_for_selector('#editor')
    assert p.evaluate("view.clip==='story' && !reviewing && !document.querySelector('#player video')")
    p.tap('#files')
    p.locator('#fileList button', has_text=a.name).tap()
    p.wait_for_function("() => view.clip==='line23' && frame()===37")
    assert p.locator('#tabs button').count() == 2 and c.read_bytes() == original
    p.tap('#tabs button:last-child')
    p.wait_for_selector('[data-clip=speech]')
    p.once('dialog', lambda dialog: dialog.accept())
    p.tap('#settings')
    p.tap('#stop')
    p.wait_for_function("() => tabs.length===1 && view.clip==='line23'")
    print('OK project menu, double-tap, TTS/video/frame review, no edits', flush=True)


def render_preview(p, b):
    before = b.read_bytes()
    p.evaluate('seek(1.5)')
    p.tap('#render')
    p.wait_for_selector('#cancel')
    assert p.evaluate("action('render').then(() => false, e => e.message==='429')")
    p.tap('#cancel')
    p.wait_for_function("() => tabs.find(s=>s.id===data.id).job?.state==='cancelled'")
    p.tap('#render')
    p.wait_for_function("() => !!data.video && movie.readyState>=2 && frame()===45", timeout=45000)
    assert b.read_bytes() == before and not (b.parent / 'output').exists()
    assert abs(p.evaluate('movie.duration') - 6) < .04
    p.tap('#play')
    p.wait_for_function('() => movie.currentTime>1.8')
    p.tap('#play')
    other = p.context.browser.new_page(viewport={'width': 375, 'height': 812}, is_mobile=True, has_touch=True)
    other.set_default_timeout(10000)
    other.goto(p.url)
    other.tap('#tabs button:nth-child(2)')
    other.wait_for_function("() => data.id===tabs[1].id && movie.readyState>=2")
    other.close()
    p.tap('#render')
    p.wait_for_selector('#cancel')
    updated = json.loads(before)
    updated['name'] = 'after'
    write(b, updated)
    p.wait_for_function("() => data.stale && !data.video && !still.hidden")
    p.wait_for_function("() => tabs[1].job?.state==='changed'", timeout=30000)
    print('OK cancel, preview render, automatic playback source, stale and original files', flush=True)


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
            full_screen(p)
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
            review(p, d, a, b, url, aid, call)
            assert call(b, 'start')['url'] == url
            p.wait_for_selector('#tabs button:nth-child(2)')
            if os.getenv('MITTLER_WEB_SHOT'):
                p.screenshot(path=os.environ['MITTLER_WEB_SHOT'])
            p.tap('#tabs button:nth-child(2)')
            p.wait_for_selector('#still:not([hidden])')
            assert p.is_disabled('#expand')
            assert p.evaluate('view.time===0 && !view.clip')
            render_preview(p, b)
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
            box = p.locator('#movie').bounding_box()
            assert box['width'] == 320 and abs(box['height'] - 180) < 1, box
            if os.getenv('MITTLER_WEB_SHOT'):
                p.screenshot(path=os.environ['MITTLER_WEB_SHOT'] + '.small.png')
            assert p.evaluate('document.body.scrollWidth<=320 && document.body.scrollHeight<=568')
            p.mouse.move(235, 446)
            p.mouse.down()
            p.mouse.move(235, 300, steps=5)
            p.mouse.up()
            assert p.evaluate("document.getElementById('rows').scrollTop > 0")
            scroll = p.locator('#rows').evaluate('el => el.scrollTop')
            p.tap('#expand')
            p.tap('#videoSize')
            p.wait_for_function("() => !document.fullscreenElement && !history.state && !cinema")
            after = p.locator('#rows').evaluate('el => el.scrollTop')
            assert after == scroll, (scroll, after, p.evaluate("scrollTopBefore"))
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
