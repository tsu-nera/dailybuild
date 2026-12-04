"""ListenBrainz API クライアント

`GET /1/user/{user}/listens` で listens を読む。公開 listens は token 無しでも読めるが、
rate limit を緩めるため user token を付ける。

API は min_ts と max_ts を同時には受け付けず、min_ts だけを渡したときにどの端から count 件を
返すかも保証されていない。そこで max_ts を新しい側から古い側へ送り、min_ts より古い listen が
出たところで止める（max_ts は排他なので、境界の秒はページをまたいで取り直して重複を落とす）。
"""

import logging
import os
import time
from pathlib import Path

import requests

from lib.utils.env import ENV_FILE, require_env

logger = logging.getLogger(__name__)

API_URL = 'https://api.listenbrainz.org/1'

TOKEN_HINT = 'https://listenbrainz.org/settings/ の User token'

REQUEST_TIMEOUT = 60
PAGE_COUNT = 1000  # API の上限
MAX_RETRIES = 4
DEFAULT_RETRY_WAIT_SEC = 10


def load_credentials(env_file: Path = ENV_FILE, environ=os.environ) -> tuple[str, str]:
    """(user, token)。どちらか無ければ MissingEnvError"""
    return (
        require_env('LISTENBRAINZ_USER', env_file=env_file, environ=environ),
        require_env('LISTENBRAINZ_TOKEN', hint=TOKEN_HINT, env_file=env_file, environ=environ),
    )


def _get(session: requests.Session, url: str, params: dict) -> dict:
    """429 は X-RateLimit-Reset-In 秒だけ待って取り直す"""
    for attempt in range(MAX_RETRIES + 1):
        response = session.get(url, params=params, timeout=REQUEST_TIMEOUT)
        if response.status_code == 429 and attempt < MAX_RETRIES:
            wait = int(response.headers.get('X-RateLimit-Reset-In') or DEFAULT_RETRY_WAIT_SEC) + 1
            logger.warning('ListenBrainz: rate limit。%d秒後に取り直す', wait)
            time.sleep(wait)
            continue
        response.raise_for_status()
        return response.json()
    raise AssertionError('unreachable')


def _listen_key(listen: dict) -> tuple:
    meta = listen.get('track_metadata') or {}
    return (listen.get('listened_at'), listen.get('recording_msid'),
            meta.get('artist_name'), meta.get('track_name'))


def fetch_listens(user: str, token: str, min_ts: int | None = None,
                  session: requests.Session | None = None) -> list[dict]:
    """min_ts 以降（None なら全期間）の listens を新しい順に全部取る。1件も無ければ空リスト"""
    session = session or requests.Session()
    session.headers['Authorization'] = f'Token {token}'
    url = f'{API_URL}/user/{user}/listens'

    listens: list[dict] = []
    seen: set[tuple] = set()
    max_ts: int | None = None
    while True:
        params = {'count': PAGE_COUNT}
        if max_ts is not None:
            params['max_ts'] = max_ts
        page = _get(session, url, params)['payload'].get('listens') or []
        new = [l for l in page if _listen_key(l) not in seen]
        logger.info('ListenBrainz listens: %d件（max_ts=%s）', len(page), max_ts)
        for listen in new:
            seen.add(_listen_key(listen))
            if min_ts is None or int(listen['listened_at']) >= min_ts:
                listens.append(listen)
        if not new:
            return listens
        oldest = min(int(l['listened_at']) for l in page)
        if min_ts is not None and oldest < min_ts:
            return listens
        # 排他なので +1 して境界の秒を取り直す（重複は seen で落とす）
        max_ts = oldest + 1
