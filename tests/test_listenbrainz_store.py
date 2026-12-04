"""
ListenBrainz の listens（Issue #351）の取り込みとマージのテスト

列対応どおりに変換する・Last.fm 由来の既存行に重ねて取り直しても二重に入れず消さない・
uts を数値に化けさせない・ページ送りで取りこぼさず二重にしないことを確認する。
"""

import json
from pathlib import Path

import pandas as pd

from lib.listenbrainz import client, store

FIXTURE = Path(__file__).parent / 'fixtures' / 'listenbrainz_listens.json'


def _fixture_listens():
    return json.loads(FIXTURE.read_text(encoding='utf-8'))['payload']['listens']


def _listen(ts, track='Song', artist='Artist'):
    return {
        'listened_at': ts,
        'recording_msid': f'msid-{ts}-{track}',
        'track_metadata': {'artist_name': artist, 'track_name': track, 'additional_info': {}},
    }


def _legacy_row(uts, track, artist='Artist'):
    return {
        'played_at': pd.Timestamp(uts, unit='s', tz='UTC').tz_convert('Asia/Tokyo').isoformat(),
        'uts': str(uts), 'artist': artist, 'track': track, 'album': 'Old Album',
        'artist_mbid': '', 'track_mbid': '', 'album_mbid': '',
        'url': f'https://www.last.fm/music/{artist}/_/{track}',
    }


def test_fixture_maps_to_csv_columns():
    df = store.build_dataframe(_fixture_listens()).set_index('track')

    assert list(df.reset_index().columns) == ['track'] + [c for c in store.CSV_COLUMNS if c != 'track']
    a = df.loc['Song A']
    assert a['uts'] == '1764899700'
    assert a['played_at'] == '2025-12-05T10:55:00+09:00'
    assert a['artist'] == 'Artist A'
    assert a['album'] == 'Album A'
    assert a['artist_mbid'] == '11111111-1111-1111-1111-111111111111'
    assert a['track_mbid'] == '33333333-3333-3333-3333-333333333333'
    assert a['album_mbid'] == '44444444-4444-4444-4444-444444444444'
    assert a['url'] == 'https://www.youtube.com/watch?v=xxxxxxxxxxx'


def test_missing_mbids_and_origin_url_become_empty_strings(tmp_path):
    csv = tmp_path / 'scrobbles.csv'
    store.save_merged(store.build_dataframe(_fixture_listens()), csv_path=csv)

    raw = pd.read_csv(csv, dtype=str, keep_default_na=False).set_index('track')
    b = raw.loc['Video Title']
    assert (b['album'], b['artist_mbid'], b['track_mbid'], b['album_mbid'], b['url']) == ('', '', '', '', '')


def test_upsert_over_legacy_rows_neither_duplicates_nor_drops(tmp_path):
    csv = tmp_path / 'scrobbles.csv'
    pd.DataFrame([_legacy_row(1764000000, 'Old'), _legacy_row(1764899700, 'Song A', 'Artist A')],
                 columns=store.CSV_COLUMNS).to_csv(csv, index=False)

    store.save_merged(store.build_dataframe(_fixture_listens()), csv_path=csv)
    store.save_merged(store.build_dataframe(_fixture_listens()), csv_path=csv)

    df = store.load_scrobbles(csv)
    assert list(df['track']) == ['Old', 'Song A', 'Video Title']
    assert not df.duplicated(store.KEY_COLUMNS).any()


def test_rows_missing_from_refetch_are_kept(tmp_path):
    csv = tmp_path / 'scrobbles.csv'
    store.save_merged(store.build_dataframe(_fixture_listens()), csv_path=csv)
    store.save_merged(store.build_dataframe([]), csv_path=csv)

    assert len(store.load_scrobbles(csv)) == 2


def test_uts_stays_integer_string_and_last_uts(tmp_path):
    csv = tmp_path / 'scrobbles.csv'
    store.save_merged(store.build_dataframe(_fixture_listens()), csv_path=csv)

    raw = pd.read_csv(csv, dtype=str)
    assert set(raw['uts']) == {'1764899700', '1764900000'}
    assert store.last_uts(csv) == 1764900000
    assert store.last_uts(tmp_path / 'missing.csv') is None


class _FakeResponse:
    def __init__(self, listens, status=200, headers=None):
        self.status_code = status
        self.headers = headers or {}
        self._listens = listens

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def json(self):
        return {'payload': {'count': len(self._listens), 'listens': self._listens}}


class _FakeSession:
    """listened_at < max_ts の listens を新しい順に count 件返す（ListenBrainz の既定の並び）"""

    def __init__(self, listens, rate_limited_once=False):
        self.listens = sorted(listens, key=lambda l: -l['listened_at'])
        self.headers = {}
        self.calls = []
        self.rate_limited_once = rate_limited_once

    def get(self, url, params, timeout):
        self.calls.append(dict(params))
        if self.rate_limited_once:
            self.rate_limited_once = False
            return _FakeResponse([], status=429, headers={'X-RateLimit-Reset-In': '0'})
        max_ts = params.get('max_ts')
        page = [l for l in self.listens if max_ts is None or l['listened_at'] < max_ts]
        return _FakeResponse(page[:params['count']])


def test_fetch_pages_back_to_min_ts_without_gaps_or_duplicates(monkeypatch):
    monkeypatch.setattr(client, 'PAGE_COUNT', 3)
    monkeypatch.setattr(client.time, 'sleep', lambda _: None)
    # 境界の秒（1000）に2件。ページの切れ目に来ても落とさない
    listens = [_listen(ts, f't{ts}') for ts in (900, 950, 1100, 1200, 1300)]
    listens += [_listen(1000, 'x'), _listen(1000, 'y')]
    session = _FakeSession(listens, rate_limited_once=True)

    got = client.fetch_listens('u', 'tok', min_ts=950, session=session)

    keys = sorted((l['listened_at'], l['track_metadata']['track_name']) for l in got)
    assert keys == [(950, 't950'), (1000, 'x'), (1000, 'y'), (1100, 't1100'), (1200, 't1200'), (1300, 't1300')]
    assert session.headers['Authorization'] == 'Token tok'


def test_fetch_with_no_listens_returns_empty():
    assert client.fetch_listens('u', 'tok', session=_FakeSession([])) == []
