"""キャラ設定のプリセット（presets/characters）を作品に写す確認（ヘッドレス、localhost だけ）。試し用の作品で流す。
  <Playwright の python> -X utf8 tools\\smoke_presets.py <URL> --timeline <作品>\\<名前>.cut.json [--id kurochan] [--expect-doc]
確かめること：「キャラ」タブの「＋プリセットから」に一覧 → 押すと characters.json に入り、立ち絵（差分も）・設定の文書・声が写る。
"""
import argparse
from contextlib import contextmanager
import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ap = argparse.ArgumentParser(); ap.add_argument('url'); ap.add_argument('--timeline', required=True); ap.add_argument('--id', default='kurochan'); ap.add_argument('--shot'); ap.add_argument('--expect-doc', action='store_true')
a = ap.parse_args()
if not a.url.startswith(('http://127.0.0.1:', 'http://localhost:')): sys.exit('localhost only')
tlf = Path(a.timeline); proj = tlf.parent; tl = json.loads(tlf.read_text(encoding='utf-8')); root = (proj / tl.get('root', '.')).resolve()
cf = proj / tl.get('characters', 'characters.json'); before = cf.read_bytes()
fails, errors = [], []


def check(cond, msg):
    print(('OK   ' if cond else 'FAIL ') + msg, flush=True); (None if cond else fails.append(msg))


@contextmanager
def restore_characters():
    try:
        yield
    finally:
        cf.write_bytes(before)  # 写した画像・文書は試しの作品に残る


def imported(cid):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        data = json.loads(cf.read_text(encoding='utf-8'))
        for char in data.get('characters', []):
            if char['id'] == cid:
                return char
        time.sleep(0.2)
    raise AssertionError(f'characters.json に {cid} がない')


def check_style(char, style):
    key = style['key']
    variants = char.get('images') or {}
    images = ([char['image']] if char.get('image') else []) + list(variants.values())
    check((char.get('from_preset') or {}).get('style') == key
          and bool(char.get('image')) == style['image'] and set(variants) == set(style['variants'])
          and all((root / x).is_file() for x in images), f'{key} の立ち絵と差分（{images}）')
    voice = ((char.get('tts') or {}).get('gemini') or {}).get('voice') or ''
    check(voice == style['voice'], f'{key} の声（{voice}）')
    return set(images)


with restore_characters(), sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    pg = b.new_page(viewport={'width': 1600, 'height': 940})
    pg.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
    pg.on('pageerror', lambda e: errors.append(str(e)))
    pg.goto(a.url)
    pg.wait_for_function('window.MITTLER_EDITOR && window.MITTLER_EDITOR.tl && window.MITTLER_EDITOR.assets', timeout=60000)
    pg.click('#assetTabs button[data-tab="chars"]'); pg.wait_for_selector('#charPreset'); pg.click('#charPreset')
    pg.wait_for_selector('#assetPreview .pcell', timeout=20000)
    presets = pg.evaluate("async () => (await (await fetch('/api/presets/characters')).json()).characters")
    ids = pg.locator('#assetPreview .pcell').evaluate_all('els => els.map(el => el.dataset.preset)')
    check(sorted(ids) == sorted(x['id'] for x in presets) and a.id in ids, f'登録されたプリセットの一覧（{len(ids)} 人）')
    preset = next(x for x in presets if x['id'] == a.id)
    styles = {s['key']: s for s in preset['styles']}
    cell = pg.locator(f'#assetPreview .pcell[data-preset="{a.id}"]')
    cell.locator('.cname').click()
    c = imported(a.id)
    check(c['name'] == preset['name'] and (c.get('profile') or '')[:120] == preset['profile'], '名前と性格が写った')
    images = check_style(c, styles[preset['default_style']])
    docs = c.get('profile_doc', [])
    check((docs or not a.expect_doc) and all((proj / x).is_file() for x in docs), f'設定の文書が写った（{docs}）')
    pg.wait_for_selector(f'#assetPreview .pcell.have[data-preset="{a.id}"]', timeout=20000)
    keys = cell.locator('.pstyle').evaluate_all('els => els.map(el => el.dataset.style)')
    check(sorted(keys) == sorted(styles), f'登録された画風のチップ（{keys}）')
    other = next((key for key in styles if key != preset['default_style']), None)
    if other:
        cell.locator(f'.pstyle[data-style="{other}"]').click()
        c2 = imported(f'{a.id}_{other}')
        check(not images & check_style(c2, styles[other]), '画風ごとに別の画像を取り込む')
    pg.click('#assetTabs button[data-tab="chars"]')
    pg.wait_for_selector(f'#assetBody .char[data-char="{a.id}"]', timeout=20000)
    check(True, '「キャラ」タブに出る')
    if a.shot:
        pg.click('#charPreset'); pg.wait_for_selector('#assetPreview .pcell'); pg.screenshot(path=a.shot)
    b.close()

check(not errors, 'コンソールエラーなし' + ('' if not errors else ': ' + ' | '.join(errors[:5])))
sys.exit(1 if fails else 0)
