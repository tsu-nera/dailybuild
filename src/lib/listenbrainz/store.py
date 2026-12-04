"""
scrobble CSV の読み書き（取得元は ListenBrainz）

data/lastfm/scrobbles.csv（dailybuild-private への symlink）に1行=1 listen で積む。
2013〜2026-12-01 は Last.fm 由来の行で、Last.fm API の読み出しが Pro 必須になってからは
ListenBrainz の listens を同じ列・同じ表で続ける（ディレクトリ名は当時のまま）。
マージのキーは (uts, artist, track)。

取り直しは置換でなく upsert にする。ListenBrainz 側で listen を消しても、API に無いことは
CSV から消す根拠にしない（消したい行は手で消す）。
"""

import datetime as dt
from pathlib import Path

import pandas as pd

from lib.utils import csv_utils
from lib.utils.private_data import ensure_dir, require_private_path

BASE_DIR = Path(__file__).resolve().parents[3]
CSV_FILE = require_private_path(BASE_DIR / 'data' / 'lastfm' / 'scrobbles.csv')

TIMEZONE = 'Asia/Tokyo'

CSV_COLUMNS = [
    'played_at', 'uts', 'artist', 'track', 'album',
    'artist_mbid', 'track_mbid', 'album_mbid', 'url',
]

KEY_COLUMNS = ['uts', 'artist', 'track']

READ_CSV_KWARGS = {'dtype': str, 'keep_default_na': False}


def _str(value) -> str:
    return '' if value is None else str(value)


def build_dataframe(listens: list[dict]) -> pd.DataFrame:
    """API の listens を CSV 用 DataFrame（全列 str）にする。mbid・origin_url が無ければ空文字"""
    rows = []
    for listen in listens:
        meta = listen.get('track_metadata') or {}
        info = meta.get('additional_info') or {}
        uts = str(int(listen['listened_at']))
        played_at = dt.datetime.fromtimestamp(int(uts), dt.timezone.utc)
        rows.append({
            'played_at': pd.Timestamp(played_at).tz_convert(TIMEZONE).isoformat(),
            'uts': uts,
            'artist': _str(meta.get('artist_name')),
            'track': _str(meta.get('track_name')),
            'album': _str(meta.get('release_name')),
            'artist_mbid': _str((info.get('artist_mbids') or [None])[0]),
            'track_mbid': _str(info.get('recording_mbid')),
            'album_mbid': _str(info.get('release_mbid')),
            'url': _str(info.get('origin_url')),
        })
    return pd.DataFrame(rows, columns=CSV_COLUMNS, dtype=str)


def load_scrobbles(csv_path: Path | None = None) -> pd.DataFrame:
    return pd.read_csv(csv_path or CSV_FILE, **READ_CSV_KWARGS)


def last_uts(csv_path: Path | None = None) -> int | None:
    """CSV の最新行の uts。CSV が無い・空なら None"""
    csv_path = csv_path or CSV_FILE
    if not csv_path.exists():
        return None
    df = load_scrobbles(csv_path)
    if df.empty:
        return None
    return int(df['uts'].astype(int).max())


def save_merged(df_new: pd.DataFrame, csv_path: Path | None = None) -> pd.DataFrame:
    """既存 CSV へ (uts, artist, track) で upsert して保存する。df_new が空なら既存行に触れない"""
    csv_path = csv_path or CSV_FILE
    ensure_dir(csv_path.parent)
    df_merged = csv_utils.merge_csv_by_columns(
        df_new, csv_path, key_columns=KEY_COLUMNS, sort_by=['played_at', 'artist', 'track'],
        read_csv_kwargs=READ_CSV_KWARGS,
    )
    df_merged = df_merged.reindex(columns=CSV_COLUMNS)
    df_merged.to_csv(csv_path, index=False)
    return df_merged
