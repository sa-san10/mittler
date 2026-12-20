"""Ordered program export. Keep the encoded picture and concatenate frame-aligned PCM."""
import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

RATE = 48000


def part_audio(inputs, dest, frames, fps):
    samples = round(frames * RATE / fps)
    subprocess.run(['ffmpeg', '-nostdin', '-y', '-v', 'error', *inputs, '-map', '0:a:0',
                    '-af', f'aresample={RATE},apad,atrim=end_sample={samples}',
                    '-ac', '2', '-c:a', 'pcm_s16le', str(dest)], check=True)


def read_program(source):
    if not source.name.lower().endswith('.setlist.json'):
        raise ValueError('入力は *.setlist.json を指定してください')
    data = json.loads(source.read_text(encoding='utf-8-sig'))
    items = data.get('items') if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        raise ValueError('items にはシーンを1件以上並べてください')
    scenes, order, spec = {}, [], None
    for i, item in enumerate(items, 1):
        name = item.get('cut') if isinstance(item, dict) else item
        if (not isinstance(name, str) or not name.lower().endswith('.cut.json')
                or any(c in name for c in '/\\:\0') or Path(name).name != name):
            raise ValueError(f'items[{i-1}] の cut は同じフォルダの *.cut.json を指定してください')
        path = (source.parent / name).resolve(strict=True)
        if path.parent != source.parent or not path.is_file() or not path.name.lower().endswith('.cut.json'):
            raise ValueError(f'作品の外の参照または不正なファイル：{name}')
        order.append(path)
        if path in scenes:
            continue
        raw = path.read_bytes()
        try:
            tl = json.loads(raw.decode('utf-8'))
            if not str(tl.get('format', '')).startswith(('mittler/py', 'claude-cut/py')):
                raise ValueError('対応していないタイムライン形式です')
            w, h, fps, duration = (tl[k] for k in ('width', 'height', 'fps', 'duration'))
            if not all(type(v) is int and v > 0 and v % 2 == 0 for v in (w, h)):
                raise ValueError('width と height は正の偶数')
            if not all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in (fps, duration)):
                raise ValueError('fps と duration は正の数')
            frames = round(duration * fps)
            if not frames or not isinstance(tl['tracks'], list):
                raise ValueError('1コマ以上の長さと tracks の配列が必要です')
            video = ((tl.get('settings') or {}).get('export') or {}).get('video') or {}
            current = (w, h, fps, video.get('colors'))
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as err:
            raise ValueError(f'{name}：{err}') from err
        if spec and current != spec:
            raise ValueError(f'{name}：幅・高さ・fps・色設定を統一してください（{current} / {spec}）')
        spec = current
        scenes[path] = (len(scenes), frames, raw)
    return scenes, order, spec[2]


def verify(path, frames, fps):
    raw = subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                                   '-show_entries', 'stream=nb_frames,duration', '-of', 'json', str(path)])
    streams = json.loads(raw).get('streams', [])
    if not streams:
        raise ValueError(f'{path.name}：映像がありません')
    stream = streams[0]
    if int(stream.get('nb_frames', -1)) != frames or abs(float(stream.get('duration', 0)) * fps - frames) > 0.1:
        raise ValueError(f'{path.name}：フレーム数または長さが予定と違います')


def assemble(work, scenes, order, fps):
    # 固定の相対名だけをリストに書く。時刻の丸めは累積コマ数を基準にする。
    videos, audio = [], []
    total, us = 0, 0
    for path in order:
        idx, count, _ = scenes[path]
        total += count
        end = round(total * 1_000_000 / fps)
        videos.append(f'file {idx}.mp4\nduration {(end-us)/1_000_000:.6f}\n')
        audio.append(f'file {idx}.wav\n')
        us = end
    (work / 'video.txt').write_text(''.join(videos), encoding='ascii')
    (work / 'audio.txt').write_text(''.join(audio), encoding='ascii')
    samples = round(total * RATE / fps)
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror',
                    '-f', 'concat', '-i', 'video.txt', '-f', 'concat', '-i', 'audio.txt',
                    '-map', '0:v:0', '-map', '1:a:0', '-c:v', 'copy',
                    # x264 は1コマのシーンと B フレームのあるシーンで復号の先行量が異なる。
                    # 表示時刻は維持し、復号時刻だけ全体を通して2コマ先行でそろえる。
                    '-bsf:v', 'setts=pts=PTS:dts=(N-2)*DURATION',
                    '-af', f'asetpts=N/SR/TB,apad,atrim=end_sample={samples}',
                    '-c:a', 'aac', '-b:a', '256k', '-movflags', '+faststart', 'program.mp4'],
                   check=True, cwd=work)
    verify(work / 'program.mp4', total, fps)


def render_scene(path, part, jobs, cancel):
    cmd = [sys.executable, '-X', 'utf8', '-B', '-m', 'mittler', 'video',
           str(path), str(part), '--jobs', str(jobs), '--setlist-part', '--cancel-ready']
    with subprocess.Popen(cmd, cwd=Path(__file__).resolve().parents[1]) as child:
        while True:
            try:
                code = child.wait(timeout=0.25 if cancel else None)
                break
            except subprocess.TimeoutExpired:
                if cancel.exists():
                    # 通常の動画描画に中止を伝え、子プロセスの片付けを待つ。
                    Path(str(part) + '.cancel').touch()
                    code = child.wait()
                    break
    if code and not (cancel and cancel.exists()):
        raise subprocess.CalledProcessError(code, cmd)


def main_setlist(args):
    ap = argparse.ArgumentParser(prog='mittler setlist')
    ap.add_argument('source', type=Path)
    ap.add_argument('out', nargs='?', type=Path)
    ap.add_argument('--jobs', type=int, default=1)
    ap.add_argument('--cancel-file', type=Path, help=argparse.SUPPRESS)
    ap.add_argument('--check', action='store_true', help='参照と映像設定を確認するだけ')
    ap.add_argument('--force', action='store_true', help='完成したときだけ既存の MP4 を置き換える')
    a = ap.parse_args(args)
    if a.jobs < 1:
        ap.error('--jobs は1以上')
    source = a.source.resolve()
    def check_cancel():
        if a.cancel_file and a.cancel_file.exists():
            print('CANCELLED', flush=True)
            sys.exit(3)

    try:
        check_cancel()
        scenes, order, fps = read_program(source)
        dest = (a.out or source.parent / 'output' / (source.name[:-len('.setlist.json')] + '.mp4')).absolute()
        if dest.suffix.lower() != '.mp4' or dest.is_symlink():
            raise ValueError('出力には通常の .mp4 ファイルを指定してください')
        frames = sum(scenes[p][1] for p in order)
        print(json.dumps(dict(items=len(order), unique=len(scenes), frames=frames, fps=fps,
                              seconds=frames/fps, output=str(dest)), ensure_ascii=False), flush=True)
        if a.check:
            return 0
        if dest.exists() and not a.force:
            raise ValueError('出力が既にあります。別名を指定するか --force を付けてください')
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='mittler_program_', dir=dest.parent) as tmp:
            work = Path(tmp)
            for path, (idx, count, raw) in scenes.items():
                check_cancel()
                part = work / f'{idx}.mp4'
                print(f'SCENE {idx+1}/{len(scenes)} {path.name}', flush=True)
                if path.read_bytes() != raw:
                    raise ValueError(f'構成確認後に変更されました：{path.name}')
                render_scene(path, part, a.jobs, a.cancel_file)
                check_cancel()
                if path.read_bytes() != raw:
                    raise ValueError(f'描画中に変更されました：{path.name}')
                verify(part, count, fps)
            check_cancel()
            print('CONCAT', flush=True)
            assemble(work, scenes, order, fps)
            check_cancel()
            result = work / 'program.mp4'
            if a.force:
                os.replace(result, dest)
            elif os.name == 'nt':
                os.rename(result, dest)
            else:
                os.link(result, dest)
        print(f'wrote {dest}', flush=True)
    except (OSError, ValueError, subprocess.CalledProcessError) as err:
        sys.exit(f'setlist: {err}')
