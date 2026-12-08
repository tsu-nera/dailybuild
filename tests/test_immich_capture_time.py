"""Immich は TZ の無い時刻を UTC と読むので、直す要否と現地時刻の解釈を取り違えると黙って9時間ずれる"""
import datetime as dt
from zoneinfo import ZoneInfo

from lib.immich import capture_time

JST = ZoneInfo('Asia/Tokyo')
MTIME = dt.datetime(2026, 12, 8, 7, 23, 38, tzinfo=dt.timezone.utc).timestamp()


def test_exif_with_offset_is_kept_as_is():
    ct = capture_time('2026:11:14 10:00:00', '+09:00', MTIME, JST)
    assert ct.at.isoformat() == '2026-11-14T10:00:00+09:00'
    assert not ct.needs_fix


def test_exif_without_offset_is_local_time_and_needs_fix():
    ct = capture_time('2026:11:13 08:30:00', None, MTIME, JST)
    assert ct.at.isoformat() == '2026-11-13T08:30:00+09:00'
    assert ct.needs_fix


def test_no_exif_falls_back_to_mtime_in_local_time():
    ct = capture_time(None, None, MTIME, JST)
    assert ct.at.isoformat() == '2026-12-08T16:23:38+09:00'
    assert ct.needs_fix


def test_broken_exif_date_falls_back_to_mtime():
    ct = capture_time('0000:00:00 00:00:00', '+09:00', MTIME, JST)
    assert ct.at.isoformat() == '2026-12-08T16:23:38+09:00'
    assert ct.needs_fix


def test_broken_offset_is_treated_as_missing():
    ct = capture_time('2026:11:13 08:30:00', 'garbage', MTIME, JST)
    assert ct.at.isoformat() == '2026-11-13T08:30:00+09:00'
    assert ct.needs_fix
