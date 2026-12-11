"""
satoru の session_log の置き場所は設定 SATORU_SESSION_LOG だけが持つ

未設定なら古い固定パスに落ちずに止まる。private のデータなので、瞑想・老化の画面は
dailybuild-private 外のパスを読まない。
"""

import datetime as dt

import pytest
import yaml

import lib.utils.env as env_mod
from lib import longevity, meditation
from lib.dashboard import screens
from lib.utils.env import MissingEnvError

SESSION_LOG = (
    'timestamp,duration_min,pipeline_version,meditation_type,focus_rating,drowsiness_rating,'
    'tp_alpha_db_first,tp_alpha_db_last,tp_delta_db_first,tp_delta_db_last,artifact_reject_pct,'
    'alpha_osc_db,iaf_mean,fm_theta_rel_mean,theta_alpha_mean,hrv_mean,breathing_rate_bpm,rsa_amplitude_ms\n'
    '2026-11-02 06:30:15,20.5,v3,shamatha,4,2,1.0,3.0,5.0,4.0,10.0,,,,,,,\n'
)


@pytest.fixture(autouse=True)
def no_env_file(tmp_path, monkeypatch):
    """実機の .env と環境変数の SATORU_SESSION_LOG を読まない"""
    monkeypatch.setattr(env_mod, 'ENV_FILE', tmp_path / 'no.env')
    monkeypatch.delenv('SATORU_SESSION_LOG', raising=False)


def test_meditation_tables_unset_raises():
    with pytest.raises(MissingEnvError, match='SATORU_SESSION_LOG'):
        screens.meditation_tables(dt.date(2026, 11, 14))


def test_meditation_tables_refuses_path_outside_private(tmp_path, monkeypatch):
    """private のデータなので dailybuild-private 外のパスは読まない"""
    path = tmp_path / 'session_log.csv'
    path.write_text(SESSION_LOG)
    monkeypatch.setenv('SATORU_SESSION_LOG', str(path))
    with pytest.raises(FileNotFoundError, match='dailybuild-private'):
        screens.meditation_tables(dt.date(2026, 11, 14))


def test_registry_refers_to_setting():
    """実際の台帳の PAF はパスでなく設定を参照する"""
    paf = next(m for m in longevity.load_registry() if m.key == 'paf')
    assert [s.csv for s in paf.sources] == [longevity.SATORU_SESSION_LOG] == ['$SATORU_SESSION_LOG']


def test_longevity_resolve_unset_raises(tmp_path, monkeypatch):
    """台帳の $SATORU_SESSION_LOG は設定から引く。未設定なら止まる"""
    src = {'csv': longevity.SATORU_SESSION_LOG, 'column': 'tp_iaf_hz',
           'date_column': 'timestamp', 'kind': 'daily'}
    metric = {'key': 'paf', 'name': 'PAF', 'section': 7, 'unit': 'Hz', 'sources': [src]}
    registry = tmp_path / 'longevity.yaml'
    registry.write_text(yaml.safe_dump({'metrics': [metric]}), encoding='utf-8')
    load = longevity.load_registry
    monkeypatch.setattr(longevity, 'load_registry', lambda: load(registry))
    with pytest.raises(MissingEnvError, match='SATORU_SESSION_LOG'):
        screens.longevity_tables(dt.date(2026, 11, 14))


def test_build_muse_reads_configured_path(tmp_path, monkeypatch):
    path = tmp_path / 'session_log.csv'
    path.write_text(SESSION_LOG)
    metrics = tmp_path / 'metrics_daily.csv'
    metrics.write_text('date,sleep_hours\n2026-11-02,7.5\n')
    monkeypatch.setenv('SATORU_SESSION_LOG', str(path))

    rows = meditation.build_muse(meditation.satoru_session_log(), metrics)

    assert [(r['start'], r['sleep_hours'], r['tp_alpha_db_change']) for r in rows] == \
        [('2026-11-02 06:30', 7.5, 2.0)]


def test_tilde_is_expanded(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('SATORU_SESSION_LOG', '~/session_log.csv')
    assert meditation.satoru_session_log() == tmp_path / 'session_log.csv'


def test_read_from_env_file(tmp_path, monkeypatch):
    """.env に書いた値を読む（vaio・iiyama は .env に置く）"""
    env_file = tmp_path / 'with.env'
    env_file.write_text(f'SATORU_SESSION_LOG={tmp_path}/x.csv\n')
    monkeypatch.setattr(env_mod, 'ENV_FILE', env_file)
    assert meditation.satoru_session_log() == tmp_path / 'x.csv'


def test_build_probe_rolling_median_needs_three_sessions(tmp_path):
    path = tmp_path / 'session_log.csv'
    path.write_text(
        'timestamp,pipeline_version,tp_alpha_cog_hz,tp_log_beta_alpha\n'
        '2026-11-01 07:00:00,v3,9.0,-1.0\n'
        '2026-11-03 07:00:00,v3,8.0,-1.2\n'
        '2026-11-05 07:00:00,,7.0,-1.4\n'  # 旧定義の行は入れない
        '2026-11-10 07:00:00,v3,8.6,-1.1\n'
        '2026-12-20 07:00:00,v3,8.8,-0.9\n'  # 28日より前の回は窓から外れる
    )

    rows = meditation.build_probe(path)

    assert [(r['start'], r['tp_alpha_cog_28d'], r['tp_log_beta_alpha_28d']) for r in rows] == [
        ('2026-11-01 07:00', None, None),
        ('2026-11-03 07:00', None, None),
        ('2026-11-10 07:00', 8.6, -1.1),
        ('2026-12-20 07:00', None, None),
    ]
