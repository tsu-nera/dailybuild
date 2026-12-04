#!/usr/bin/env python
# coding: utf-8
"""
ListenBrainz CLI（fetch）

ListenBrainz の listens を取得し、data/lastfm/scrobbles.csv（dailybuild-private への
symlink）に1行=1 listen で蓄積する。スマホの Pano Scrobbler が YouTube 本体の
再生も送るので、音楽に加えて動画も「曲」として混ざる。

2026-12-01 までは Last.fm から取っていたが、Last.fm API の読み出しが Pro 必須になったので
ListenBrainz に替えた。表と列はそのまま続けている（12-01 から ListenBrainz を設定するまでの分は無い）。

Usage:
    python scripts/listenbrainz.py fetch           # CSV の最新から LOOKBACK_DAYS 遡って取り直す（CSV が空なら全期間）
    python scripts/listenbrainz.py fetch --full    # 全期間を取り直す

ユーザー名と user token は config/private/secrets.env（LISTENBRAINZ_USER / LISTENBRAINZ_TOKEN）。
"""

import argparse
import datetime as dt
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from lib.listenbrainz import client, store
from lib.utils.env import MissingEnvError

# スマホがオフラインの間に貯めた分は、再生した時刻のまま遅れて届く。
# 取りこぼさないよう、CSV の最新からこの日数だけ遡って取り直す
LOOKBACK_DAYS = 14

log = logging.getLogger('listenbrainz')


def cmd_fetch(args) -> None:
    logging.basicConfig(level=logging.INFO, format='%(message)s', stream=sys.stderr)
    try:
        user, token = client.load_credentials()
    except MissingEnvError as exc:
        sys.exit(f'⚠️ {exc}')

    last = None if args.full else store.last_uts()
    min_ts = None if last is None else last - LOOKBACK_DAYS * 86400
    if min_ts is None:
        log.info('ListenBrainz listens 取得: 全期間')
    else:
        since = dt.datetime.fromtimestamp(min_ts).astimezone().isoformat(timespec='minutes')
        log.info('ListenBrainz listens 取得: %s 以降', since)

    listens = client.fetch_listens(user, token, min_ts)
    df_new = store.build_dataframe(listens)
    if df_new.empty:
        log.info('期間内の listen は0件')
        return
    df_merged = store.save_merged(df_new)
    log.info('取得件数: %d件', len(df_new))
    log.info('保存完了: %s (総行数 %d行)', store.CSV_FILE, len(df_merged))


def main() -> None:
    parser = argparse.ArgumentParser(description='ListenBrainz CLI')
    subparsers = parser.add_subparsers(dest='command', required=True)

    p_fetch = subparsers.add_parser('fetch', help='listens を CSV に取り込む')
    p_fetch.add_argument('--full', action='store_true', help='全期間を取り直す')
    p_fetch.set_defaults(func=cmd_fetch)

    args = parser.parse_args()
    args.func(args)


if __name__ == '__main__':
    main()
