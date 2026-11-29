#!/usr/bin/env python
# coding: utf-8
"""
GPSLogger の GPX を private へ写す -> data/gpslogger/YYYY-MM-DD.gpx

位置の記録の正本。スマホの GPSLogger が1日1ファイルで書き、Syncthing（送信のみ）が vaio の
GPSLOGGER_DIR（.env、既定 ~/gpslogger）へ同期する。日次は vaio が流す。写すのは前日まで
（理由は lib/gpslogger.py）。Dawarich へ上げるのは `dawarich.py import-routes`。

Usage:
    python scripts/gpslogger.py fetch            # 前日までの未取得・伸びたファイルを写す
    python scripts/gpslogger.py fetch --dry-run  # 写すファイルだけ出す
    python scripts/gpslogger.py check            # 同期が2時間止まっていたら HA 経由で端末のアプリを起こし、非ゼロで終わる
    python scripts/gpslogger.py check --no-revive  # 起こさず判定だけ
"""

import argparse
import datetime as dt
import logging
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from lib import gpslogger
from lib.clients import homeassistant_client as ha
from lib.utils.env import get_env
from lib.utils.private_data import ensure_dir, require_private_path

BASE_DIR = Path(__file__).parent.parent
DEST_DIR = require_private_path(BASE_DIR / 'data' / 'gpslogger')
JST = dt.timezone(dt.timedelta(hours=9))
# GPSLogger と Syncthing-Fork が入っている端末の HA の notify サービス
HA_NOTIFY_SERVICE = 'mobile_app_bv5200_pro'

log = logging.getLogger('gpslogger')


def cmd_fetch(args) -> int:
    src_dir = Path(get_env('GPSLOGGER_DIR', '~/gpslogger')).expanduser()
    if not src_dir.is_dir():
        # 同期先が無いのは vaio 以外で流したか、Syncthing の設定が壊れたか。黙って 0 にしない
        log.error('GPSLOGGER_DIR が無い: %s', src_dir)
        return 1
    pairs = gpslogger.to_copy(src_dir, DEST_DIR, dt.datetime.now(JST).date())
    log.info('GPSLogger: 写すファイル %d 件', len(pairs))
    for src, dest in pairs:
        log.info('  %s -> %s (%d KB)', src.name, dest.name, src.stat().st_size // 1024)
        if not args.dry_run:
            ensure_dir(dest.parent)
            shutil.copy2(src, dest)
    return 0


def cmd_check(args) -> int:
    src_dir = Path(get_env('GPSLOGGER_DIR', '~/gpslogger')).expanduser()
    if not src_dir.is_dir():
        log.error('GPSLOGGER_DIR が無い: %s', src_dir)
        return 1
    last = gpslogger.last_update(src_dir)
    if not gpslogger.is_stale(src_dir, dt.datetime.now(dt.timezone.utc)):
        log.info('GPSLogger: 最終同期 %s', last.astimezone(JST).strftime('%m-%d %H:%M'))
        return 0
    log.error('GPSLogger: 同期が止まっている（最終 %s）。端末の GPSLogger か Syncthing-Fork が動いていない',
              last.astimezone(JST).strftime('%m-%d %H:%M') if last else 'なし')
    if args.no_revive:
        return 1
    try:
        url, token = ha.load_settings()
        for intent in gpslogger.REVIVE_INTENTS:
            ha.notify(url, token, HA_NOTIFY_SERVICE, 'command_broadcast_intent', intent)
            log.info('  起動を送った: %s', intent['intent_package_name'])
    except Exception as exc:  # HA に届かなくても止まっていることは非ゼロで知らせる
        log.error('  起動を送れなかった: %s', exc)
    # 起こせたかは次回の check で分かる。止まっていた分は戻らないので、今回は失敗として出す
    return 1


def main() -> None:
    logging.basicConfig(level=logging.INFO, format='%(message)s', stream=sys.stderr)
    parser = argparse.ArgumentParser(description='GPSLogger の GPX')
    subparsers = parser.add_subparsers(dest='command', required=True)
    p_fetch = subparsers.add_parser('fetch', help='前日までの GPX を写す')
    p_fetch.add_argument('--dry-run', action='store_true', help='写すファイルだけ出す')
    p_fetch.set_defaults(func=cmd_fetch)
    p_check = subparsers.add_parser('check', help='同期が止まっていないか見て、止まっていたら端末のアプリを起こす')
    p_check.add_argument('--no-revive', action='store_true', help='起こさず判定だけ')
    p_check.set_defaults(func=cmd_check)
    args = parser.parse_args()
    sys.exit(args.func(args))


if __name__ == '__main__':
    main()
