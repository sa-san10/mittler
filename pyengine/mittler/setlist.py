"""Ordered program export. Keep the encoded picture and concatenate frame-aligned PCM."""
import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import wave
from fractions import Fraction
from pathlib import Path

from .i18n import t
from .export_lock import add_options, exporting
from .timing import boundary, frame_rate, movie_clock, video_concat

RATE = 48000


def part_audio(inputs, dest, frames, fps):
    samples = boundary(frames, fps, RATE)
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


def verify(path, frames, fps, scene=None):
    raw = subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                                   '-show_entries', 'stream=nb_frames,duration_ts,time_base,duration', '-of', 'json', str(path)])
    streams = json.loads(raw).get('streams', [])
    stream = streams[0] if streams else {}
    rate = frame_rate(fps)
    expected = frames / rate
    actual = stream.get('nb_frames', '?')
    try:
        seconds = int(stream['duration_ts']) * Fraction(stream['time_base'])
    except (KeyError, ValueError, TypeError, ZeroDivisionError):
        seconds = Fraction(stream['duration']) if stream.get('duration') not in (None, 'N/A') else None
    diff = seconds - expected if seconds is not None else None
    if str(actual) != str(frames) or diff is None or abs(diff * rate) > Fraction(1, 10):
        raise ValueError(t('py.setlist.timing', name=f'{scene} ({path.name})' if scene else path.name,
                           frames=frames, actual=actual, expected=f'{float(expected):.6f}',
                           seconds=f'{float(seconds):.6f}' if seconds is not None else '?',
                           ms=f'{float(diff * 1000):+.6f}' if diff is not None else '?',
                           delta=f'{float(diff * rate):+.6f}' if diff is not None else '?'))


def write_audio(dest, work, parts, fps):
    # 端数のある fps では、同じジングルでも配置により 1 サンプル長く／短くなる。
    # PCM を直接渡し、長い番組でも全体の WAV をメモリやディスクに作らない。
    total = last = 0
    for idx, frames in parts:
        total += frames
        end = boundary(total, fps, RATE)
        left = end - last
        with wave.open(str(work / f'{idx}.wav'), 'rb') as pcm:
            if (pcm.getframerate(), pcm.getnchannels(), pcm.getsampwidth()) != (RATE, 2, 2):
                raise ValueError(f'{idx}.wav：48 kHz stereo PCM 16-bit')
            while left:
                data = pcm.readframes(min(left, 65536))
                if not data:
                    if left > 1:
                        raise ValueError(f'{idx}.wav：{left} samples missing')
                    dest.write(bytes(4))
                    break
                dest.write(data)
                left -= len(data) // 4
        last = end


def assemble(work, scenes, order, fps):
    parts = [scenes[path][:2] for path in order]
    total = sum(n for _, n in parts)
    vin, copy = video_concat(work / 'video.txt', ((f'{i}.mp4', n) for i, n in parts), fps)
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', *vin,
           '-f', 's16le', '-ar', str(RATE), '-ac', '2', '-i', 'pipe:0',
           '-map', '0:v:0', '-map', '1:a:0', *copy, *movie_clock(fps, RATE),
           '-c:a', 'aac', '-b:a', '256k', '-movflags', '+faststart', 'program.mp4']
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, cwd=work) as proc:
        with proc.stdin:
            write_audio(proc.stdin, work, parts, fps)
        if proc.wait():
            raise subprocess.CalledProcessError(proc.returncode, cmd)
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
    add_options(ap)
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
        with exporting(a, scenes), tempfile.TemporaryDirectory(prefix='mittler_program_', dir=dest.parent) as tmp:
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
                verify(part, count, fps, path.name)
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
    except (OSError, ValueError, wave.Error, subprocess.CalledProcessError) as err:
        sys.exit(f'setlist: {err}')
