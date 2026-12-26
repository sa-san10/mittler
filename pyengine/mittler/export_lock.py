"""Publish direct CLI exports to the editor. See server/export_lock.js."""
import argparse
import json
import os
import uuid
from contextlib import contextmanager
from pathlib import Path

from .names import state_dir


def add_options(parser):
    parser.add_argument('--lock', action=argparse.BooleanOptionalAction, default=True,
                        help='書き出し中に対象シーンの UI 編集をロック（既定オン）')
    parser.add_argument('--managed-lock', action='store_true', help=argparse.SUPPRESS)


@contextmanager
def exporting(args, paths):
    if args.managed_lock or getattr(args, 'setlist_part', False) or args.check:
        yield
        return
    cuts = [Path(p).resolve() for p in paths]
    folder = state_dir(cuts[0].parent) / 'export-locks'
    folder.mkdir(parents=True, exist_ok=True)
    marker = folder / (uuid.uuid4().hex + '.json')
    tmp = marker.with_suffix('.tmp')
    try:
        tmp.write_text(json.dumps(dict(pid=os.getpid(), cuts=[p.name for p in cuts], lock=args.lock)), encoding='utf-8')
        tmp.replace(marker)
        yield
    finally:
        marker.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
