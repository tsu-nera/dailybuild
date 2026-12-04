"""
lib.analytics.body_composition のテスト

体組成の窓口は体重を2経路でつなぎ、体脂肪率などは HealthPlanet だけから出す。壊れ方は3つとも気づけない:

1. どの経路にも無い日に行ができる・0 で埋まる（欠測の捏造）
2. Google Health だけの日に体脂肪率・FFMI が入る（推定式の違う経路をつなぐ）
3. 同じ日が経路の数だけ並ぶ（二重計上）
"""

import pandas as pd
import pytest

from lib.analytics.body_composition import COLUMNS, build_body_composition, load_body_composition


def hp(rows):
    return pd.DataFrame(rows, columns=['date', 'weight', 'body_fat_rate', 'body_fat_mass'])


def gh(rows):
    return pd.DataFrame(rows, columns=['time', 'date', 'weight_kg'])


def by_date(out):
    return out.set_index(out['date'].dt.strftime('%Y-%m-%d'))


def test_same_day_in_both_sources_takes_healthplanet_weight():
    out = build_body_composition({
        'healthplanet': hp([('2026-10-01', 60.0, 16.0, 9.6)]),
        'googlehealth': gh([('2026-10-01 07:00:00', '2026-10-01', 60.3)]),
    })

    assert len(out) == 1
    row = out.iloc[0]
    assert (row['weight'], row['source'], row['body_fat_rate']) == (60.0, 'healthplanet', 16.0)
    assert row['lbm'] == pytest.approx(50.4)
    assert pd.notna(row['ffmi'])


def test_googlehealth_only_day_has_weight_but_no_composition():
    out = by_date(build_body_composition({
        'healthplanet': hp([('2020-01-28', 60.0, 16.0, 9.6)]),
        'googlehealth': gh([('2015-03-01 07:00:00', '2015-03-01', 65.0)]),
    }))

    row = out.loc['2015-03-01']
    assert (row['weight'], row['source']) == (65.0, 'googlehealth')
    for col in ('body_fat_rate', 'body_fat_mass', 'muscle_mass', 'body_water_rate', 'lbm', 'ffmi'):
        assert pd.isna(row[col]), col


def test_days_absent_from_every_source_have_no_row():
    out = build_body_composition({
        'healthplanet': hp([('2026-10-01', 60.0, 16.0, 9.6), ('2026-10-04', 61.0, None, None)]),
        'googlehealth': gh([('2026-10-02 07:00:00', '2026-10-02', 60.5)]),
    })

    assert out['date'].dt.strftime('%Y-%m-%d').tolist() == ['2026-10-01', '2026-10-02', '2026-10-04']
    assert pd.isna(by_date(out).loc['2026-10-04', 'body_fat_rate'])  # 0 で埋めない


def test_composition_without_weight_keeps_the_row_and_leaves_source_empty():
    out = build_body_composition({'healthplanet': hp([('2026-10-01', None, 16.0, None)])})

    assert len(out) == 1
    assert pd.isna(out.iloc[0]['weight']) and pd.isna(out.iloc[0]['source'])
    assert out.iloc[0]['body_fat_rate'] == 16.0


def test_duplicate_healthplanet_day_takes_the_first_row_for_weight_and_composition():
    out = build_body_composition({
        'healthplanet': hp([('2026-10-01', 60.0, 16.0, 9.6), ('2026-10-01', 62.0, 18.0, 11.0)]),
    })

    assert len(out) == 1
    assert out.iloc[0][['weight', 'body_fat_rate']].tolist() == [60.0, 16.0]


def test_no_sources_gives_empty_frame_with_columns():
    out = build_body_composition({})

    assert out.empty and out.columns.tolist() == COLUMNS


def test_loader_skips_missing_files(tmp_path):
    (tmp_path / 'data' / 'googlehealth').mkdir(parents=True)
    (tmp_path / 'data' / 'googlehealth' / 'weight.csv').write_text(
        'time,date,weight_kg\n2013-01-01 07:00:00,2013-01-01,70.0\n', encoding='utf-8')

    out = load_body_composition(tmp_path)

    assert out['weight'].tolist() == [70.0]
    assert out.columns.tolist() == COLUMNS
