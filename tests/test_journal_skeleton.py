"""
journal_skeleton の冪等性と非破壊性のテスト

骨組みは daily-fetch.sh から毎日走る。壊れ方は2つとも「気づけない」種類:

1. 再実行のたびにエントリが増える（同じ日が何度も積み上がる）
2. 人と agent が対話で書いた考察を機械が上書きする

2 は取り返しがつかない。ジャーナルは経過ログで、当時の対話は再生成できない。
"""

import datetime as dt
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / 'scripts'))
sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from lib.journal import metrics, paths, pipeline, skeleton, sources, state, streaks
from lib.measurements_registry import Measurement


@pytest.fixture
def journal_dir(tmp_path, monkeypatch):
    """週ファイルの書き先を一時ディレクトリへ向ける"""
    monkeypatch.setattr(paths, 'JOURNAL_DIR', tmp_path)
    monkeypatch.setattr(paths, 'INDEX_FILE', tmp_path / 'JOURNAL.md')
    # 骨組みの中身はデータ依存なので固定する（ここでの関心は書き込み制御）
    monkeypatch.setattr(skeleton, 'render_skeleton',
                        lambda target: f'{skeleton.START_MARKER}\nBODY {target}\n{skeleton.END_MARKER}')
    return tmp_path


def test_creates_week_file_and_entry(journal_dir):
    day = dt.date(2026, 8, 29)
    assert skeleton.upsert_entry(day) == 'created'

    path = journal_dir / '2026-W35.md'
    text = path.read_text(encoding='utf-8')
    assert '# 2026-W35 (08/24 - 08/30)' in text
    assert '## 2026-08-29 (土)' in text
    assert 'BODY 2026-08-29' in text


def test_rerun_does_not_duplicate_entry(journal_dir):
    day = dt.date(2026, 8, 29)
    skeleton.upsert_entry(day)
    assert skeleton.upsert_entry(day) == 'unchanged'

    text = (journal_dir / '2026-W35.md').read_text(encoding='utf-8')
    assert text.count('## 2026-08-29') == 1
    assert text.count(skeleton.START_MARKER) == 1


def test_refresh_replaces_only_skeleton_and_keeps_discussion(journal_dir, monkeypatch):
    day = dt.date(2026, 8, 29)
    skeleton.upsert_entry(day)

    path = journal_dir / '2026-W35.md'
    text = path.read_text(encoding='utf-8')
    path.write_text(text.rstrip('\n') + '\n\n**Discussion**: 手で書いた考察\n',
                    encoding='utf-8')

    monkeypatch.setattr(skeleton, 'render_skeleton',
                        lambda target: f'{skeleton.START_MARKER}\nUPDATED\n{skeleton.END_MARKER}')
    assert skeleton.upsert_entry(day) == 'updated'

    text = path.read_text(encoding='utf-8')
    assert 'UPDATED' in text
    assert 'BODY 2026-08-29' not in text
    assert '**Discussion**: 手で書いた考察' in text


def test_never_touches_entry_without_markers(journal_dir):
    """移行前の手書きエントリ（マーカー無し）は書き換えない"""
    path = journal_dir / '2026-W32.md'
    original = (
        '# 2026-W32 (08/03 - 08/09)\n\n'
        '## 2026-08-07 (金)\n\n'
        '**状態**: 注意 — 人が書いた本文\n'
    )
    path.write_text(original, encoding='utf-8')

    assert skeleton.upsert_entry(dt.date(2026, 8, 7)) == 'skipped'
    assert path.read_text(encoding='utf-8') == original


def test_inserts_in_date_order(journal_dir):
    skeleton.upsert_entry(dt.date(2026, 8, 29))
    skeleton.upsert_entry(dt.date(2026, 8, 25))
    skeleton.upsert_entry(dt.date(2026, 8, 27))

    text = (journal_dir / '2026-W35.md').read_text(encoding='utf-8')
    order = [line for line in text.splitlines() if line.startswith('## 2026-')]
    assert order == ['## 2026-08-25 (火)', '## 2026-08-27 (木)', '## 2026-08-29 (土)']


def test_index_row_added_once_and_summary_preserved(journal_dir):
    index = journal_dir / 'JOURNAL.md'
    index.write_text('# Health Journal Index\n\n| 期間 | ファイル | 要約 |\n|---|---|---|\n',
                     encoding='utf-8')

    assert skeleton.ensure_index_row(dt.date(2026, 8, 29)) == 'added'
    assert skeleton.ensure_index_row(dt.date(2026, 8, 29)) == 'exists'

    text = index.read_text(encoding='utf-8')
    assert text.count('[2026-W35]') == 1

    # 要約を書き換えたあとに再実行しても上書きしない
    index.write_text(text.replace('（骨組みのみ・要約未記入）', '週の要約'), encoding='utf-8')
    assert skeleton.ensure_index_row(dt.date(2026, 8, 29)) == 'exists'
    assert '週の要約' in index.read_text(encoding='utf-8')


def _index_weeks(path):
    import re
    return re.findall(r'\[(\d{4}-W\d{2})\]', path.read_text(encoding='utf-8'))


def test_index_stays_newest_first_when_backfilling(journal_dir):
    """遡り生成では古い週を後から足す。常に先頭へ入れると順序が壊れる"""
    index = journal_dir / 'JOURNAL.md'
    index.write_text(
        '# Health Journal Index\n\n'
        '| 期間 | ファイル | 要約 |\n|---|---|---|\n'
        '| 08/03-08/09 | [2026-W32](2026-W32.md) | 既存の要約 |\n',
        encoding='utf-8')

    # 当週を足したあとに、間の2週を古い順で埋める（--since の処理順）
    skeleton.ensure_index_row(dt.date(2026, 8, 29))   # W35
    skeleton.ensure_index_row(dt.date(2026, 8, 10))   # W33
    skeleton.ensure_index_row(dt.date(2026, 8, 17))   # W34

    assert _index_weeks(index) == ['2026-W35', '2026-W34', '2026-W33', '2026-W32']
    assert '既存の要約' in index.read_text(encoding='utf-8')


def test_index_does_not_disturb_monthly_table(journal_dir):
    """月ファイルの行は別表。週の追加で巻き込まない"""
    index = journal_dir / 'JOURNAL.md'
    index.write_text(
        '| 期間 | ファイル | 要約 |\n|---|---|---|\n'
        '| 08/03-08/09 | [2026-W32](2026-W32.md) | 週 |\n'
        '\n## 月次\n\n| 月 | ファイル | 要約 |\n|---|---|---|\n'
        '| 2026-04 | [2026-04](2026-04.md) | 月 |\n',
        encoding='utf-8')

    skeleton.ensure_index_row(dt.date(2026, 8, 29))

    text = index.read_text(encoding='utf-8')
    assert _index_weeks(index) == ['2026-W35', '2026-W32']
    assert text.index('[2026-W32]') < text.index('## 月次') < text.index('[2026-04]')


@pytest.fixture
def data_root(tmp_path, monkeypatch):
    """CSV の読み先を一時ディレクトリへ向ける"""
    monkeypatch.setattr(paths, 'BASE_DIR', tmp_path)
    (tmp_path / 'd').mkdir()
    return tmp_path


def _write(root, name, rows):
    (root / 'd' / name).write_text('date,v\n' + ''.join(f'{d},1\n' for d in rows),
                                   encoding='utf-8')


def _sparse(key='sparse', name=None, every=None, when=''):
    return Measurement(key=key, name=name or ('疎な指標' if key == 'sparse' else key),
                       csv=f'd/{key}.csv', date_column='date',
                       expect_every_days=every, when=when)


def test_sparse_source_absence_is_not_reported_as_missing(data_root, monkeypatch):
    """疎な指標は当日に記録が無くても欠測として出さない

    毎日「欠測」と書くと故障と未記録が同じ見た目になり、毎日出る警告は
    読み飛ばされる。実際 temperature_core がこれで、測らなかった日すべてに
    警告が出ていた。
    """
    _write(data_root, 'daily.csv', ['2026-08-29'])
    _write(data_root, 'sparse.csv', ['2026-08-23'])
    monkeypatch.setattr(sources, 'DAILY_SOURCES', [('daily', 'd/daily.csv', 'date')])
    monkeypatch.setattr(sources, 'SPARSE_SOURCES', [_sparse()])

    target = dt.date(2026, 8, 29)
    assert skeleton.collect_missing(target) == []
    assert skeleton.collect_last_seen(target) == ['疎な指標 6日前（08-23）']


def test_daily_source_absence_is_still_reported(data_root, monkeypatch):
    """毎日あるはずのソースが欠けたら従来どおり欠測として出す"""
    _write(data_root, 'daily.csv', ['2026-08-28'])
    monkeypatch.setattr(sources, 'DAILY_SOURCES', [('daily', 'd/daily.csv', 'date')])
    monkeypatch.setattr(sources, 'SPARSE_SOURCES', [])

    assert skeleton.collect_missing(dt.date(2026, 8, 29)) == ['daily']


def test_sparse_source_never_recorded(data_root, monkeypatch):
    """一度も記録が無い疎な指標は「記録なし」と出す（0日前と誤読させない）"""
    _write(data_root, 'sparse.csv', [])
    monkeypatch.setattr(sources, 'DAILY_SOURCES', [])
    monkeypatch.setattr(sources, 'SPARSE_SOURCES', [_sparse()])

    assert skeleton.collect_last_seen(dt.date(2026, 8, 29)) == ['疎な指標 記録なし']


# --- 疎な指標の期限切れ（config/measurements.yaml の expect_every_days） ---

def test_sparse_overdue_only_when_elapsed_exceeds_interval(data_root, monkeypatch):
    """経過日数が間隔を超えたものだけ期限切れ。ちょうど間隔の日と null には付けない"""
    _write(data_root, 'over.csv', ['2026-08-21'])   # 8日前
    _write(data_root, 'edge.csv', ['2026-08-22'])   # 7日前
    _write(data_root, 'free.csv', ['2026-08-01'])   # 28日前・間隔なし
    monkeypatch.setattr(sources, 'SPARSE_SOURCES', [
        _sparse('over', every=7), _sparse('edge', every=7), _sparse('free')])

    rows = skeleton.collect_sparse(dt.date(2026, 8, 29))
    assert [r['overdue'] for r in rows] == [True, False, None]
    assert skeleton.collect_last_seen(dt.date(2026, 8, 29)) == [
        'over 8日前（08-21）・期限切れ（7日ごと）',
        'edge 7日前（08-22）',
        'free 28日前（08-01）',
    ]


def test_sparse_never_recorded_is_overdue_only_with_interval(data_root, monkeypatch):
    _write(data_root, 'a.csv', [])
    _write(data_root, 'b.csv', [])
    monkeypatch.setattr(sources, 'SPARSE_SOURCES', [_sparse('a', every=7), _sparse('b')])

    assert skeleton.collect_last_seen(dt.date(2026, 8, 29)) == [
        'a 記録なし・期限切れ（7日ごと）', 'b 記録なし']


def test_state_shows_sparse_table(data_root, monkeypatch):
    _write(data_root, 'bp.csv', ['2026-08-21'])
    _write(data_root, 'bowel.csv', ['2026-08-29'])
    monkeypatch.setattr(sources, 'SPARSE_SOURCES', [
        _sparse('bp', name='血圧', every=7, when='ふらつきの日'), _sparse('bowel', name='排便')])
    for mod, name in ((metrics, 'collect_metrics'), (streaks, 'collect_streaks'),
                      (state, 'collect_open_actions'), (pipeline, 'collect_pipeline')):
        monkeypatch.setattr(mod, name, lambda *a: [])
    monkeypatch.setattr(pipeline, 'collect_last_run', lambda: None)
    monkeypatch.setattr(skeleton, 'warn_unwritten', lambda target: [])

    out = state.render_state(dt.date(2026, 8, 29))
    assert '| 指標 | 最終 | 経過 | 間隔 | 判定 | 測るとき |' in out
    assert '| 血圧 | 08-21 | 8日前 | 7日ごと | 期限切れ | ふらつきの日 |' in out
    assert '| 排便 | 08-29 | 当日 | - | - | - |' in out


# --- 排便（Bristol） ---

def _write_bowel(root, rows):
    """rows: (timestamp, bristol) のリスト。bristol は None で未回答"""
    (root / 'data').mkdir(exist_ok=True)
    body = ''.join(f"{ts},{ts[:10]},{'' if b is None else b}\n" for ts, b in rows)
    (root / 'data' / 'bowel.csv').write_text('timestamp,date,bristol\n' + body,
                                             encoding='utf-8')


def test_bowel_absent_csv_is_none(data_root):
    """CSV が無ければ None。骨組みに「排便」の行自体を出さない"""
    assert skeleton.collect_bowel(dt.date(2026, 9, 1)) is None


def test_bowel_counts_and_categories(data_root):
    _write_bowel(data_root, [
        ('2026-09-01 07:12:00', 2),
        ('2026-09-01 19:40:00', 4),
        ('2026-08-30 08:05:00', 7),
        # 窓の外（7日前より古い）。直近7日に混ぜない
        ('2026-08-20 08:00:00', 4),
    ])
    got = skeleton.collect_bowel(dt.date(2026, 9, 1))

    assert got['today'] == [2, 4]
    assert got['week_count'] == 3
    assert got['week_days'] == 2
    assert got['week_categories'] == {'硬い': 1, '正常': 1, 'ゆるい': 1}


def test_bowel_no_record_today_is_not_zero(data_root):
    """当日に記録が無い日を「0回」と書かない

    記録の無い日が未記録なのか出なかったのか判別できない。0 と書くと
    便秘として集計に混ざる（欠測の捏造）。
    """
    _write_bowel(data_root, [('2026-08-30 08:05:00', 4)])
    got = skeleton.collect_bowel(dt.date(2026, 9, 1))

    assert got['today'] == []
    assert got['today_rows'] == 0
    assert '記録なし' in skeleton._fmt_bowel(got)
    assert '0回' not in skeleton._fmt_bowel(got)


def test_bowel_unparseable_type_is_not_dropped_silently(data_root):
    """送信はあったが型が読めない日を「記録なし」にしない"""
    _write_bowel(data_root, [('2026-09-01 07:12:00', None)])
    got = skeleton.collect_bowel(dt.date(2026, 9, 1))

    assert got['today'] == []
    assert got['today_rows'] == 1
    assert '型 不明' in skeleton._fmt_bowel(got)


# --- 日次記録（旧 manual.csv からの読み先差し替え、Issue #137） ---

def _write_daily_morning(root, rows):
    """rows: dict のリスト。欠けているキーは空欄で埋める

    列は data/daily_morning.csv の実物と揃える
    （date, updated_at, source, mind_score, body_score, head_score,
    sleep_score, comment）。
    """
    (root / 'data').mkdir(exist_ok=True)
    cols = ['date', 'updated_at', 'source', 'mind_score', 'body_score',
            'head_score', 'sleep_score', 'comment']
    lines = [','.join(cols)]
    for row in rows:
        lines.append(','.join(str(row.get(c, '')) for c in cols))
    (root / 'data' / 'daily_morning.csv').write_text(
        '\n'.join(lines) + '\n', encoding='utf-8')


def _write_daily_evening(root, rows):
    """rows: dict のリスト。欠けているキーは空欄で埋める

    列は data/daily_evening.csv の実物と揃える（source が無い点が朝と違う）。
    """
    (root / 'data').mkdir(exist_ok=True)
    cols = ['date', 'updated_at', 'mind_score', 'body_score', 'head_score',
            'satisfaction', 'achievement', 'comment']
    lines = [','.join(cols)]
    for row in rows:
        lines.append(','.join(str(row.get(c, '')) for c in cols))
    (root / 'data' / 'daily_evening.csv').write_text(
        '\n'.join(lines) + '\n', encoding='utf-8')


def test_collect_metrics_reads_daily_morning_mind_body_sleep(data_root):
    """移行済みの daily_morning.csv に対し、主観 mind/body/sleep が欠測にならない

    #137 の回帰: 差し替え前は data/manual.csv を読んでいたので、パスを
    daily_morning.csv に変えただけで欠測に戻らないことを固定する。
    """
    _write_daily_morning(data_root, [
        {'date': '2026-08-30', 'source': 'sheet', 'mind_score': 2,
         'body_score': 3, 'sleep_score': 4},
        {'date': '2026-09-05', 'source': 'sheet', 'mind_score': 4,
         'body_score': 5, 'sleep_score': 3},
    ])

    by_label = {m['label']: m for m in metrics.collect_metrics(dt.date(2026, 9, 5))}

    assert by_label['主観 mind']['today'] == 4.0
    assert by_label['主観 body']['today'] == 5.0
    assert by_label['主観 sleep']['today'] == 3.0


def test_collect_metrics_reads_mixed_sheet_and_form_source(data_root):
    """source 列が sheet/form 混在でも区別なく読める"""
    _write_daily_morning(data_root, [
        {'date': '2026-09-04', 'source': 'sheet', 'mind_score': 2,
         'body_score': 2, 'sleep_score': 2},
        {'date': '2026-09-05', 'source': 'form', 'mind_score': 5,
         'body_score': 5, 'head_score': 4, 'sleep_score': 5},
    ])

    by_label = {m['label']: m for m in metrics.collect_metrics(dt.date(2026, 9, 5))}

    assert by_label['主観 mind']['today'] == 5.0
    assert by_label['主観 head']['today'] == 4.0


def test_collect_metrics_head_score_all_missing_is_not_an_error(data_root):
    """head_score が全欠測でも例外を出さず、その指標は欠測として扱う

    manual.csv からの移行分（旧91行）は head_score を持たない。
    """
    _write_daily_morning(data_root, [
        {'date': '2026-09-05', 'source': 'sheet', 'mind_score': 3,
         'body_score': 3, 'sleep_score': 3},
    ])

    by_label = {m['label']: m for m in metrics.collect_metrics(dt.date(2026, 9, 5))}

    assert by_label['主観 head']['today'] is None
    assert by_label['主観 head']['recent'] is None


def test_collect_comment_reads_daily_morning(data_root):
    _write_daily_morning(data_root, [
        {'date': '2026-09-05', 'source': 'form', 'mind_score': 3,
         'comment': 'うつで11時起床'},
    ])

    assert skeleton.collect_comment(dt.date(2026, 9, 5)) == 'うつで11時起床'


def test_state_series_head_all_missing_does_not_raise(data_root):
    """_state_series が head_score 全欠測でも例外を出さない（ストリーク判定側）"""
    _write_daily_morning(data_root, [
        {'date': '2026-09-05', 'source': 'sheet', 'mind_score': 1,
         'body_score': 1, 'sleep_score': 1},
    ])

    series = streaks._state_series(dt.date(2026, 9, 5))

    assert 'head' not in series
    assert series['mind'].loc[pd.Timestamp('2026-09-05')] == 1


# --- metrics_daily.csv（Issue #139: 日次指標の横持ちCSV） ---

def _write_sleep(root, rows):
    """rows: (dateOfSleep, minutesAsleep, efficiency, wakeCount) のリスト

    timeInBed は collect_metrics() が計算する睡眠負債（build_debt_calculator）
    が要求するために足す。metrics_daily.csv には出ない列だが、collect_metrics()
    が例外なく走るために必要
    """
    (root / 'data' / 'wearable').mkdir(parents=True, exist_ok=True)
    lines = ['dateOfSleep,isMainSleep,minutesAsleep,timeInBed,efficiency,wakeCount']
    for date, minutes, eff, wake in rows:
        lines.append(f'{date},True,{minutes},{minutes},{eff},{wake}')
    (root / 'data' / 'wearable' / 'sleep.csv').write_text(
        '\n'.join(lines) + '\n', encoding='utf-8')


def _write_series_csv(root, name, column, rows):
    """data/wearable/{name}.csv を date,{column} で書く。rows: (date, value)"""
    (root / 'data' / 'wearable').mkdir(parents=True, exist_ok=True)
    lines = [f'date,{column}']
    lines += [f'{date},{value}' for date, value in rows]
    (root / 'data' / 'wearable' / name).write_text(
        '\n'.join(lines) + '\n', encoding='utf-8')


def _write_innerscan(root, rows):
    """data/healthplanet_innerscan.csv を date,weight,body_fat_rate,body_water_rate で書く

    body_water_rate は空にする。実データの列を揃えるためだけに置く
    """
    (root / 'data').mkdir(exist_ok=True)
    lines = ['date,weight,body_fat_rate,body_water_rate']
    lines += [f'{date},{weight},{fat},' for date, weight, fat in rows]
    (root / 'data' / 'healthplanet_innerscan.csv').write_text(
        '\n'.join(lines) + '\n', encoding='utf-8')


@pytest.fixture
def metrics_root(data_root, monkeypatch, tmp_path):
    """metrics_daily.csv の書き先も一時ディレクトリへ向ける"""
    monkeypatch.setattr(paths, 'METRICS_FILE', tmp_path / 'reports' / 'metrics_daily.csv')
    return data_root


def _seed_metrics_sources(root):
    """3日分の指標を各ソースに書く。2026-09-02 は主観だけ欠測にする"""
    _write_sleep(root, [
        ('2026-09-01', 450, 90, 3),
        ('2026-09-02', 420, 85, 2),
        ('2026-09-03', 480, 88, 4),
    ])
    _write_series_csv(root, 'hrv.csv', 'daily_rmssd', [
        ('2026-09-01', 40.0), ('2026-09-02', 38.0), ('2026-09-03', 45.0),
    ])
    _write_series_csv(root, 'heart_rate.csv', 'resting_heart_rate', [
        ('2026-09-01', 50), ('2026-09-02', 49), ('2026-09-03', 48),
    ])
    _write_series_csv(root, 'breathing_rate.csv', 'breathing_rate', [
        ('2026-09-01', 15.0), ('2026-09-02', 15.5), ('2026-09-03', 16.0),
    ])
    _write_series_csv(root, 'activity.csv', 'steps', [
        ('2026-09-01', 3000), ('2026-09-02', 1000), ('2026-09-03', 5000),
    ])
    _write_innerscan(root, [
        ('2026-09-01', 60.0, 16.0), ('2026-09-03', 61.0, 16.5),
    ])
    _write_daily_morning(root, [
        {'date': '2026-09-01', 'source': 'sheet', 'mind_score': 3,
         'body_score': 3, 'sleep_score': 3},
        # 2026-09-02 は主観の記録なし（欠測のまま）
        {'date': '2026-09-03', 'source': 'sheet', 'mind_score': 4,
         'body_score': 4, 'head_score': 4, 'sleep_score': 4},
    ])
    # 夜は 2026-09-02 だけ記録がある（朝は 09-02 が欠測なので、夜だけの日になる。
    # 09-01/09-03 は朝だけの日）
    _write_daily_evening(root, [
        {'date': '2026-09-02', 'mind_score': 5, 'body_score': 5,
         'head_score': 5, 'satisfaction': 4, 'achievement': 3},
    ])


def test_metrics_daily_csv_excludes_zero_filled_columns(metrics_root):
    """sleep_debt は 0 埋め列なので出さない"""
    _seed_metrics_sources(metrics_root)
    metrics.write_metrics_csv()

    df = pd.read_csv(paths.METRICS_FILE)
    assert 'sleep_debt' not in df.columns


def test_metrics_daily_csv_missing_cells_stay_empty(metrics_root):
    """記録の無い日のセルは空のまま。0 に埋めない"""
    _seed_metrics_sources(metrics_root)
    metrics.write_metrics_csv()

    df = pd.read_csv(paths.METRICS_FILE, index_col='date')
    assert pd.isna(df.loc['2026-09-02', 'mind_score'])
    assert pd.isna(df.loc['2026-09-02', 'weight'])


def test_metrics_daily_csv_is_full_overwrite(metrics_root):
    """再生成すると、既存ファイルの余分な行は消える（merge も追記もしない）"""
    _seed_metrics_sources(metrics_root)
    metrics.write_metrics_csv()

    stale_path = paths.METRICS_FILE
    stale = pd.read_csv(stale_path, index_col='date')
    stale.loc['1999-01-01'] = stale.iloc[0]
    stale.to_csv(stale_path)

    metrics.write_metrics_csv()

    df = pd.read_csv(stale_path, index_col='date')
    assert '1999-01-01' not in df.index


def test_metrics_daily_csv_readable_with_date_index_and_corr(metrics_root):
    """date を index に読め、数値列同士の corr() が例外なく通る"""
    _seed_metrics_sources(metrics_root)
    metrics.write_metrics_csv()

    df = pd.read_csv(paths.METRICS_FILE, index_col='date')
    corr = df[['hrv', 'mind_score']].dropna().corr()
    assert corr.loc['hrv', 'mind_score'] == pytest.approx(1.0)


def test_metrics_frame_matches_collect_metrics_today(metrics_root):
    """_metrics_frame() の当日値が collect_metrics() の today と一致する

    同じソースから読んでいることの固定。ここがズレると骨組み(STATE.md)と
    metrics_daily.csv で数字が食い違う。
    """
    _seed_metrics_sources(metrics_root)
    target = dt.date(2026, 9, 3)

    frame = metrics._metrics_frame(pd.Timestamp('2026-09-01'), pd.Timestamp(target))
    today = frame.loc[pd.Timestamp(target)]

    by_label = {m['label']: m for m in metrics.collect_metrics(target)}
    assert today['hrv'] == by_label['HRV']['today']
    assert today['rhr'] == by_label['RHR']['today']
    assert today['breathing_rate'] == by_label['BR']['today']
    assert today['steps'] == by_label['歩数']['today']
    assert today['weight'] == by_label['体重']['today']
    assert today['body_fat'] == by_label['体脂肪率']['today']
    assert today['sleep_hours'] == by_label['睡眠時間']['today']
    assert today['sleep_efficiency'] == by_label['睡眠効率']['today']
    assert today['wake_count'] == by_label['中途覚醒']['today']
    assert today['mind_score'] == by_label['主観 mind']['today']
    assert today['body_score'] == by_label['主観 body']['today']
    assert today['head_score'] == by_label['主観 head']['today']
    assert today['sleep_score'] == by_label['主観 sleep']['today']


# --- 夜の主観5指標（Issue #157: metrics_daily.csv / STATE.md への追加） ---

def test_metrics_daily_csv_gains_five_evening_columns(metrics_root):
    _seed_metrics_sources(metrics_root)
    metrics.write_metrics_csv()

    df = pd.read_csv(paths.METRICS_FILE, index_col='date')
    for col in ('mind_pm', 'body_pm', 'head_pm', 'satisfaction', 'achievement'):
        assert col in df.columns


def test_metrics_daily_csv_one_sided_day_is_empty_not_zero(metrics_root):
    """朝だけ・夜だけ記録した日で、他方の列は 0 でなく空のまま"""
    _seed_metrics_sources(metrics_root)
    metrics.write_metrics_csv()

    df = pd.read_csv(paths.METRICS_FILE, index_col='date')
    # 2026-09-02 は夜だけ記録がある -> 朝の mind_score は空
    assert pd.isna(df.loc['2026-09-02', 'mind_score'])
    assert df.loc['2026-09-02', 'mind_pm'] == 5
    # 2026-09-03 は朝だけ記録がある -> 夜の mind_pm は空
    assert df.loc['2026-09-03', 'mind_score'] == 4
    assert pd.isna(df.loc['2026-09-03', 'mind_pm'])
    assert 'mind_pm_mean' not in df.columns


def test_metrics_daily_csv_still_readable_with_date_index_and_corr(metrics_root):
    """5列追加後も pd.read_csv(index_col='date').corr() が例外なく動く（回帰）"""
    _seed_metrics_sources(metrics_root)
    metrics.write_metrics_csv()

    df = pd.read_csv(paths.METRICS_FILE, index_col='date')
    corr = df.corr(numeric_only=True)
    assert 'satisfaction' in corr.columns


def test_collect_metrics_includes_evening_five_specs(metrics_root):
    """collect_metrics()（STATE.md の現在値表）にも夜の5指標が増える（意図した仕様）"""
    _seed_metrics_sources(metrics_root)

    by_label = {m['label']: m for m in metrics.collect_metrics(dt.date(2026, 9, 2))}

    assert by_label['主観 mind(夜)']['today'] == 5.0
    assert by_label['満足感']['today'] == 4.0
    assert by_label['達成感']['today'] == 3.0


# --- 予定（Google Calendar） ---

CALENDAR_HEADER = 'id,calendar_id,summary,location,start,end,all_day,event_type,status,updated\n'


def _write_calendar(root, rows):
    (root / 'data' / 'calendar').mkdir(parents=True, exist_ok=True)
    (root / 'data' / 'calendar' / 'events.csv').write_text(CALENDAR_HEADER + ''.join(rows),
                                                           encoding='utf-8')


def _stub_other_sections(monkeypatch):
    monkeypatch.setattr(metrics, 'collect_metrics', lambda target: [])
    monkeypatch.setattr(skeleton, 'collect_missing', lambda target: [])
    monkeypatch.setattr(skeleton, 'collect_comment', lambda target: None)
    monkeypatch.setattr(skeleton, 'collect_bowel', lambda target: None)
    monkeypatch.setattr(skeleton, 'collect_last_seen', lambda target: [])


def test_skeleton_shows_schedule_line_for_covered_day(data_root, monkeypatch):
    _stub_other_sections(monkeypatch)
    _write_calendar(data_root, [
        'a1,primary,宿泊,,2026-10-13,2026-10-16,True,default,confirmed,\n',
        'a2,primary,移動,,2026-10-14T12:20:00+09:00,2026-10-14T14:00:00+09:00,'
        'False,default,confirmed,\n',
    ])
    out = skeleton.render_skeleton(dt.date(2026, 10, 14))
    assert '**予定**: 宿泊（終日）、移動 12:20-14:00' in out


def test_skeleton_omits_schedule_line_when_no_event(data_root, monkeypatch):
    _stub_other_sections(monkeypatch)
    _write_calendar(data_root, [
        'a1,primary,宿泊,,2026-10-13,2026-10-16,True,default,confirmed,\n',
    ])
    # 排他端の日にはかからない
    assert '**予定**' not in skeleton.render_skeleton(dt.date(2026, 10, 16))
    # CSV が無い環境でも行を出さずに通る
    (data_root / 'data' / 'calendar' / 'events.csv').unlink()
    assert '**予定**' not in skeleton.render_skeleton(dt.date(2026, 10, 14))


# --- 握力（Issue #338） ---

def test_metrics_daily_csv_grip_column_keeps_unmeasured_days_empty(metrics_root):
    """握力を測らなかった日は 0 でなく空。grip.csv の無い日を捏造しない"""
    _seed_metrics_sources(metrics_root)
    (metrics_root / 'data').mkdir(exist_ok=True)
    (metrics_root / 'data' / 'grip.csv').write_text(
        'date,updated_at,grip_kg\n2026-09-01,2026-09-01 07:00:00,39.0\n'
        '2026-09-03,2026-09-03 07:00:00,41.5\n', encoding='utf-8')
    metrics.write_metrics_csv()

    df = pd.read_csv(paths.METRICS_FILE, index_col='date')
    assert df.loc['2026-09-01', 'grip'] == 39.0
    assert pd.isna(df.loc['2026-09-02', 'grip'])
    assert df.loc['2026-09-03', 'grip'] == 41.5


def test_metrics_daily_csv_without_grip_csv_has_empty_column(metrics_root):
    _seed_metrics_sources(metrics_root)
    metrics.write_metrics_csv()

    df = pd.read_csv(paths.METRICS_FILE, index_col='date')
    assert 'grip' in df.columns
    assert df['grip'].isna().all()
