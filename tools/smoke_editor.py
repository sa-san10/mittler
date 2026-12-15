"""Run the URL-based editor checks on isolated, disposable projects.
  python -X utf8 tools/smoke_editor.py --render-python <python> [snap state ...]
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.request

CASES = ('new_project', 'state', 'meta', 'snap', 'presets', 'cut', 'warp', 'plan', 'export')
TOOLS = Path(__file__).resolve().parent


def prepare(folder, case):
    from smoke_api import node_cmd
    proj = folder / 'sample'
    subprocess.run(node_cmd() + [str(TOOLS / 'new_project.js'), str(proj), '--no-git', '--lang', 'ja',
                                 '--width', '640', '--height', '360', '--duration', '12'], check=True, stdout=subprocess.DEVNULL)
    timeline = proj / 'sample.cut.json'
    tl = json.loads(timeline.read_text(encoding='utf-8'))
    video = next(t for t in tl['tracks'] if t['kind'] == 'video')
    ff = ['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i']
    image = proj / 'assets/images/sample.png'
    subprocess.run(ff + ['testsrc2=size=640x360', '-frames:v', '1', str(image)], check=True)
    extra = []
    if case == 'presets':
        presets = folder / 'presets'
        presets.mkdir()
        for name in ('base', 'smile', 'alt'):
            (presets / (name + '.png')).write_bytes(image.read_bytes())
        (presets / 'profile.md').write_text('sample', encoding='utf-8')
        char = {'id': 'sample', 'name': 'Sample', 'profile': 'Example', 'profile_doc': ['profile.md'],
                'tts': {'gemini': {'voice': 'Kore'}}, 'default_style': 'base',
                'styles': {'base': {'image': 'base.png', 'images': {'smile': 'smile.png'}},
                           'alt': {'image': 'alt.png', 'tts': {'gemini': {'voice': 'Puck'}}}}}
        (presets / 'characters.json').write_text(json.dumps({'characters': [char]}), encoding='utf-8')
        extra = ['--id', 'sample', '--expect-doc']
    if case == 'state':
        tl['fps'] = 25  # 1.5 seconds falls between frames.
    if case == 'meta':
        tl['meta'].append({'id': 'm_lyrics', 'kind': 'lyrics', 'name': '歌詞',
                           'items': [{'start': i, 'end': i + 1, 'text': str(i)} for i in (1, 3)]})
    if case in ('snap', 'warp'):
        tl['meta'].append({'id': 'm_beats', 'kind': 'beats', 'name': 'ビート',
                           'items': [[i / 2, i % 4 == 0] for i in range(25)]})
    if case == 'snap':
        video['clips'] = [{'type': 'image', 'id': name, 'start': start, 'dur': 1, 'src': 'assets/images/sample.png'}
                          for name, start in [('a', 0), ('b', 2)]]
        next(m for m in tl['meta'] if m['kind'] == 'cuts')['items'] = [
            {'start': 0, 'end': 4.2, 'label': '1'}, {'start': 4.2, 'end': 12, 'label': '2'}]
        extra = ['--a', 'a', '--b', 'b']
    if case in ('cut', 'warp'):
        src = 'assets/videos/withsound.mp4'
        pattern = 'testsrc2=size=640x360:rate=30:duration=6'
        if case == 'warp':
            # Several clear reversals against a fixed background for beat detection.
            pattern = ("color=c=0x143859:size=640x360:rate=30:duration=6[bg];"
                       "testsrc2=size=280x240:rate=30:duration=6[fg];"
                       "[bg][fg]overlay=x='180+80*cos(2*PI*(t+0.06))':y=60")
        subprocess.run(ff + [pattern, '-f', 'lavfi', '-i',
                             'sine=frequency=440:duration=6', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                             '-c:a', 'aac', str(proj / src)], check=True)
        if case == 'warp':
            video['clips'] = [{'type': 'video', 'id': 'v', 'start': 0, 'dur': 5, 'in': 0, 'src': [src]}]
            extra = ['--clip', 'v']
    if case == 'plan':
        subprocess.run([sys.executable, '-X', 'utf8', str(TOOLS / 'smoke_plan.py'),
                        '--prepare', str(proj), '--image', str(image)], check=True)
        drive = folder / 'drive'
        (drive / 'H3_tasks' / 'inbox').mkdir(parents=True)
        extra = ['--phase', '5', '--fake-drive', str(drive)]
    if case == 'export':
        extra = ['--jobs', '1']
        timeline = proj / 'sample.test.cut.json'
        video['clips'] = [{'type': 'image', 'id': 'i', 'start': 0, 'dur': 12, 'src': 'assets/images/sample.png'}]
    timeline.write_text(json.dumps(tl, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    return timeline, extra


def stop_runner(server, project):
    # jobs.py outlives its server. Cancel unfinished mock jobs even on test failure.
    jobs = project / 'work/jobs'
    for path in jobs.glob('job_*.json'):
        job = json.loads(path.read_text(encoding='utf-8'))
        if job['state'] in ('queued', 'running', 'waiting'):
            request = urllib.request.Request(f'{server.base}/api/jobs/{path.stem}/cancel', data=b'{}',
                                             headers={'X-Mittler-Token': server.token})
            with urllib.request.urlopen(request, timeout=10) as response:
                response.read()
    deadline = time.monotonic() + 20
    while (jobs / 'runner.json').exists():
        if time.monotonic() > deadline:
            raise TimeoutError(f'ジョブ係が終了しない: {jobs}')
        time.sleep(0.2)


def run(folder, case, render_python):
    from smoke_api import Server
    timeline, extra = prepare(folder, case)
    # サーバーとフックが同じ recent.json を使い、他の試験や作業中の作品とは共有しない。
    temp = {key: str(folder) for key in ('TEMP', 'TMP', 'TMPDIR')}
    env = {'MITTLER_JOBS_IDLE': '3', 'MITTLER_PRESETS': str(folder / 'presets'), 'MITTLER_MYDRIVE': str(folder / 'drive'),
           'MITTLER_H3_ROOT': str(folder / 'drive' / 'H3_tasks'), **temp}
    server = Server(timeline, folder / 'server.log', 'http://127.0.0.1:1',
                    render_python=render_python, env_overrides=env)
    try:
        args = [server.url] + ([] if case == 'cut' else ['--timeline']) + [str(timeline)] + extra
        return subprocess.run([sys.executable, '-X', 'utf8', str(TOOLS / f'smoke_{case}.py'), *args],
                              env={**os.environ, **temp}).returncode
    finally:
        try:
            if case == 'plan':
                stop_runner(server, timeline.parent)
        finally:
            server.quit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--render-python', required=True)
    parser.add_argument('cases', nargs='*', metavar='CASE', help=', '.join(CASES))
    args = parser.parse_args()
    if set(args.cases) - set(CASES):
        parser.error('対象は ' + ', '.join(CASES))
    failed = []
    for case in args.cases or CASES:
        print('---', case, flush=True)
        with tempfile.TemporaryDirectory(prefix='mittler_editor_') as tmp:
            if run(Path(tmp), case, args.render_python):
                failed.append(case)
    print('FAIL ' + ', '.join(failed) if failed else 'ALL OK')
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
