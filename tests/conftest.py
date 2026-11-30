import pytest

import lib.utils.env as env_mod


@pytest.fixture(autouse=True)
def no_real_secrets(tmp_path, monkeypatch):
    """全テストで既定の secrets ファイルを存在しないパスにする

    実機の config/private/secrets.env を読むと、本物の sops を呼び、本物の token が
    テスト用の .env や環境変数の想定より優先されてしまう。
    """
    monkeypatch.setattr(env_mod, 'SECRETS_FILE', tmp_path / 'no-secrets.env')
