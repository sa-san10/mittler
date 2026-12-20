"""再生用の動画（プロキシ）を作る：小さな MP4（映像 H.264・音 AAC・頭に目次＝faststart）。
  python make_proxy.py <*.cut.json> <元の動画.mp4> [--height 540] [--format mp4|webm]
→ <プロジェクト>/work/proxy/<元の名前>.mp4 を作り、タイムラインの preview.proxy をそれに書きかえる（--no-timeline なら作るだけ）。
--height は短い辺の長さ（縦長の作品は幅がこの長さ）。
前は WebM（VP9＋Opus）だったが、作者の PC の VS Code では WebM がどれも開けず（error 4）、MP4（H.264＋AAC）は再生できたので、既定を MP4 にした（2026-11-26）。
MP4 が再生できない環境のために --format webm も残す。
"""
import argparse
import json
import os
import subprocess
import time
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pyengine'))
from mittler.names import timeline_scope

ap = argparse.ArgumentParser()
ap.add_argument('timeline')
ap.add_argument('src')
ap.add_argument('--height', type=int, default=540)
ap.add_argument('--format', choices=['mp4', 'webm'], default='mp4', help='mp4（H.264＋AAC。既定）か webm（VP9＋Opus）')
ap.add_argument('--out', default='', help='出力パスを明示（省略時は work/proxy/<元ファイル名>.<format>）')
ap.add_argument('--no-hw', action='store_true', help='ハードウェアエンコードを使わず libx264 を使う')
ap.add_argument('--no-timeline', action='store_true', help='タイムラインは書きかえない（編集画面が preview.proxy を入れる）。結果を JSON で出す')
a = ap.parse_args()
tlf = Path(a.timeline).resolve()
src = Path(a.src).resolve()
out = Path(a.out).resolve() if a.out else (tlf.parent / 'work' / timeline_scope(tlf) / 'proxy' / (src.stem + '.' + a.format))
out.parent.mkdir(parents=True, exist_ok=True)
tmp = out.with_name(out.stem + f'.part{os.getpid()}' + out.suffix)  # 拡張子はそのまま（ffmpeg が形を決める）
t0 = time.time()


def _can_remux_mp4(path, max_short):
    """すでにブラウザ再生可能な H.264 (yuv420p) + AAC（または無音）で短辺が上限以下なら無再エンコード +faststart で高速化"""
    try:
        r = subprocess.run(
            ['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type,codec_name,pix_fmt,width,height', '-of', 'json', str(path)],
            capture_output=True, text=True, timeout=15
        )
        if r.returncode != 0:
            return False
        streams = json.loads(r.stdout).get('streams') or []
        vs = [s for s in streams if s.get('codec_type') == 'video']
        aus = [s for s in streams if s.get('codec_type') == 'audio']
        if len(vs) != 1:
            return False
        v = vs[0]
        if v.get('codec_name') != 'h264' or v.get('pix_fmt') != 'yuv420p':
            return False
        w, h = int(v.get('width') or 0), int(v.get('height') or 0)
        if not w or not h or min(w, h) > max_short:
            return False
        if any(s.get('codec_name') not in ('aac',) for s in aus):
            return False
        return True
    except Exception:
        return False


def _available_encoders():
    try:
        r = subprocess.run(['ffmpeg', '-hide_banner', '-encoders'], capture_output=True, text=True, timeout=10)
        return r.stdout if r.returncode == 0 else ''
    except Exception:
        return ''


# 短い辺を --height に（横長は高さ、縦長は幅。前は高さだけで、縦長の作品は幅 304 の小さな絵になった）
scale = f"scale='if(gt(iw,ih),-2,{a.height})':'if(gt(iw,ih),{a.height},-2)'"
candidates = []
if a.format == 'mp4' and _can_remux_mp4(src, a.height):
    candidates.append(('copy', ['ffmpeg', '-v', 'error', '-y', '-i', str(src), '-c', 'copy', '-movflags', '+faststart', str(tmp)]))
elif a.format == 'mp4':
    if not a.no_hw and not os.environ.get('MITTLER_PROXY_NO_HW'):
        encs = _available_encoders()
        hw_specs = [
            ('h264_nvenc', ['-c:v', 'h264_nvenc', '-preset', 'p4', '-cq', '26', '-b:v', '0', '-pix_fmt', 'yuv420p', '-g', '24', '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart']),
            ('h264_qsv', ['-c:v', 'h264_qsv', '-preset', 'veryfast', '-global_quality', '26', '-pix_fmt', 'nv12', '-g', '24', '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart']),
            ('h264_amf', ['-c:v', 'h264_amf', '-quality', 'speed', '-rc', 'cqp', '-qp_i', '26', '-qp_p', '26', '-pix_fmt', 'yuv420p', '-g', '24', '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart']),
        ]
        for name, cargs in hw_specs:
            if name in encs:
                candidates.append((name, ['ffmpeg', '-v', 'error', '-y', '-i', str(src), '-vf', scale] + cargs + [str(tmp)]))
    sw = ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '26', '-pix_fmt', 'yuv420p', '-g', '24', '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart']
    candidates.append(('libx264', ['ffmpeg', '-v', 'error', '-y', '-i', str(src), '-vf', scale] + sw + [str(tmp)]))
else:
    codec = ['-c:v', 'libvpx-vp9', '-b:v', '0', '-crf', '36', '-deadline', 'realtime', '-cpu-used', '8', '-row-mt', '1', '-g', '24', '-c:a', 'libopus', '-b:a', '128k']
    candidates.append(('libvpx-vp9', ['ffmpeg', '-v', 'error', '-y', '-i', str(src), '-vf', scale] + codec + [str(tmp)]))

# 書き終わるまでは別の名前に書き、できてから置きかえる（作っている途中のファイルを編集画面が読むと error 4 になり、読み直さなかった。2026-11-26）
used_enc = None
try:
    last_err = None
    for idx, (name, cmd) in enumerate(candidates):
        if tmp.exists():
            tmp.unlink()
        is_last = idx == len(candidates) - 1
        r = subprocess.run(cmd, check=False, stderr=None if is_last else subprocess.DEVNULL)
        if r.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 0:
            used_enc = name
            break
        last_err = r.returncode
    if used_enc is None:
        raise subprocess.CalledProcessError(last_err or 1, candidates[-1][1])
    os.replace(tmp, out)
finally:
    if tmp.exists():
        tmp.unlink()
if a.no_timeline:
    print(json.dumps({'ok': True, 'proxy': out.relative_to(tlf.parent).as_posix(), 'bytes': out.stat().st_size, 'sec': round(time.time() - t0, 1), 'encoder': used_enc}, ensure_ascii=False))
    raise SystemExit(0)
tl = json.loads(tlf.read_text(encoding='utf-8'))
tl.setdefault('preview', {})['proxy'] = out.relative_to(tlf.parent).as_posix()
tl['preview']['proxy_note'] = f'{src.name} から作った再生用の動画（{a.format.upper()}）'
tlf.write_text(json.dumps(tl, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
print('proxy', out, f'{out.stat().st_size / 1e6:.1f} MB', f'{time.time() - t0:.0f}s')
