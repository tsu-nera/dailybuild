"""API キー・token の読み込み

探す順は 環境変数 → 暗号化した secrets ファイル → リポジトリ直下 .env。

- 環境変数: systemd の EnvironmentFile や一時上書き用
- secrets ファイル: `config/private/secrets.env`（実体は dailybuild-private/config/secrets.env）。
  sops + age で値だけ暗号化してあり、dailybuild-private の pull で iiyama・vaio に届く。
  `sops -d` で復号し、平文はディスクに書かない。1プロセスで1回だけ復号する
- .env: マシン固有の値（GPSLOGGER_DIR など）と、移行中の値

secrets ファイルが**存在するのに復号できない**ときは .env に落ちずに例外にする
（古い token で取得して 401 を別の原因と取り違えないため）。存在しないときだけ .env へ進む。
os.environ には書き込まない。
"""

import io
import os
import subprocess
from functools import lru_cache
from pathlib import Path

from dotenv import dotenv_values

REPO_DIR = Path(__file__).parent.parent.parent.parent
ENV_FILE = REPO_DIR / '.env'
SECRETS_FILE = REPO_DIR / 'config' / 'private' / 'secrets.env'


class MissingEnvError(RuntimeError):
    """必須のキーが環境変数にも secrets ファイルにも .env にも無い"""


class SecretsDecryptError(RuntimeError):
    """secrets ファイルはあるのに復号できない（sops が無い・秘密鍵が無い・宛先に入っていない）"""


@lru_cache(maxsize=None)
def decrypt_secrets(path: Path) -> dict[str, str]:
    """sops で path を復号して dotenv として読む。結果はプロセス内でキャッシュする"""
    try:
        result = subprocess.run(
            ['sops', '-d', '--input-type', 'dotenv', '--output-type', 'dotenv', str(path)],
            capture_output=True, text=True, check=False,
        )
    except FileNotFoundError as e:
        raise SecretsDecryptError(
            f"{path} を復号できません: sops がありません（pacman -S sops age。docs/setup.md）") from e
    if result.returncode != 0:
        raise SecretsDecryptError(
            f"{path} を復号できません（~/.config/sops/age/keys.txt の秘密鍵が .sops.yaml の宛先に"
            f"入っているか確認。docs/setup.md）\n{result.stderr.strip()}")
    return {k: v for k, v in dotenv_values(stream=io.StringIO(result.stdout)).items() if v is not None}


def _read_secrets(secrets_file: Path, decrypt) -> dict[str, str]:
    if not secrets_file.exists():
        return {}
    try:
        return decrypt(secrets_file)
    except SecretsDecryptError:
        raise
    except Exception as e:
        raise SecretsDecryptError(f"{secrets_file} を復号できません: {e}") from e


def get_env(name: str, default: str | None = None,
            env_file: Path = ENV_FILE, environ=os.environ,
            secrets_file: Path | None = None, decrypt=None) -> str | None:
    """環境変数 → secrets ファイル → .env の順に name を探す。空文字は未設定として扱う

    secrets_file / decrypt は既定でモジュールの SECRETS_FILE / decrypt_secrets（テストで差し替える）。
    """
    if environ.get(name):
        return environ[name]
    secrets = _read_secrets(secrets_file if secrets_file is not None else SECRETS_FILE,
                            decrypt or decrypt_secrets)
    if secrets.get(name):
        return secrets[name]
    if env_file.exists():
        value = dotenv_values(env_file).get(name)
        if value:
            return value
    return default


def require_env(name: str, hint: str = '',
                env_file: Path = ENV_FILE, environ=os.environ,
                secrets_file: Path | None = None, decrypt=None) -> str:
    """get_env と同じだが、見つからなければ置き場所を案内して落ちる"""
    value = get_env(name, env_file=env_file, environ=environ,
                    secrets_file=secrets_file, decrypt=decrypt)
    if not value:
        message = (f"{name} がありません（config/private/secrets.env に `sops set` で足すか、"
                   f"環境変数か {env_file} に書く。.env.example を参照）")
        raise MissingEnvError(f"{message}\n  {hint}" if hint else message)
    return value


def require_env_path(name: str, hint: str = '', env_file: Path | None = None, environ=os.environ) -> Path:
    """require_env の値をパスとして返す（~ は展開）。マシンごとに置き場所が違うファイル用

    env_file は既定で呼び出し時点のモジュールの ENV_FILE（テストで差し替える）。
    """
    return Path(require_env(name, hint=hint, env_file=env_file if env_file is not None else ENV_FILE,
                            environ=environ)).expanduser()
