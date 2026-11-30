"""lib.utils.env: 環境変数・secrets ファイル（sops）・.env の優先順位"""

import pytest

import lib.utils.env as env_mod
from lib.utils.env import MissingEnvError, SecretsDecryptError, get_env, require_env


@pytest.fixture(autouse=True)
def no_real_secrets(tmp_path, monkeypatch):
    """既定の secrets ファイルを存在しないパスにし、実機の sops を呼ばせない"""
    monkeypatch.setattr(env_mod, 'SECRETS_FILE', tmp_path / 'no-secrets.env')


def test_reads_env_file(tmp_path):
    p = tmp_path / '.env'
    p.write_text('A=file\n')
    assert get_env('A', env_file=p, environ={}) == 'file'


def test_environ_overrides_env_file(tmp_path):
    p = tmp_path / '.env'
    p.write_text('A=file\n')
    assert get_env('A', env_file=p, environ={'A': 'env'}) == 'env'


def test_empty_value_is_unset(tmp_path):
    p = tmp_path / '.env'
    p.write_text('A=\n')
    assert get_env('A', 'dflt', env_file=p, environ={'A': ''}) == 'dflt'
    with pytest.raises(MissingEnvError):
        require_env('A', env_file=p, environ={})


def test_missing_file_is_not_an_error_until_required(tmp_path):
    missing = tmp_path / 'none'
    assert get_env('A', env_file=missing, environ={}) is None
    with pytest.raises(MissingEnvError, match='A がありません'):
        require_env('A', env_file=missing, environ={})


def _files(tmp_path):
    dotenv = tmp_path / '.env'
    dotenv.write_text('A=dotenv\nB=dotenv-only\n')
    secrets = tmp_path / 'secrets.env'
    secrets.write_text('A=ENC[...]\n')  # 中身は読まない（decrypt が返す値だけを使う）
    return dotenv, secrets


def test_secrets_override_env_file(tmp_path):
    dotenv, secrets = _files(tmp_path)

    def decrypt(path):
        return {'A': 'secret'}

    assert get_env('A', env_file=dotenv, environ={}, secrets_file=secrets, decrypt=decrypt) == 'secret'
    # secrets に無いキーは .env から
    assert get_env('B', env_file=dotenv, environ={}, secrets_file=secrets, decrypt=decrypt) == 'dotenv-only'
    # 環境変数は secrets より優先
    assert get_env('A', env_file=dotenv, environ={'A': 'env'}, secrets_file=secrets, decrypt=decrypt) == 'env'


def test_default_secrets_file_is_used(tmp_path, monkeypatch):
    dotenv, secrets = _files(tmp_path)
    monkeypatch.setattr(env_mod, 'SECRETS_FILE', secrets)
    monkeypatch.setattr(env_mod, 'decrypt_secrets', lambda path: {'A': 'secret'})
    assert get_env('A', env_file=dotenv, environ={}) == 'secret'


@pytest.mark.parametrize('error', [
    SecretsDecryptError('sops がありません'),
    FileNotFoundError('sops'),
    RuntimeError('no key'),
])
def test_decrypt_failure_does_not_fall_back_to_env_file(tmp_path, error):
    dotenv, secrets = _files(tmp_path)

    def decrypt(path):
        raise error

    with pytest.raises(SecretsDecryptError):
        get_env('A', env_file=dotenv, environ={}, secrets_file=secrets, decrypt=decrypt)
    with pytest.raises(SecretsDecryptError):
        require_env('B', env_file=dotenv, environ={}, secrets_file=secrets, decrypt=decrypt)


def test_missing_secrets_file_falls_back_to_env_file(tmp_path):
    dotenv, _ = _files(tmp_path)

    def decrypt(path):
        raise AssertionError('存在しない secrets ファイルを復号しようとした')

    assert get_env('A', env_file=dotenv, environ={},
                   secrets_file=tmp_path / 'absent.env', decrypt=decrypt) == 'dotenv'


def test_decrypt_secrets_reports_missing_sops(tmp_path, monkeypatch):
    secrets = tmp_path / 'secrets.env'
    secrets.write_text('A=ENC[...]\n')
    monkeypatch.setenv('PATH', str(tmp_path / 'empty-bin'))
    env_mod.decrypt_secrets.cache_clear()
    with pytest.raises(SecretsDecryptError, match='sops がありません'):
        env_mod.decrypt_secrets(secrets)
