"""pi-H3 のアダプタ（tools/pih3_jobs.py）の確かめ：偽の pi-H3 のクライアント（ai/pih3.py）を一時フォルダに作って、build・submit・poll を流す。
本物の pi-H3 には何も送らない（絵の受け取り口 /upload/image も偽物に差しかえる）。  python -X utf8 tools/smoke_local_video.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# 本物の ai/pih3.py の submit・status と同じ流れ（依頼の確かめ → 組み立て → prompt.json・job.json を書く → api('/prompt') → 記録を返す）
FAKE = r'''
import json, uuid
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
JOBS = ROOT / 'ai/jobs'
API = 'http://fake'
SENT = []
def write_json(path, data):
    Path(path).write_text(json.dumps(data), encoding='utf-8')
def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def api(route, body=None):
    if route == '/prompt':
        SENT.append(body)
    return {}
def submit(request_file):
    r = read_json(request_file)
    assert set(r) <= {'prompt', 'resolution', 'seconds', 'steps', 'seed', 'attention'} and 4 <= r['seconds'] <= 15 and r['steps'] in (2, 4), r
    w, h = (864, 480) if r['resolution'] == '480p' else (1344, 768)
    tf = r['seconds'] * 24
    nf = max(124, tf + (5 - tf % 17) % 17)
    prompt = {'6': {'class_type': 'MiniMaxH3ImageToVideo', 'inputs': {'prompt': r['prompt'], 'width': w, 'height': h, 'length': nf}},
              '14': {'class_type': 'CreateVideo', 'inputs': {}},
              '21': {'class_type': 'Video Slice', 'inputs': {'video': ['14', 0], 'start_time': 0.0, 'duration': float(r['seconds']), 'strict_duration': True}}}
    i = str(uuid.uuid4())
    f = JOBS / i
    f.mkdir(parents=True)
    meta = {'job_id': i, 'state': 'prepared', 'width': w, 'height': h, 'seconds': r['seconds'], 'native_frames': nf, 'target_frames': tf}
    write_json(f / 'prompt.json', prompt)
    write_json(f / 'job.json', meta)
    api('/prompt', {'prompt': prompt, 'prompt_id': i})
    meta['state'] = 'submitted'
    write_json(f / 'job.json', meta)
    return meta
def status(i):
    f = JOBS / i
    st = f / 'polls'
    n = int(st.read_text()) + 1 if st.exists() else 1
    st.write_text(str(n))
    meta = read_json(f / 'job.json')
    if n < 2:
        return dict(meta, state='running')
    mp4 = f / 'video.mp4'
    mp4.write_bytes(b'fake-mp4')
    return dict(meta, state='success', outputs=[{'path': str(mp4)}])
'''


class Runner:
    job = None

    def update(self, p, **kw):
        self.job.update(kw)

    def log(self, s):
        print('  log:', s)


def main():
    with tempfile.TemporaryDirectory(prefix='smoke_local_video_') as t:
        run_all(Path(t))


def run_all(tmp):
    pi = tmp / 'pi-H3'
    (pi / 'ai').mkdir(parents=True)
    (pi / 'ai' / 'pih3.py').write_text(FAKE, encoding='utf-8')
    os.environ['MITTLER_PIH3_DIR'] = str(pi)
    import pih3_jobs as A
    uploads = []
    A.upload_image = lambda api, path, name: (uploads.append((path, name)), f'mittler/{name}')[1]
    root = tmp / 'work'
    root.mkdir()
    for n in ('s.png', 'e.png'):
        (root / n).write_bytes(b'png')
    base = {'engine': 'pih3-fl2va', 'body': 'A cat runs across a sunny field.', 'imports': [], 'dur': 4.5, 'width': 1920, 'height': 1080,
            'seed': 7, 'out': 'assets/videos/gen/c1_t1.mp4', 'root': str(root), 'project_dir': str(root), 'clip': 'c1'}
    se = {'start': 's.png', 'start_abs': str(root / 's.png'), 'end': 'e.png', 'end_abs': str(root / 'e.png')}
    ok = 0

    def check(cond, what):
        nonlocal ok
        if not cond:
            raise SystemExit('NG: ' + what)
        ok += 1
        print('ok', what)

    def refuse(q):
        try:
            A.build(q)
            return False
        except A.Refuse:
            return True

    # 断る：声・何も無い・値の誤り
    check(refuse(dict(base, audio=[{'here': True}])), 'refuse voice')
    check(refuse(dict(base, body='')), 'refuse nothing (no images, no text)')
    check(refuse(dict(base, h3={'resolution': '1080p'})) and refuse(dict(base, h3={'attention': 'x'})), 'refuse bad resolution/attention')
    # 既定（768p・4 step・dense）・下書き・H3 用の steps は使わない
    b = A.build(base)
    v = b['video']
    check(v['h3']['resolution'] == '768p' and v['h3']['steps'] == 4 and v['h3']['attention'] == 'dense' and (v['width'], v['height']) == (1344, 768), 'defaults 768p/4/dense 1344x768')
    check(A.build(dict(base, draft=True))['video']['h3'] == {'resolution': '480p', 'steps': 2, 'attention': 'spark', 'seed': 7}, 'draft 480p/2/spark')
    w = A.build(dict(base, h3={'steps': 10, 'seed': 99}))
    check(w['video']['h3']['steps'] == 4 and w['video']['request']['seed'] == 99, 'H3 steps ignored with warning, video.h3.seed used')
    check(A.build(dict(base, h3={'seed': 99}, seed_from_clip=True, seed=5))['video']['request']['seed'] == 5, 'clip seed wins (same as H3)')
    # 長さ：H3 と同じ（クリップ×24、両方の絵なら 17k+5）・終了の絵は最低 124・15 秒まで
    check(v['frames'] == 108 and v['native_frames'] == 124 and v['seconds'] == 4.5 and v['request']['seconds'] == 5, 'length 4.5 s = 108 frames (native 124)')
    vb = A.build(dict(base, **se, dur=4))['video']
    check(vb['frames'] == 124 and vb['native_frames'] == 124, 'start+end short → 124 frames (end frame kept)')
    check(A.build(dict(base, **se, dur=7.33))['video']['frames'] == 175, 'start+end 7.33 s → 17k+5 = 175')
    check(A.build(dict(base, dur=20))['video']['frames'] == 360 and A.build(dict(base, **se, dur=20))['video']['frames'] == 345, 'max 15 s')
    # 大きさ：作品の縦横比
    check((lambda x: (x['width'], x['height']))(A.build(dict(base, width=1080, height=1350, **se))['video']) == (768, 960), '4:5 portrait → 768x960')
    check((lambda x: (x['width'], x['height']))(A.build(dict(base, width=1080, height=1920, draft=True))['video']) == (480, 864), '9:16 draft → 480x864')
    # プロンプト：H3 と同じ組み立てを 3 欄に包む・3 欄／6 節はそのまま
    imps = [{'kind': 'char', 'alias': 'ミク', 'text': 'teal hair'}, {'kind': 'style', 'text': 'anime style'}]
    pw = A.build(dict(base, imports=imps))['video']['prompt']
    check(pw.startswith('integrated_multimodal_description: A cat') and 'ミク：teal hair' in pw and 'anime style' in pw, 'wrapped H3-style prompt')
    three = 'integrated_multimodal_description: X\n\noverall_soundscape: wind.\n\nnon_diegetic_music: None.'
    check(A.build(dict(base, body=three))['video']['prompt'] == three, 'three-section prompt as is')
    check(A.build(dict(base, body='', **se))['video']['prompt'].startswith('integrated_multimodal_description: The scene'), 'images only → default text')
    # submit（絵つき）→ 組み立てに絵・大きさ・長さ → poll
    import importlib
    run = Runner()
    vb = A.build(dict(base, **se, width=1080, height=1350, dur=4))['video']
    run.job = {'id': 'job_1', 'video': vb}
    A.submit(run, None, run.job)
    jid = run.job['pih3']['job_id']
    pj = json.loads((pi / 'ai' / 'jobs' / jid / 'prompt.json').read_text(encoding='utf-8'))
    n6 = pj['6']['inputs']
    li = [k for k, n in pj.items() if n['class_type'] == 'LoadImage']
    check(run.job['state'] == 'waiting' and len(uploads) == 2 and len(li) == 2, 'submitted, 2 images uploaded, 2 LoadImage')
    check((n6['width'], n6['height'], n6['length']) == (768, 960, 124) and n6['first_frame'] and n6['last_frame'], 'size/length/first+last wired')
    check(pj['21']['inputs']['duration'] == 124 / 24, 'slice keeps all frames with end image')
    jm = json.loads((pi / 'ai' / 'jobs' / jid / 'job.json').read_text(encoding='utf-8'))
    check(jm['width'] == 768 and jm['mittler_images']['end'].endswith('_end.png'), 'job.json records real size and images')
    A.poll(run, None, run.job)
    check(run.job['state'] == 'waiting' and 'running' in run.job.get('note', ''), 'poll running')
    run.job['last_poll'] = 0
    A.poll(run, None, run.job)
    check(run.job['state'] == 'done' and (root / base['out']).read_bytes() == b'fake-mp4' and abs(run.job['result']['dur'] - 124 / 24) < 1e-3, 'poll success copied')
    # 文だけ：絵はつながず、長さは切る
    run2 = Runner()
    run2.job = {'id': 'job_2', 'video': A.build(base)['video']}
    A.submit(run2, None, run2.job)
    pj2 = json.loads((pi / 'ai' / 'jobs' / run2.job['pih3']['job_id'] / 'prompt.json').read_text(encoding='utf-8'))
    check('first_frame' not in pj2['6']['inputs'] and pj2['21']['inputs']['duration'] == 4.5 and pj2['6']['inputs']['length'] == 124, 'text only: no images, slice 4.5 s')
    print(f'smoke_local_video: {ok} ok')


if __name__ == '__main__':
    main()
