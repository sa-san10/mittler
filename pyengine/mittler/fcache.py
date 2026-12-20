"""描いた絵をコマごとにディスクにためる（2026-11-16）。書き出したあとのプレビューや、Blender の描画が終わった区間を、
毎回描き直さずにためた絵で出すため。捨てる範囲は「直したクリップの区間だけ」。

- ためる：書き出しの区間（__main__.segment）・編集画面のプレビューの描画サーバー（serve.py）・裏で先に描く係（bake.py）が、本番の品質で描いたコマを
  作品の `work/cache/frames/<鍵の頭 2 字>/<鍵>.png`（等倍・劣化なし）と `<鍵>.p.jpg`（プレビュー用の小さな JPEG）に。
  読む：描画サーバー（描く前に同じ鍵の絵があればそれ）・書き出し（差分書き出し：同じ鍵の PNG があれば描かずに使う。絵は描いたものとビット単位で同じ）・
  編集画面の ▶（ためた区間は小さな JPEG を流す。サーバーの /api/cframe）。
- 鍵（key）は、そのコマの絵に効くものから作る。どれかが変われば別の鍵（＝描き直す）。ほかの区間の直しでは変わらない：
  - 全体：大きさ・fps・長さ・settings（cache を除く）・meta（拍・カット・区切り…）・映像のトラックの並び・タイムラインの頭の値（tracks・preview のほか）。
  - そのコマの前後 PAD 秒にかかるクリップ（映像・🎬・エフェクト・字幕・音。トラックの id と 👁 も）の中身と、それが指すファイル・フォルダの更新時刻。
    カットがあれば、そのカットと前後のカットの映像のクリップも（切り替えが前後の場面を描くため）。
  - かかっているエフェクトのコード（effects/<名前>.py と、それが import する作品のエフェクト）と、effects/ の下のフォルダ（_lib など）の全部のファイル。
    エフェクトのコードが `clips_of('名前')` を読む・`CACHE_READS = ['名前', …]` と書いてあるなら、その名前のクリップ全部も。
    ほかの時刻のカメラ（`camera_at`）を読む・`CACHE = 'all'` と書いてあるなら、映像に効くクリップ全部を鍵に入れる（広めに捨てる）。
    タイムラインそのもの（`.tl`）・`clips_of(変数)` は、そのコマの時刻のクリップを探すのがふつうなので、前後 PAD 秒のクリップで足りるとみなす。
    `source_time`（コマ止めなど）を持つエフェクトがあれば、映像のクリップ全部も。
  - Blender の 3D のクリップは、そのコマのためた絵のファイルの更新時刻（描き直したら変わる）。
- ためないもの：ドラフト（ctx.draft）・Blender の下描きを使ったコマ・マスター（倍率・fps・素材の差し替え）・書き出しで字幕（ASS）を後で焼く区間・
  settings.cache.frames が false の作品。上限は settings.cache.frames_gb（既定 FRAMES_GB。こえたら古いものから消す）。
- エンジンの描き方を変えて絵が変わるときは VERSION を上げる（全部描き直しになる）。
"""
import hashlib
import json
import os
import re
import threading
import time
from bisect import bisect_left, bisect_right
from contextlib import contextmanager
from itertools import accumulate
from pathlib import Path

import numpy as np

from .names import cache_root

VERSION = 3        # 3：同じトラック内の合成順・clips_of の依存先・場面の延長を区別する
PAD = 2.0          # そのコマの前後、これだけ秒の中にかかるクリップを鍵に入れる（前後のコマを読むエフェクトのため）
PREVIEW_W, PREVIEW_Q = 960, 85   # プレビュー用の JPEG の幅の上限と品質
FRAMES_GB = 40     # ためる上限の既定（settings.cache.frames_gb）。FHD の PNG で 1 コマ 3〜5 MB（3 分の作品で 20〜25 GB）
KEEP_FREE_GB = 20  # ディスクの空きがこれを切りそうなら、上限を半分にして消す
VISUAL = ('video', 'plan', 'effect', 'subtitle', 'tts', 'audio')
SOUND = ('tts', 'audio')  # 音のクリップは絵に効かない（タイムラインそのものを読むエフェクトのときだけ鍵に入れる）
_lock = threading.Lock()


def canon(v):
    """鍵のための形：整数の値の小数（3.0）を整数（3）に（編集画面の JS が保存すると 3.0 が 3 になるため。blender._canon と同じ）"""
    if isinstance(v, dict):
        return {k: canon(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [canon(x) for x in v]
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


def _h(obj):
    return hashlib.sha1(json.dumps(canon(obj), sort_keys=True, ensure_ascii=False, default=str).encode('utf-8')).hexdigest()


def enabled(eng, draft_ok=False):
    """この描き方の絵をためてよいか（本番の品質・タイムラインの大きさと fps・素材の差し替えなし）。draft_ok：ドラフトでも（読むだけ）"""
    if (eng.settings.get('cache') or {}).get('frames') is False:
        return False
    return ((draft_ok or not eng.draft) and eng.scale == 1 and eng.fps == eng.tl_fps and not eng.src_map and not eng.clip_src_map)


def folder(eng):
    return cache_root(eng.dir) / eng.scope / 'cache' / 'frames'  # ふつうは作品の work/。PC の設定 mittler.cache.dir があればその下（names.py）


def _stat(p, memo=None):
    if memo is not None:
        ps = str(p)
        if ps in memo:
            return memo[ps]
        try:
            st = os.stat(ps)
            v = [st.st_mtime_ns, st.st_size]
        except OSError:
            v = None
        memo[ps] = v
        return v
    try:
        st = os.stat(p)
        return [st.st_mtime_ns, st.st_size]
    except OSError:
        return None


@contextmanager
def batch(eng):
    """バッチ処理（書き出し区間・bake・cachemap）中に os.stat 結果と lib 署名をメモ化して FS オーバーヘッドを大幅削減"""
    prev = getattr(eng, '_fcache_memo', None)
    memo = {} if prev is None else prev
    eng._fcache_memo = memo
    try:
        yield
    finally:
        eng._fcache_memo = prev


class _TrackWindows:
    """開始時刻順の候補を絞る。長いクリップの途中に短いものが重なっても取りこぼさない。"""

    def __init__(self, clips):
        self.clips = sorted(clips, key=lambda x: x[0])
        self.starts = [x[0] for x in self.clips]
        self.ends = list(accumulate((x[1] for x in self.clips), max))

    def overlapping(self, start, end):
        right = bisect_left(self.starts, end)
        left = bisect_right(self.ends, start, 0, right)
        return [x for x in self.clips[left:right] if x[1] > start]


class _Index:
    """タイムラインを読んだときに 1 回作る（Engine.load のたびに作り直す）"""

    def __init__(self, eng):
        self.eng = eng
        tl = eng.tl
        top = {k: v for k, v in tl.items() if k not in ('tracks', 'preview', 'settings')}
        settings = {k: v for k, v in (tl.get('settings') or {}).items() if k != 'cache'}
        tracks = [tr for tr in tl.get('tracks', []) if tr.get('kind') in VISUAL]
        order = [[tr.get('id'), tr.get('kind'), bool(tr.get('hidden'))] for tr in tracks if tr.get('kind') not in SOUND]
        root = eng.root.resolve()
        self.root_dirs = {str(root), *(str(q) for q in root.parents)}
        self.gfiles = sorted(self._files({'top': top, 'settings': settings}))
        self.gsig = _h({'v': VERSION, 'top': top, 'settings': settings, 'order': order})
        self.clips = []  # (start, end, kind, effect, cut, hash, files)
        self.scene = []
        self.windows = []
        self.cut_labels = [str(c.get('label')) for c in eng.cuts]
        self.cut_indices = {}
        for i, label in enumerate(self.cut_labels):
            self.cut_indices.setdefault(label, i)  # 同じラベルがあれば先頭
        self.cut_videos = {}
        self.blender_clips = [c for c in eng.effect_clips if c.get('effect') == 'blender3d']
        for tr in tracks:
            if tr.get('hidden'):
                continue
            first = len(self.clips)
            for c in tr.get('clips', []):
                try:
                    s, d = float(c.get('start', 0)), float(c.get('dur', 0))
                except (TypeError, ValueError):
                    s, d = 0.0, float('inf')
                eff = c.get('effect') or ('subtitle' if tr.get('kind') == 'subtitle' else None)
                self.clips.append((s, s + d, tr.get('kind'), eff, c.get('cut'), _h({'track': tr.get('id'), 'clip': c}), sorted(self._files(c))))
                if tr.get('kind') in ('video', 'plan') and c.get('cut') is not None:
                    self.cut_videos.setdefault(str(c['cut']), []).append(self.clips[-1])
                if eng.has_scene and tr.get('kind') == 'effect' and not c.get('disabled') and eng._stage(eff) == 'scene':
                    self.scene.append((c, self.clips[-1]))
            if tr.get('kind') not in SOUND and len(self.clips) > first:
                self.windows.append((tr['kind'], _TrackWindows(self.clips[first:])))
        self.order = {x[5]: i for i, x in enumerate(self.clips)}
        self.all_sig = _h([x[5] for x in self.clips])
        self.all_files = sorted({f for x in self.clips for f in x[6]})
        self.all_sig_nosub = _h([x[5] for x in self.clips if x[2] != 'subtitle'])
        self.all_files_nosub = sorted({f for x in self.clips if x[2] != 'subtitle' for f in x[6]})
        self._fx = {}
        fx = eng.dir / 'effects'
        self.mods = {}  # 作品のエフェクトの下のフォルダの .py（_lib など）：名前 → パス
        self.lib = []
        if fx.is_dir():
            def _walk_fx(d):
                try:
                    with os.scandir(d) as it:
                        ents = list(it)
                except OSError:
                    return
                for e in ents:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if e.name != '__pycache__':
                                _walk_fx(e.path)
                        elif e.is_file(follow_symlinks=False) and Path(d) != fx:
                            self.lib.append(e.path)
                            if e.name.endswith('.py'):
                                self.mods.setdefault(Path(e.name).stem, Path(e.path))
                    except OSError:
                        pass
            _walk_fx(fx)
            self.lib.sort()

    def _files(self, v):
        """値の中の、作品の root の下に実在するファイル・フォルダを指す文字列（serve.media_files の walk と同じ考え。フォルダはマスクの置き場など）"""
        out, root = set(), self.eng.root
        top = self.root_dirs  # 作品の根とその上のフォルダは入れない（タイムラインの "root": "." など。
        # フォルダの更新時刻は、書き出しのファイルができるだけで変わる）

        def walk(x, depth=0):
            if isinstance(x, str):
                if 0 < len(x) < 300 and '\n' not in x and ('.' in x or '/' in x):
                    try:
                        p = root / x
                        if p.exists() and not (p.is_dir() and str(p.resolve()) in top):
                            out.add(str(p))
                            if p.suffix.lower() in ('.html', '.htm') and p.is_file():  # HTML のレイヤーのページ：フォルダの中身と vendor/（htmllayer.page_files）
                                from .htmllayer import page_files
                                out.update(str(q) for q in page_files(p))
                    except (OSError, ValueError):
                        pass
            elif depth < 8 and isinstance(x, dict):
                for y in x.values():
                    walk(y, depth + 1)
            elif depth < 8 and isinstance(x, list):
                for y in x[:500]:
                    walk(y, depth + 1)
        walk(v)
        return out

    def fx(self, name, memo=None):
        """エフェクトのコードの印と、読むもの：(印, 'all'＝映像に効くもの全部 | None, clips_of で読む名前の集まり | '*', source_time を持つか)"""
        p = self.eng.dir / 'effects' / f'{name}.py'
        got = self._fx.get(name)
        if got and all(_stat(q, memo) == s for q, s in got[0]):  # 読み込む部品も含めて変わっていない
            return got[1]
        seen, todo, sigs, src = set(), [p], [], []
        while todo:
            q = todo.pop()
            if str(q) in seen:
                continue
            seen.add(str(q))
            sigs.append([str(q), _stat(q, memo)])
            try:
                s = q.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            src.append(s)
            for m in re.findall(r'^\s*(?:from|import)\s+([A-Za-z_]\w*)', s, re.M):
                for cand in (self.eng.dir / 'effects' / f'{m}.py', self.mods.get(m)):
                    if cand is not None and Path(cand).is_file():
                        todo.append(Path(cand))
        text = '\n'.join(src)
        # ほかの時刻のカメラ（camera_at）を読む・エフェクトが CACHE = 'all' と書いた：映像に効くもの全部。
        # タイムラインそのもの（.tl）・clips_of(変数)・scene_frame は、そのコマの時刻のクリップを探すのがふつうなので、前後 PAD 秒のクリップで足りるとみなす
        # （遠くのクリップを読むなら、エフェクトに CACHE_READS = ['名前', …] か CACHE = 'all' を書く。docs/エフェクトの書き方.md）
        wide = 'all' if re.search(r'camera_at|^CACHE\s*=\s*[\'"]all[\'"]', text, re.M) else None
        names = set(re.findall(r"clips_of\(\s*['\"]([\w-]+)['\"]", text))
        for m in re.findall(r'^CACHE_READS\s*=\s*[\[(]([^\])]*)[\])]', text, re.M):
            names.update(re.findall(r"['\"]([\w-]+)['\"]", m))
        info = (_h(sorted(sigs, key=lambda x: x[0])), wide, names, bool(re.search(r'def\s+source_time\b', text)))
        self._fx[name] = ([(q, s) for q, s in sigs], info)
        return info

    def key(self, t):
        eng = self.eng
        memo = getattr(eng, '_fcache_memo', None)
        no_ass = bool(getattr(eng, 'ass_mode', False) and not getattr(eng, 'ass_burn', True))
        w0, w1 = t - PAD, t + PAD
        sel = []
        for kind, windows in self.windows:
            if not no_ass or kind != 'subtitle':
                sel.extend(windows.overlapping(w0, w1))
        if eng.cuts:  # そのカットと前後のカットの映像（切り替え・コマ止めがカットの頭まで戻る）
            i = self.cut_indices.get(str(eng.cut_at(t)['label']), 0)
            for label in set(self.cut_labels[max(0, i - 1):i + 2]):
                sel.extend(self.cut_videos.get(label, ()))
        if self.scene:  # カットの最後の映像が表示され続ける場合、同じ端の scene も区間外までかかる
            label = str(eng.cut_at(t)['label'])
            video = eng._pick_clip(t, label)
            sel += [x for clip, x in self.scene if eng.scene_active(clip, t, label, video)]
        wide, more, codes = False, set(), []
        effects = {x[3] for x in sel if x[3]}
        for name in sorted(effects):
            code, w, names, st = self.fx(name, memo)
            codes.append([name, code])
            if name == 'html':  # HTML のレイヤーの下地（時刻と乱数を決める。pyengine/mittler/html_runtime.js）
                from .htmllayer import RUNTIME
                codes.append(['html_runtime', _stat(RUNTIME, memo)])
            if w or names == '*':
                wide = wide or bool(w)
                if names == '*':
                    more.update(x[3] for x in self.clips if x[3] and (not no_ass or x[2] != 'subtitle'))
            else:
                more.update(names)
            if st:  # コマ止め（source_time）：映像の時刻が前に戻る
                sel += [x for x in self.clips if x[2] in ('video', 'plan')]
        if more:  # 近くに同名のクリップがある場合も、離れた依存先を省かない
            sel += [x for x in self.clips if x[3] in more and (not no_ass or x[2] != 'subtitle')]
        for name in sorted(more - effects):
            if (eng.dir / 'effects' / f'{name}.py').is_file():
                codes.append([name, self.fx(name, memo)[0]])
        if wide:
            hashes = [self.all_sig_nosub] if no_ass else [self.all_sig]
            files = self.all_files_nosub if no_ass else self.all_files
        else:
            # 重複した選択だけ除き、タイムライン上の相対順を保つ。範囲外への挿入は影響しない。
            selected = {x[5] for x in sel}
            if len(self.order) == len(self.clips) and len(selected) < len(self.clips) // 2:
                hashes = sorted(selected, key=self.order.__getitem__)
            else:  # 同一内容が複数ある場合は個数も保つ。広い範囲なら全体から拾う方が安い
                hashes = [x[5] for x in self.clips if x[5] in selected]
            files = sorted({f for x in sel for f in x[6]})
        bl = self._blender(t)
        if bl is False:
            return None
        lib_sig = memo.get('__lib_sig__') if memo is not None else None
        if lib_sig is None:
            lib_sig = [[p, _stat(p, memo)] for p in self.lib]
            if memo is not None:
                memo['__lib_sig__'] = lib_sig
        obj = {'n': int(round(t * eng.fps)), 'g': self.gsig, 'c': hashes, 'fx': codes, 'lib': lib_sig,
               'f': [[p, _stat(p, memo)] for p in list(self.gfiles) + list(files)], 'bl': bl}
        if no_ass:
            obj['no_ass'] = 1  # ASS 後焼き用の字幕抜きキャッシュ（プレビューの字幕入りキャッシュと別鍵で管理）
        return _h(obj)

    def _blender(self, t):
        """そのコマにかかる Blender の 3D のクリップの、ためた絵のファイルの更新時刻（描き直したら変わる）。描き方が決められなければ False（ためない）"""
        out = []
        for c in self.blender_clips:
            if not (float(c['start']) <= t < float(c['start']) + float(c['dur'])):
                continue
            try:
                from . import blender
                sp, d = blender.spec(self.eng, c, 'full')
                f = blender.frame_file(d, blender.frame_no(self.eng, c, t))
                out.append([c.get('id'), d.name, _stat(f)])
            except Exception:  # noqa: BLE001  Blender が無いなど
                return False
        return out


def key(eng, t, draft_ok=False):
    """時刻 t のコマの鍵（ためない描き方なら None）。draft_ok：ドラフトの描き方でも鍵を作る（ためた本番の絵を読むだけ。ドラフトの書き出し・プレビュー）"""
    if not enabled(eng, draft_ok):
        return None
    idx = getattr(eng, '_fcache_idx', None)
    if idx is None or idx.eng is not eng or getattr(eng, '_fcache_tl', None) is not eng.tl:
        idx = _Index(eng)
        eng._fcache_idx, eng._fcache_tl = idx, eng.tl
    try:
        return idx.key(t)
    except Exception:  # noqa: BLE001  鍵が作れない（読めないエフェクトなど）：ためない
        return None


def path_of(eng, k):
    """劣化なしの絵（PNG。書き出しにも使う）"""
    return folder(eng) / k[:2] / f'{k}.png'


def preview_of(eng, k):
    """プレビュー用の小さな JPEG（幅 PREVIEW_W まで。編集画面が ▶ でためた絵を流すとき、サーバーがそのまま渡す）"""
    return folder(eng) / k[:2] / f'{k}.p.jpg'


def _cv2():
    try:
        import cv2
        return cv2
    except ImportError:
        return None


def _read_png(p):
    cv2 = _cv2()
    if cv2 is not None:
        a = cv2.imread(str(p), cv2.IMREAD_COLOR)
        if a is None:
            raise OSError(f'読めない {p}')
        return np.ascontiguousarray(a[..., ::-1])
    from PIL import Image
    with Image.open(p) as im:
        return np.asarray(im.convert('RGB'))


def has(eng, t, draft_ok=False):
    """時刻 t の絵がためてあるか（鍵, ある）"""
    k = key(eng, t, draft_ok)
    return k, bool(k) and path_of(eng, k).is_file()


def get(eng, t, draft_ok=False, k=None):
    """ためた絵（uint8 H×W×3）と鍵。無ければ (None, 鍵)"""
    k = k if k is not None else key(eng, t, draft_ok)
    if k is None:
        return None, None
    p = path_of(eng, k)
    if not p.is_file():
        return None, k
    try:
        img = _read_png(p)
        try:
            os.utime(p)  # 使った印（上限をこえたとき、古いものから消す）
        except OSError:
            pass
        if img.shape[:2] != (eng.H, eng.W):
            return None, k
        return img, k
    except OSError:
        return None, k


_puts = [0]


def _write(tmp, img, kind):
    a = np.ascontiguousarray(img, dtype=np.uint8)
    cv2 = _cv2()
    if kind == 'png':
        if cv2 is not None:
            ok, buf = cv2.imencode('.png', a[..., ::-1], [cv2.IMWRITE_PNG_COMPRESSION, 1])  # 速さ優先の圧縮（劣化なし）
            if not ok:
                raise OSError('PNG にできない')
            tmp.write_bytes(buf.tobytes())
        else:
            from PIL import Image
            Image.fromarray(a).save(tmp, 'PNG', compress_level=1)
        return
    h, w = a.shape[:2]
    if w > PREVIEW_W:
        nh = max(2, int(round(h * PREVIEW_W / w)))
        if cv2 is not None:
            a = cv2.resize(a, (PREVIEW_W, nh), interpolation=cv2.INTER_AREA)
        else:
            from PIL import Image
            a = np.asarray(Image.fromarray(a).resize((PREVIEW_W, nh), Image.BILINEAR))
    if cv2 is not None:
        ok, buf = cv2.imencode('.jpg', np.ascontiguousarray(a[..., ::-1]), [cv2.IMWRITE_JPEG_QUALITY, PREVIEW_Q])
        if not ok:
            raise OSError('JPEG にできない')
        tmp.write_bytes(buf.tobytes())
    else:
        from PIL import Image
        Image.fromarray(a).save(tmp, 'JPEG', quality=PREVIEW_Q)


class AsyncWriter:
    """書き出し・bake の PNG + .p.jpg 保存をバックグラウンドスレッドへ逃がし、描画ループを止めない。close() で全コマの書き込み完了を保証"""

    def __init__(self, max_pending=4):
        import queue
        self._q = queue.Queue(maxsize=max(1, int(max_pending)))
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    def _run(self):
        while True:
            item = self._q.get()
            if item is None:
                return
            eng, t, img, k = item
            try:
                put(eng, t, img, k=k, _trusted=True)
            except Exception:
                pass

    def submit(self, eng, t, img, k=None):
        if getattr(eng, 'used_draft', False):
            return False
        k = k or key(eng, t)
        if k is None:
            return False
        self._q.put((eng, t, img, k))
        return True

    def close(self):
        if self._t is not None:
            self._q.put(None)
            self._t.join()
            self._t = None


def put(eng, t, img, k=None, _trusted=False):
    """描いたコマ（uint8 H×W×3）をためる（劣化なしの PNG と、プレビュー用の小さな JPEG）。鍵は描いたあとに作る（Blender の絵ができてから）"""
    if not _trusted and getattr(eng, 'used_draft', False):
        return False
    k = k or key(eng, t)
    if k is None:
        return False
    p, pv = path_of(eng, k), preview_of(eng, k)
    no_ass = bool(getattr(eng, 'ass_mode', False) and not getattr(eng, 'ass_burn', True))
    targets = ((p, 'png'),) if no_ass else ((pv, 'jpg'), (p, 'png'))  # 字幕抜きキャッシュはプレビュー表示しないため PNG のみ保存
    if all(dst.is_file() for dst, _ in targets):
        return True
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        for dst, kind in targets:  # PNG（あるかどうかの印）を後に置く
            if dst.is_file():
                continue
            tmp = dst.with_name(f'{dst.name}.{os.getpid()}.{threading.get_ident()}.part')
            try:
                _write(tmp, img, kind)
                os.replace(tmp, dst)
            except OSError:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                return False
    except OSError:
        return False
    with _lock:
        _puts[0] += 1
        n = _puts[0]
    if n % 300 == 0:
        _maybe_trim(eng)
    return True


_TRIM_COOLDOWN = 60.0  # 複数プロセスが同時に trim() を連打しないための最短間隔（秒）


def _maybe_trim(eng):
    """プロセスをまたいで短時間に trim() が重複実行されないようにしつつ上限を守る"""
    mark = folder(eng) / '.trim_ts'
    now = time.time()
    try:
        if mark.is_file() and now - mark.stat().st_mtime < _TRIM_COOLDOWN:
            return 0
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_bytes(b'')
    except OSError:
        pass
    return trim(eng)


def _scan(eng):
    """ためた絵のファイル（(Path, name, mtime_ns, size)）を os.scandir で高速に列挙"""
    base = folder(eng)
    try:
        subs = list(os.scandir(base))
    except OSError:
        return
    for sub in subs:
        if not sub.is_dir(follow_symlinks=False):
            continue
        try:
            with os.scandir(sub.path) as it:
                for e in it:
                    if not e.is_file(follow_symlinks=False):
                        continue
                    try:
                        st = e.stat(follow_symlinks=False)
                        yield Path(e.path), e.name, st.st_mtime_ns, st.st_size
                    except OSError:
                        pass
        except OSError:
            pass


def _files(eng):
    """ためた絵のファイル（PNG・小さな JPEG・前の版の JPEG・書きかけ）"""
    return [p for p, _, _, _ in _scan(eng)]


def trim(eng):
    """上限（settings.cache.frames_gb、既定 FRAMES_GB）をこえたら、使っていない古いものから消す。ディスクの空きが KEEP_FREE_GB を切りそうなときも"""
    try:
        cap = float((eng.settings.get('cache') or {}).get('frames_gb', FRAMES_GB)) * (1 << 30)
    except (TypeError, ValueError):
        cap = FRAMES_GB * (1 << 30)
    try:
        import shutil
        free = shutil.disk_usage(folder(eng)).free
        if free < KEEP_FREE_GB * (1 << 30):
            cap = 0.5 * cap
    except OSError:
        pass
    groups = {}
    stale_before = time.time_ns() - 600_000_000_000  # 10 分以上放置された .part は掃除
    for p, name, mt, sz in _scan(eng):
        if name.endswith('.part'):
            if mt < stale_before:
                try:
                    p.unlink()
                except OSError:
                    pass
            continue
        g = groups.setdefault(name.split('.')[0], [0, 0, []])
        if mt > g[0]:
            g[0] = mt
        g[1] += sz
        g[2].append(p)
    total = sum(g[1] for g in groups.values())
    if total <= cap:
        return 0
    n = 0
    for _, size, ps in sorted(groups.values(), key=lambda g: g[0]):
        for p in ps:
            try:
                p.unlink()
            except OSError:
                pass
        total -= size
        n += 1
        if total <= cap * 0.9:
            break
    return n


def clear(eng):
    """ためた絵を全部消す（API frame-cache clear）。消したコマの数"""
    n = 0
    for p in _files(eng):
        try:
            p.unlink()
            n += p.suffix == '.png'
        except OSError:
            pass
    return n


def stats(eng):
    n, size = 0, 0
    for p in _files(eng):
        st = _stat(p)
        if st:
            n += p.suffix == '.png'
            size += st[1]
    return {'frames': n, 'bytes': size, 'dir': str(folder(eng)), 't': time.time()}
