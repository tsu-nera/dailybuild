"""
dashboard.py（lib/dashboard/）のテスト

画面と画面用 CSV（reports/dashboard/）の計算はテストしない（CLAUDE.md「テスト方針」）。
ここに残すのは、STATE.md と共有する鮮度の許容日数、symlink 未マウント時の書き込み、
全画面 JSON の静的検査と、目標画面の習慣の行の出どころ（Issue #328 の AC）、
摂取カロリー列が記録モードと下限を通ること（Issue #362 の AC）だけ。習慣名は架空。
"""

import datetime as dt
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / 'scripts'))
sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from lib.journal import pipeline
from lib.dashboard import goals
from lib.dashboard.columns import COLUMNS, write_csvs
from lib.utils import private_data


def test_collect_pipeline_は許容日数を返す():
    assert all('tolerance' in r for r in pipeline.collect_pipeline(dt.date(2026, 11, 7)))


def test_未マウントの_reports_へは書かずに落ちる(tmp_path, monkeypatch):
    repo = tmp_path / 'dailybuild'
    (repo / 'reports').mkdir(parents=True)
    monkeypatch.setattr(private_data, 'REPO_ROOT', repo)
    target = repo / 'reports' / 'dashboard'
    with pytest.raises(FileNotFoundError):
        write_csvs({'status': []}, target)
    assert not target.exists()


def test_grafana_画面ごとの_json_は全クエリに_url_options_を持つ():
    """url_options が無いと画面側の Infinity が落ちて全パネルが空になる（API だけでは見つからない）"""
    paths = sorted((Path(__file__).parent.parent / 'scripts/ops/grafana/dashboards').glob('*/*.json'))
    assert {p.stem for p in paths} >= {'goals', 'body', 'sleep', 'mind', 'consumables', 'assets'}
    for path in paths:
        d = json.loads(path.read_text(encoding='utf-8'))
        uid = path.stem
        assert d['uid'] == uid
        # フォルダはディレクトリ名、行き来はジャンルのタグ（docs/grafana.md）
        assert path.parent.name in d['tags'], uid
        for t in d.get('templating', {}).get('list', []):
            if 'infinityQuery' in t.get('query', {}):
                assert t['query']['infinityQuery']['url_options'] == {'method': 'GET'}, (uid, t['name'])
        for p in d['panels']:
            for t in p.get('targets', []):
                assert t['url_options'] == {'method': 'GET'}, (uid, p['title'])


def _goal_tables():
    status = {'this_week': '2026-W47', 'bed_target': '22:30', 'rise_target': '05:30',
              'sleep_per_night_h': 7.0, 'debt_target_h': 0}
    return {'status': [status], 'current': [{'week': '2026-W47', 'prev_week': '2026-W46', 'bed_hit': 3}],
            'sets': [{'week': '2026-W46', 'muscle': '胸', 'sets': 5}],
            'sets_now': [{'week': '2026-W47', 'muscle': '胸', 'sets': 8, 'target': 10}]}


def test_goal_list_は習慣ごとに1行で_瞑想の決め打ちの行は無い():
    habits = [
        {'habit': '架空良', 'kind': 'good', 'target': 3, 'days': {'2026-W46': 2, '2026-W47': 1}},
        {'habit': '架空悪', 'kind': 'bad', 'target': None, 'days': {'2026-W46': None, '2026-W47': 4}},
    ]
    rows = goals.goal_list(_goal_tables(), habits, '2026-W46')
    by_metric = {r['metric']: r for r in rows}
    assert by_metric['架空良 (日)'] == {'period': '週', 'habit': '架空良', 'metric': '架空良 (日)',
                                     'unit': '日', 'target': 3, 'this': 1, 'prev': 2, 'link': None}
    assert by_metric['架空悪 (日)']['target'] is None
    assert by_metric['架空悪 (日)']['prev'] is None   # 観測していない週は空セル
    assert not any(r['habit'] == '瞑想' for r in rows)
    assert {r['habit'] for r in rows} >= {'早起き', '睡眠', '筋トレ'}
    assert set(rows[0]) == set(COLUMNS['goals_list'])


def test_daily_の_kcal_は記録モードと下限を通る(tmp_path):
    from lib.dashboard import daily

    csv = tmp_path / 'nutrition.csv'
    csv.write_text(
        'date,calories,carbs,fat,fiber,protein,sodium,water\n'
        '2026-12-08,2500,200,60,20,100,3000,2000\n'
        '2026-12-09,2500,200,60,20,100,3000,2000\n'
        '2026-12-10,2000,200,60,20,110,3000,2000\n'
        '2026-12-11,500,50,10,5,40,500,500\n'
        '2026-12-12,1800,200,60,20,120,3000,2000\n'
        '2026-12-13,1600,200,60,20,130,3000,2000\n')
    cfg = tmp_path / 'nutrition_logging.yaml'
    cfg.write_text(
        'min_complete_kcal: 1200\n'
        'periods:\n'
        '  - {from: 2026-09-20, to: 2026-12-09, mode: protein_only}\n'
        '  - {from: 2026-12-10, mode: complete}\n')

    assert 'kcal' in COLUMNS['daily'] and 'kcal_7d' in COLUMNS['daily']
    kcal = daily._kcal_by_day(csv, cfg)
    # 12-09 以前（protein_only）と下限未満の 12-11 は欠測
    assert kcal == {dt.date(2026, 12, 10): 2000.0, dt.date(2026, 12, 12): 1800.0, dt.date(2026, 12, 13): 1600.0}
    # 有効日が4日未満の窓は出さない
    assert daily._kcal_7d(kcal, dt.date(2026, 12, 13)) is None
    kcal[dt.date(2026, 12, 14)] = 1400.0
    assert daily._kcal_7d(kcal, dt.date(2026, 12, 14)) == 1700.0
    # nutrition.csv が無くても落ちない
    assert daily._kcal_by_day(tmp_path / 'none.csv', cfg) == {}
