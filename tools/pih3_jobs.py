"""Mittler の「動画化」の pi-H3（この PC のローカルの H3）のアダプタ：pi-H3 の決まりは全部ここ（2026-11-29）。
エンジン pih3-fl2va のアダプタとして tools/engines.json に登録してある（H3 のアダプタ tools/h3_jobs.py と同じ形：build・submit・poll）。
説明の文書は docs/生成エンジン.md の「pi-H3」。

pi-H3 は H3 の fl2va（開始・終了の絵＋文 → 動画＋ステレオの音）を、この PC の ComfyUI で速く動かすもの。だから**ジョブの決まりは H3 の fl2va と共通**：
  開始・終了の絵（どちらも省ける）・動画のプロンプトの組み立て（本文＋キャラの外見＋画風、6 節の形はそのまま）・長さ（クリップ×24 コマ、
  開始と終了の両方なら 17k+5 コマ）・シード（クリップの video.seed → video.h3.seed → サーバーの値）・設定の上書き（クリップの video.h3）・声は使えない。
  共通の計算は h3_jobs.py の fl2v_frames・plain_prompt を使う。
pi-H3 だけの決まり：
  プロンプトは pi-H3 の 3 欄の形（integrated_multimodal_description・overall_soundscape・non_diegetic_music）で送る。6 節・3 欄の形で書いてあればそのまま、
    でなければ組み立てた文を 1 欄目に入れる（音は場面に合う環境音・音楽なし）。
  大きさ：作品の縦横比のまま、短い辺 768（480p なら 480）、長い辺は 32 の倍数（16:9 は 1344x768、4:5 の縦は 768x960。pi-H3 の AGENTS.md）。絵は中央で切ってこの大きさに。
  長さ：pi-H3 は 17k+5 コマで作って切る（最低 124 コマ）。15 秒（360 コマ）まで。終了の絵があるときは最後のコマが終了の絵なので切らない（最低 124 コマ）。
  上書き（クリップの video.h3）：resolution 480p|768p・steps 2|4・attention spark|dense・seed。H3 用の steps（10 など）は使わない。
  既定は pi-H3 の AGENTS.md のユーザーの好み：768p・4 step・dense。下書きは 480p・2 step・spark。
送り方：pi-H3 のクライアント ai/pih3.py をモジュールとして読み、その submit（依頼の確かめ・ai/jobs/<job_id>/ の記録・二度送らない扱い）をそのまま使う。
  クライアントの依頼は文から動画だけなので、組み立てを記録して送る直前（prompt.json を書くとき）に、大きさ・長さ・絵（ComfyUI の /upload/image に上げて
  LoadImage → ImageScale → MiniMaxH3ImageToVideo の first_frame・last_frame）を当てる（pi-H3 の AGENTS.md「絵を使う組み立ては別に作って確かめる」）。
  様子見もクライアントの status。pi-H3 のファイルは書きかえない。
pi-H3 の置き場：環境変数 MITTLER_PIH3_DIR（PC の設定 mittler.pih3.dir をサーバーが渡す）→ 作者の PC の既定（server/defaults.author.json の pih3Dir）。
pi-H3 の決まり（キューは共有・他人のジョブを消さない・同じ依頼を二度送らない）は <pi-H3>/README_AI_GENERATION.txt。
ジョブの video：{engine, prompt, start, end（絶対パス）, seconds（できる長さ）, frames, native_frames, orientation, width, height, h3（使った設定）, request（クライアントの依頼）,
               draft, pih3_dir, out（素材の根からの相対）, root, project_dir, dry}
"""
import importlib.util
import json
import math
import os
import re
import shutil
import sys
import time
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'pyengine'))
sys.path.insert(0, str(HERE))
from mittler.names import env  # noqa: E402
from mittler.i18n import t  # noqa: E402
from h3_jobs import FPS, SIX_SECTIONS, fl2v_frames, js_fixed, js_num, plain_prompt  # noqa: E402  H3 と共通の決まり

POLL_SEC = 10
SUBMIT_ERROR = t('py.pih3.submitErr')
MIN_NATIVE, MAX_FRAMES = 124, 15 * FPS  # pi-H3 のクライアント：最低 124 コマで作る・長さは 15 秒まで
SHORT = {'480p': 480, '768p': 768}  # 短い辺
PRESETS = {'480p': (864, 480), '768p': (1344, 768)}  # クライアントの 16:9 の大きさ
KEYS = ('resolution', 'steps', 'attention')  # クリップの video.h3 で変えられる pi-H3 の設定（シードは H3 と同じ扱い）
DEFAULTS = {'resolution': '768p', 'steps': 4, 'attention': 'dense'}  # pi-H3 の AGENTS.md のユーザーの好み（最高画質）
DRAFT = {'resolution': '480p', 'steps': 2, 'attention': 'spark'}
THREE = re.compile(r'integrated_multimodal_description\s*:', re.I)  # pi-H3 のプロンプトの 3 欄の形
UPLOAD_SUB = 'mittler'  # ComfyUI の input の下に絵を上げるフォルダ


class Refuse(Exception):
    """頼めない（理由は編集画面に出す）"""


def _author_dir():
    try:
        return json.loads((HERE.parent / 'server' / 'defaults.author.json').read_text(encoding='utf-8')).get('pih3Dir') or ''
    except (OSError, ValueError):
        return ''


def pih3_dir():
    d = env('PIH3_DIR') or _author_dir()
    if not d or not (Path(d) / 'ai' / 'pih3.py').is_file():
        raise Refuse(t('py.pih3.noDir', dir=d or '-'))
    return str(Path(d))


def up17(frames):
    """17k+5 に切り上げ（最低 124 コマ）＝pi-H3 のクライアントと同じ数え方"""
    return max(MIN_NATIVE, frames + (5 - frames % 17) % 17)


def frame_size(res, w, h):
    """16:9 の横長はクライアントの大きさ（864x480・1344x768）。ほかは作品の縦横比のまま、短い辺をそろえ、長い辺は 32 の倍数"""
    if 1.7 <= w / h <= 1.85:
        return PRESETS[res]
    short = SHORT[res]
    r32 = lambda x: max(32, int(round(x / 32)) * 32)
    return (r32(short * w / h), short) if w >= h else (short, r32(short * h / w))


def build(q):
    """エンジンに依らない依頼（h3_jobs.build と同じ q）→ pi-H3 のジョブの video・sent と warnings。頼めなければ Refuse（サーバーの createVideoJob が呼ぶ）"""
    body, imports = (q.get('body') or '').strip(), q.get('imports') or []
    start, end = q.get('start'), q.get('end')
    ok = [im for im in imports if not im.get('error')]
    if q.get('audio'):
        raise Refuse(t('py.pih3.noVoice'))
    if not start and not end and not body:
        raise Refuse(t('py.h3.nothing'))
    warnings = []
    # 設定：既定（下書きは速い設定）← クリップの video.h3 の pi-H3 の設定
    o = dict(DRAFT if q.get('draft') else DEFAULTS)
    h3 = dict(q['h3']) if isinstance(q.get('h3'), dict) else {}
    for k in KEYS:
        if k in h3 and not q.get('draft'):
            o[k] = h3[k]
    if q.get('draft'):
        warnings.append(t('py.pih3.draft'))
    if o['steps'] not in (2, 4):
        warnings.append(t('py.pih3.steps', v=o['steps'], d=DEFAULTS['steps']))  # H3 用の steps（10 など）が書いてある作品
        o['steps'] = DEFAULTS['steps']
    if o['resolution'] not in SHORT:
        raise Refuse(t('py.pih3.badRes', v=o['resolution']))
    if o['attention'] not in ('spark', 'dense'):
        raise Refuse(t('py.pih3.badAttn', v=o['attention']))
    seed = q['seed'] if q.get('seed_from_clip') or h3.get('seed') is None else h3['seed']  # H3 と同じ
    # 長さ：H3 と同じ（クリップ×24 コマ、開始と終了の両方なら 17k+5）。pi-H3 は 15 秒まで・終了の絵があれば最低 124 コマ
    both = bool(start and end)
    frames, changed = fl2v_frames(q['dur'], both)
    if changed:
        warnings.append(t('py.h3.len17', s=js_fixed(frames / FPS, 3), f=frames))
    if frames > MAX_FRAMES:
        frames = up17(MAX_FRAMES) - 17 if end else MAX_FRAMES
        warnings.append(t('py.pih3.max', s=js_fixed(frames / FPS, 3)))
    if end and frames < MIN_NATIVE:
        frames = MIN_NATIVE
        warnings.append(t('py.pih3.min', s=js_fixed(frames / FPS, 3), f=frames))
    native = up17(frames)
    seconds = js_num(js_fixed(frames / FPS, 3))
    # プロンプト：6 節・3 欄の形ならそのまま。でなければ H3 と同じ組み立て（本文＋キャラの外見＋画風）を 3 欄の 1 欄目に
    if SIX_SECTIONS.search(body) or THREE.search(body):
        prompt = body
    else:
        prompt = f'integrated_multimodal_description: {plain_prompt(body, ok) or "The scene continues naturally."}\n\n' \
                 'overall_soundscape: Natural ambience that fits the scene.\n\nnon_diegetic_music: None.'
        warnings.append(t('py.pih3.wrapped'))
    W0, H0 = int(q.get('width') or 1920), int(q.get('height') or 1080)
    W, H = frame_size(o['resolution'], W0, H0)
    # クライアントの依頼（クライアントの確かめを通る値。大きさ・長さ・絵は送る直前に当てる）
    request = {'prompt': prompt, 'resolution': o['resolution'], 'seconds': max(4, min(15, math.ceil(frames / FPS))), 'steps': o['steps'],
               'seed': int(seed) % (2 ** 63), 'attention': o['attention']}
    d = pih3_dir()
    video = {'engine': q['engine'], 'prompt': prompt, 'start': q.get('start_abs') if start else None, 'end': q.get('end_abs') if end else None,
             'seconds': seconds, 'frames': frames, 'native_frames': native, 'orientation': 'landscape' if W0 >= H0 else 'portrait',
             'width': W, 'height': H, 'h3': dict(o, seed=request['seed']), 'request': request, 'draft': bool(q.get('draft')),
             'pih3_dir': d, 'out': q['out'], 'root': q['root'], 'project_dir': q['project_dir'], 'dry': bool(q.get('dry'))}
    sent = {'draft': bool(q.get('draft')), 'steps': o['steps'], 'seed': request['seed'], 'engine': q['engine'], 'prompt': prompt,
            'start': start, 'end': end, 'seconds': seconds, 'audio': None, 'size': f'{W}x{H}', 'attention': o['attention']}
    return {'ok': True, 'video': video, 'sent': sent, 'warnings': warnings}


def upload_image(api, path, name):
    """ComfyUI の正式な受け取り口（POST /upload/image）に絵を上げる → LoadImage に書く名前（<フォルダ>/<名前>）"""
    b = uuid.uuid4().hex
    data = (f'--{b}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode('utf-8') \
        + Path(path).read_bytes() + b'\r\n'
    for k, v in (('subfolder', UPLOAD_SUB), ('type', 'input'), ('overwrite', 'true')):
        data += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode('utf-8')
    data += f'--{b}--\r\n'.encode('utf-8')
    req = urllib.request.Request(api + '/upload/image', data=data, headers={'Content-Type': f'multipart/form-data; boundary={b}'})
    with urllib.request.urlopen(req, timeout=60) as r:
        res = json.loads(r.read())
    return f"{res['subfolder']}/{res['name']}" if res.get('subfolder') else res['name']


def load_client(d):
    """pi-H3 のクライアント（ai/pih3.py）をモジュールとして読む（標準ライブラリだけ・__main__ の部分は動かない）"""
    spec = importlib.util.spec_from_file_location('pih3_client', str(Path(d) / 'ai' / 'pih3.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def shape(prompt, v, names):
    """クライアントが作った組み立てに、大きさ・長さ・絵を当てる：MiniMaxH3ImageToVideo の width・height・length、
    LoadImage → ImageScale → first_frame・last_frame、最後の切り取り（Video Slice）の長さ"""
    node = next(k for k, n in prompt.items() if n.get('class_type') == 'MiniMaxH3ImageToVideo')
    inp = prompt[node]['inputs']
    inp.update(width=v['width'], height=v['height'], length=v['native_frames'])
    nid = max(int(k) for k in prompt if str(k).isdigit()) + 1
    for slot, key in (('first_frame', 'start'), ('last_frame', 'end')):
        if names.get(key):
            li, sc = str(nid), str(nid + 1)
            nid += 2
            prompt[li] = {'class_type': 'LoadImage', 'inputs': {'image': names[key]}}
            prompt[sc] = {'class_type': 'ImageScale', 'inputs': {'image': [li, 0], 'upscale_method': 'lanczos', 'width': v['width'], 'height': v['height'], 'crop': 'center'}}
            inp[slot] = [sc, 0]
    for n in prompt.values():
        if n.get('class_type') == 'Video Slice':
            n['inputs']['duration'] = v['frames'] / FPS
    return prompt


def submit(runner, p, job):
    v = job['video']
    d = v['pih3_dir']
    name = 'mittler-' + re.sub(r'[^A-Za-z0-9_.-]', '_', f"{Path(v['project_dir']).name}-{job.get('id', 'job')}")
    req = Path(d) / 'ai' / 'requests' / (name + '.json')
    req.parent.mkdir(parents=True, exist_ok=True)
    tmp = req.with_name(req.name + '.part')
    tmp.write_text(json.dumps(v['request'], ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, req)
    if v.get('dry'):  # 確かめるだけ（送らない）
        runner.update(p, state='failed', error=t('py.pih3.dry'), pih3={'request': str(req)})
        return
    mod = load_client(d)
    try:
        mod.api('/system_stats')
    except Exception as e:  # noqa: BLE001  サーバーが動いていない（まだ何も送っていない）
        raise RuntimeError(t('py.pih3.notReady', err=str(e)[-400:]))
    names = {}
    for key in ('start', 'end'):
        if v.get(key):
            names[key] = upload_image(mod.API, v[key], f'{name}_{key}{Path(v[key]).suffix.lower() or ".png"}')
    orig = mod.write_json

    def write_json(path, data):
        if Path(path).name == 'prompt.json':
            shape(data, v, names)  # 同じ dict がそのまま送られる＝記録と送ったものが同じ
        elif Path(path).name == 'job.json':
            data.update(width=v['width'], height=v['height'], native_frames=v['native_frames'], target_frames=v['frames'],
                        seconds=v['seconds'], mittler_images=names)
        return orig(path, data)
    mod.write_json = write_json
    try:
        out = mod.submit(str(req))
    except Exception as e:  # noqa: BLE001  送ったかどうか分からないものも、二度は送らない（pi-H3 の決まり）。記録の UUID を status で照合する
        raise RuntimeError(t('py.pih3.submitUnknown', err=str(e)[-400:]))
    jid = (out or {}).get('job_id')
    runner.update(p, state='waiting', submitted=time.strftime('%Y-%m-%dT%H:%M:%S'), pih3={'request': str(req), 'job_id': jid}, last_poll=0)
    pics = '・'.join(k for k in ('start', 'end') if v.get(k)) or 'なし'
    runner.log(f"pi-H3 に依頼 {jid}（{v['seconds']}秒・{v['width']}x{v['height']}・{v['h3']['steps']} step・{v['h3']['attention']}・絵 {pics}）")


def poll(runner, p, job):
    if time.time() - job.get('last_poll', 0) < POLL_SEC:
        return
    v = job['video']
    jid = (job.get('pih3') or {}).get('job_id')
    if job.get('cancel'):  # pi-H3 のキューは共有なので取り消さない（できたものを使わないだけ）
        runner.update(p, state='cancelled', note=t('py.pih3.cancelNote'))
        return
    try:
        st = load_client(v['pih3_dir']).status(jid)
    except Exception as e:  # noqa: BLE001  サーバーが止まっているなど：待ち続ける（送り直さない）
        runner.update(p, last_poll=time.time(), note=t('py.pih3.state', s=str(e)[-200:]))
        return
    state = st.get('state')
    if state == 'failed':
        runner.update(p, state='failed', error=t('py.pih3.fail', err=json.dumps(st.get('errors') or st, ensure_ascii=False)[-1200:]))
        return
    if state != 'success':
        runner.update(p, last_poll=time.time(), note=t('py.pih3.state', s=state or '?'))
        return
    src = next((Path(o['path']) for o in (st.get('outputs') or []) if str(o.get('path', '')).lower().endswith('.mp4') and Path(o['path']).is_file()), None)
    if not src:
        runner.update(p, last_poll=time.time(), note=t('py.pih3.noOutput'))
        return
    dst = Path(v['root']) / v['out']
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    runner.update(p, state='done', finished=time.strftime('%Y-%m-%dT%H:%M:%S'), note='',
                  result={'src': v['out'], 'dur': v['seconds'],
                          'pih3': {k: st.get(k) for k in ('job_id', 'width', 'height', 'native_frames', 'target_frames', 'steps', 'seed', 'attention')}})
    runner.log(f"pi-H3 できた {jid} → {v['out']}")


if __name__ == '__main__':
    if sys.argv[1:] != ['build']:
        sys.exit('usage: python tools/pih3_jobs.py build  < 依頼の JSON')
    try:
        out = build(json.loads(sys.stdin.buffer.read().decode('utf-8')))
    except Refuse as e:
        out = {'ok': False, 'error': str(e)}
    sys.stdout.write(json.dumps(out) + '\n')
