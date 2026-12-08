"""
Immich（写真、#212）の HTTP API と撮影時刻の決め方。URL と API キーは IMMICH_URL / IMMICH_API_KEY

Immich v3 はタイムゾーンの無い時刻を UTC として読む（metadata.service。server の TZ は効かない）。
EXIF に OffsetTimeOriginal が無い写真（bv5200 のカメラ）と、EXIF の無い画像（ダウンロードした画像）は、
そのままだと表示の時刻が9時間ずれ、日付フォルダもずれる。上げた後に dateTimeOriginal をオフセット付きで
入れ直すと直る（入れ直した値は lockedProperties に入り、後の metadata 抽出で上書きされない）。
"""

import datetime as dt
from dataclasses import dataclass
from pathlib import Path

import requests
from PIL import Image, UnidentifiedImageError

EXIF_IFD = 0x8769
DATETIME_ORIGINAL = 0x9003
OFFSET_TIME_ORIGINAL = 0x9011
EXIF_FORMAT = '%Y:%m:%d %H:%M:%S'


@dataclass(frozen=True)
class CaptureTime:
    at: dt.datetime        # オフセット付き
    needs_fix: bool        # Immich が UTC と読むので上げた後に dateTimeOriginal を入れ直す


def read_exif_time(path: Path) -> tuple[str | None, str | None] | None:
    """(DateTimeOriginal, OffsetTimeOriginal) を返す。Pillow で開けないファイル（動画・HEIC）は None"""
    try:
        with Image.open(path) as im:
            ifd = im.getexif().get_ifd(EXIF_IFD)
    except (UnidentifiedImageError, OSError):
        return None
    return ifd.get(DATETIME_ORIGINAL), ifd.get(OFFSET_TIME_ORIGINAL)


def capture_time(exif_dt: str | None, exif_offset: str | None, mtime: float,
                 local_tz: dt.tzinfo | None = None) -> CaptureTime:
    """EXIF の撮影時刻（無ければファイルの更新時刻）。オフセットが無い時刻は local_tz（既定はこのマシン）の現地時刻とみなす"""
    if exif_dt:
        try:
            naive = dt.datetime.strptime(exif_dt.strip(), EXIF_FORMAT)
        except ValueError:
            naive = None
        if naive is not None:
            if exif_offset:
                try:
                    offset = dt.datetime.strptime(exif_offset.strip(), '%z').tzinfo
                    return CaptureTime(naive.replace(tzinfo=offset), needs_fix=False)
                except ValueError:
                    pass
            return CaptureTime(_localize(naive, local_tz), needs_fix=True)
    return CaptureTime(dt.datetime.fromtimestamp(int(mtime), local_tz).astimezone(local_tz), needs_fix=True)


def _localize(naive: dt.datetime, tz: dt.tzinfo | None) -> dt.datetime:
    return naive.astimezone() if tz is None else naive.replace(tzinfo=tz)


class ImmichClient:
    def __init__(self, url: str, api_key: str):
        self.url = url.rstrip('/')
        self.headers = {'x-api-key': api_key}

    def upload(self, path: Path, created: dt.datetime, device_id: str) -> dict:
        """{'id', 'status': 'created' | 'duplicate'}。同じ中身（checksum）は duplicate で返り、増えない"""
        with path.open('rb') as f:
            r = requests.post(f'{self.url}/api/assets', headers=self.headers, timeout=600,
                              files={'assetData': (path.name, f)},
                              data={'fileCreatedAt': created.isoformat(),
                                    'fileModifiedAt': created.isoformat(),
                                    'deviceAssetId': path.name, 'deviceId': device_id})
        r.raise_for_status()
        return r.json()

    def set_date_time_original(self, asset_id: str, at: dt.datetime) -> None:
        r = requests.put(f'{self.url}/api/assets/{asset_id}', headers=self.headers, timeout=60,
                         json={'dateTimeOriginal': at.isoformat()})
        r.raise_for_status()

    def start_storage_template_migration(self) -> None:
        """日付を直した写真を、保存テンプレートの日付フォルダへ移し直す"""
        r = requests.put(f'{self.url}/api/jobs/storageTemplateMigration', headers=self.headers,
                         timeout=60, json={'command': 'start'})
        r.raise_for_status()

    def asset(self, asset_id: str) -> dict:
        r = requests.get(f'{self.url}/api/assets/{asset_id}', headers=self.headers, timeout=60)
        r.raise_for_status()
        return r.json()
