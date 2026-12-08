#!/usr/bin/env python
# coding: utf-8
"""
Immich（写真、#212）の CLI（upload）

upload: 手元の写真を Immich に上げる。どのホストからでも流せる。宛先は IMMICH_URL / IMMICH_API_KEY
  （config/private/secrets.env）。同じ中身は Immich が checksum で duplicate として弾くので、流し直しても増えない。
  撮影時刻は EXIF の DateTimeOriginal、無ければファイルの更新時刻。オフセットの無い時刻はこのマシンの
  タイムゾーンの現地時刻とみなし、上げた後に dateTimeOriginal をオフセット付きで入れ直す（理由は lib/immich.py）。
  Immich は mouse で動き、使わない間は mouse ごと寝ている。繋がらなければ vaio の wake-mouse で起こす。

Usage:
    python scripts/immich.py upload PHOTO.jpg [PHOTO2.jpg ...]
    python scripts/immich.py upload --dry-run ~/Downloads/*.jpg   # 撮影時刻と直すかどうかだけ出す
"""

import argparse
import logging
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

import requests

from lib.immich import ImmichClient, capture_time, read_exif_time
from lib.utils.env import require_env

# 直した時刻が asset に反映されたかを確かめる待ち時間（PUT 後の metadata 抽出は非同期）
VERIFY_TIMEOUT_SEC = 30
WAKE_HINT = 'mouse が寝ていれば起こす: ssh vaio ~/.local/bin/wake-mouse'

log = logging.getLogger('immich')


def _wait_local_time(client: ImmichClient, asset_id: str, expected: str) -> str:
    deadline = time.monotonic() + VERIFY_TIMEOUT_SEC
    while True:
        got = client.asset(asset_id)['localDateTime'][:19]
        if got == expected or time.monotonic() > deadline:
            return got
        time.sleep(2)


def upload(paths: list[Path], dry_run: bool) -> int:
    client = None if dry_run else ImmichClient(require_env('IMMICH_URL'), require_env('IMMICH_API_KEY'))
    device_id = f'dailybuild-{socket.gethostname()}'
    failed, fixed = 0, 0
    for path in paths:
        if not path.is_file():
            log.error(f'{path}: ファイルがありません')
            failed += 1
            continue
        exif = read_exif_time(path)
        if exif is None:
            # 動画・HEIC は Immich が自分で時刻を読む（ffprobe・exiftool）。こちらで入れ直さない
            at = capture_time(None, None, path.stat().st_mtime).at
            needs_fix = False
        else:
            ct = capture_time(*exif, path.stat().st_mtime)
            at, needs_fix = ct.at, ct.needs_fix
        if dry_run:
            print(f'{path}\t{at.isoformat()}\t{"fix" if needs_fix else "-"}')
            continue
        try:
            res = client.upload(path, at, device_id)
        except requests.ConnectionError:
            log.error(f'{client.url} に繋がりません。{WAKE_HINT}')
            return 1
        asset_id, status = res['id'], res['status']
        if status == 'created' and needs_fix:
            client.set_date_time_original(asset_id, at)
            expected = at.strftime('%Y-%m-%dT%H:%M:%S')
            got = _wait_local_time(client, asset_id, expected)
            if got != expected:
                log.error(f'{path}: 時刻を直せませんでした（期待 {expected}、Immich は {got}）id={asset_id}')
                failed += 1
            fixed += 1
        print(f'{status}\t{asset_id}\t{at.isoformat()}\t{path}')
    if fixed:
        client.start_storage_template_migration()
    return 1 if failed else 0


def main() -> None:
    logging.basicConfig(level=logging.INFO, format='%(message)s', stream=sys.stderr)
    parser = argparse.ArgumentParser(description='Immich CLI')
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('upload', help='写真を上げる')
    p.add_argument('paths', nargs='+', type=Path)
    p.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    sys.exit(upload(args.paths, args.dry_run))


if __name__ == '__main__':
    main()
