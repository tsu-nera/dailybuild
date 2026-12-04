#!/usr/bin/env python
# coding: utf-8
"""
ジャーナルの骨組み（数値・変化・欠測）を週ファイルへ追記する

gtd の reviewing-health の記録手順は対話が主目的で、人がレビューを回さないと1行も残らない。
実際 2026-08-07 から3週間、うつエピソードで HRV が大きく動いた期間が丸ごと
空いた。記録が最も必要な状態が、記録が最も途切れやすい状態と一致している。

そこで数値の骨組みだけを機械が毎日書く。考察・Action Plan は gtd の reviewing-health の記録手順が
`<!-- review:start -->` 区間へ書き、機械はその不在を警告するだけ。骨組みは
`<!-- skeleton:start -->` 〜 `<!-- skeleton:end -->` に囲まれており、
再実行するとこの区間だけを差し替える。区間外に書かれた考察は保持する。

**マーカーを持たない既存エントリには一切触れない。** journal 移行前に人と
agent が書いた日次エントリ（2026-08-07 など）を機械が書き換えないため。

同時に `reports/journal/STATE.md` を全上書きで生成する。週ファイルが
「その日そう判断した」という**不変の経過**なのに対し、STATE.md は
「いま何がどうなっているか」という**揮発する現在値**で、性質が正反対のため
別ファイルに分けてある。ストリーク（連続日数）と鮮度は毎日計算し直せるので
agent に書かせない。書かせると毎日言い換えが発生して事実が漂流する。

Usage:
    uv run scripts/journal_skeleton.py                 # 今日
    uv run scripts/journal_skeleton.py --date 2026-08-20
    uv run scripts/journal_skeleton.py --since 2026-08-10   # 範囲を遡って生成
    uv run scripts/journal_skeleton.py --state-only    # STATE.md だけ作り直す
"""

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

import pandas as pd

project_root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project_root / 'src'))

from lib.analytics import mind as mind_lib  # noqa: E402
from lib.analytics import sleep as sleep_lib  # noqa: E402
from lib.analytics import workout as workout_lib  # noqa: E402
from lib import exercise_source, hevy_csv  # noqa: E402
from lib.bowel.render import CATEGORY_BOUNDS  # noqa: E402
from lib.analytics.sleep.sleep_analysis import calc_sleep_timing  # noqa: E402
from lib.analytics.body_composition import load_body_composition  # noqa: E402
from lib.analytics.weight_daily import load_weight_daily  # noqa: E402
from lib import forms_registry, gcalendar  # noqa: E402
from lib.measurements_registry import Measurement, load_measurements  # noqa: E402
from lib.utils.private_data import ensure_dir, require_private_write  # noqa: E402

BASE_DIR = project_root
JOURNAL_DIR = BASE_DIR / 'reports' / 'journal'
INDEX_FILE = JOURNAL_DIR / 'JOURNAL.md'
STATE_FILE = JOURNAL_DIR / 'STATE.md'
METRICS_FILE = BASE_DIR / 'reports' / 'metrics_daily.csv'
WEIGHT_FILE = BASE_DIR / 'reports' / 'weight_daily.csv'
ACTIONS_FILE = JOURNAL_DIR / 'ACTIONS.md'

WEEKDAY_JA = ['月', '火', '水', '木', '金', '土', '日']

START_MARKER = '<!-- skeleton:start -->'
END_MARKER = '<!-- skeleton:end -->'

# 散文側のマーカー。書くのは agent（gtd の reviewing-health の記録手順）で、機械は不在を検出するだけ。
REVIEW_MARKER = '<!-- review:start -->'
WEEKLY_MARKER = '<!-- weekly:start -->'

# Google Forms のレジストリ。どのフォームが生きているか（登録）は yaml が持ち、
# 主観スコア・排便の集計のようなフォーム固有の読み方（解釈）はここに残す
FORMS = forms_registry.load_forms()

# 毎日あるはずのソース。当日の行が無ければ欠測として出す。(ラベル, パス, 日付列)
DAILY_SOURCES = [
    ('sleep', 'data/wearable/sleep.csv', 'dateOfSleep'),
    ('hrv', 'data/wearable/hrv.csv', 'date'),
    ('rhr', 'data/wearable/heart_rate.csv', 'date'),
    ('breathing_rate', 'data/wearable/breathing_rate.csv', 'date'),
    ('activity', 'data/wearable/activity.csv', 'date'),
    ('temperature_skin', 'data/wearable/temperature_skin.csv', 'date'),
    ('daily_morning', 'data/daily_morning.csv', 'date'),
]

# 疎なソース。測る日と測らない日があるのが常態なので、当日の不在を欠測として
# 出さない。毎日「欠測」と書くと故障と未記録が同じ見た目になり、しかも毎日出る
# 警告は読み飛ばされる。代わりに最終記録からの経過日数を出し、判断は読み手に渡す。
#
# 手入力の指標は config/measurements.yaml が持つ（間隔 expect_every_days と
# 測るきっかけ when つき）。経過日数が間隔を超えたものに期限切れの印を付ける。
#
# フォームの行は config/forms.yaml の cadence: sparse から足す（排便など）。
# フォームは間隔を持たないので期限切れ判定をしない。
# 排便は DAILY_SOURCES に入れない。記録の無い日が「未記録」なのか
# 「出なかった」なのか原理的に判別できないため、当日の不在を欠測として
# 毎日出すと故障と未記録が同じ見た目になる（SPARSE_SOURCES の趣旨）
def sparse_sources(forms, measurements) -> list[Measurement]:
    return list(measurements) + [
        Measurement(key=f.key, name=f.short_name, csv=f.csv, date_column=f.date_column)
        for f in forms_registry.sparse_forms(forms)]


SPARSE_SOURCES = sparse_sources(FORMS, load_measurements())


def _read(path, date_column):
    """CSV を日付 index の DataFrame として読む。無ければ空を返す"""
    full = BASE_DIR / path
    if not full.exists():
        return pd.DataFrame()
    df = pd.read_csv(full)
    if df.empty or date_column not in df.columns:
        return pd.DataFrame()
    df['_date'] = pd.to_datetime(df[date_column], errors='coerce').dt.normalize()
    return df.dropna(subset=['_date'])


def _sleep_timing(lo, hi):
    """入眠潜時・起床後臥床を sleep_levels.csv から求める

    sleep.csv の minutesToFallAsleep / minutesAfterWakeup は使えない。
    2026-05 の Google Health 移行以降ずっと 0 が入っており、実測値ではなく
    「埋まらなくなった列」になっている（移行前は非ゼロ）。0 をそのまま
    載せると起床後臥床が常にゼロだったことになり、起床困難の記録が消える。
    """
    df = _read('data/wearable/sleep_levels.csv', 'dateOfSleep')
    if df.empty:
        return {}
    df = df[(df['_date'] >= lo) & (df['_date'] <= hi)]
    if df.empty:
        return {}
    return calc_sleep_timing(df)


def _sleep_debt_series(lo, hi):
    """lo〜hi の各日について睡眠負債(h)を返す

    レポートと同じ build_debt_calculator を使う。条件（必要睡眠 7.75h・14日窓・
    recency_linear）を片方だけ変えると、同じ日について2つの負債が出て
    どちらが正か分からなくなる。
    """
    df = _read('data/wearable/sleep.csv', 'dateOfSleep')
    if df.empty:
        return pd.DataFrame()
    calc = sleep_lib.build_debt_calculator(df)
    rows = []
    for day in pd.date_range(lo, hi, freq='D'):
        try:
            result = calc.calculate(end_date=day,
                                    weight_method=sleep_lib.DEBT_WEIGHT_METHOD)
        except ValueError:
            # 窓内のデータが min_data_points 未満。負債を出せない日は落とす
            continue
        rows.append({'_date': day, 'debt': result.sleep_debt_hours})
    return pd.DataFrame(rows)


def _main_sleep(df):
    """主睡眠だけに絞る。昼寝を睡眠時間として数えないため"""
    if df.empty or 'isMainSleep' not in df.columns:
        return df
    flag = df['isMainSleep'].astype(str).str.lower().isin(['true', '1'])
    return df[flag]


# 日次指標の元データ。source key -> (path, 日付列)。collect_metrics() と
# _metrics_frame() の両方が同じソースを読むための単一の定義
_SOURCE_PATHS = {
    'sleep': ('data/wearable/sleep.csv', 'dateOfSleep'),
    'hrv': ('data/wearable/hrv.csv', 'date'),
    'rhr': ('data/wearable/heart_rate.csv', 'date'),
    'br': ('data/wearable/breathing_rate.csv', 'date'),
    'act': ('data/wearable/activity.csv', 'date'),
    'man': ('data/daily_morning.csv', 'date'),
    'eve': ('data/daily_evening.csv', 'date'),
    # 握力だけの1問フォーム（Issue #338）。値はその朝の左右の最大値
    'grip': ('data/grip.csv', 'date'),
}
# 体組成（'body'）は CSV でなく lib.analytics.body_composition の窓口から読む（_source()）。
# body レポート・Grafana と同じ窓口なので、骨組みとレポートで数字が食い違わない
_SOURCE_KEYS = (*_SOURCE_PATHS, 'body')


def _source(key):
    """_SOURCE_KEYS の元データを _read() と同じ形（_date 列つき）で返す。無ければ空"""
    if key != 'body':
        return _read(*_SOURCE_PATHS[key])
    df = load_body_composition(BASE_DIR)
    if df.empty:
        return pd.DataFrame()
    return df.assign(_date=df['date'])

# (英語列名, 日本語ラベル, ソースキー, 値の取り出し方, 単位, 桁数)
# collect_metrics()（STATE.md の現在値表）と _metrics_frame()（metrics_daily.csv）
# が共有する。片方だけ直すとレポート間で数字が食い違うため
_METRIC_SPECS = [
    ('sleep_hours', '睡眠時間', 'sleep', lambda d: d['minutesAsleep'] / 60, 'h', 1),
    ('sleep_efficiency', '睡眠効率', 'sleep', lambda d: d['efficiency'], '%', 0),
    ('sleep_latency', '入眠潜時', 'tdf', lambda d: d['fall_asleep'], '分', 0),
    ('minutes_after_wakeup', '起床後臥床', 'tdf', lambda d: d['after_wake'], '分', 0),
    ('wake_count', '中途覚醒', 'sleep', lambda d: d['wakeCount'], '回', 0),
    ('hrv', 'HRV', 'hrv', lambda d: d['daily_rmssd'], 'ms', 1),
    ('rhr', 'RHR', 'rhr', lambda d: d['resting_heart_rate'], 'bpm', 0),
    ('breathing_rate', 'BR', 'br', lambda d: d['breathing_rate'], '/min', 1),
    ('steps', '歩数', 'act', lambda d: d['steps'], '', 0),
    ('weight', '体重', 'body', lambda d: d['weight'], 'kg', 1),
    ('body_fat', '体脂肪率', 'body', lambda d: d['body_fat_rate'], '%', 1),
    # BIA の筋肉量・体脂肪率の振れが水分の振れかを見分けるために並べる
    ('body_water', '体水分率', 'body', lambda d: d['body_water_rate'], '%', 1),
    # 末梢の疲れ（#24）は普段の値からの低下で読む。HRV/RHR に映らない側の計器
    ('grip', '握力', 'grip', lambda d: d['grip_kg'], 'kg', 1),
    ('mind_score', '主観 mind', 'man', lambda d: d['mind_score'], '', 1),
    ('body_score', '主観 body', 'man', lambda d: d['body_score'], '', 1),
    ('head_score', '主観 head', 'man', lambda d: d['head_score'], '', 1),
    ('sleep_score', '主観 sleep', 'man', lambda d: d['sleep_score'], '', 1),
    # 夜の主観5指標（Issue #157）。'man'（朝）とは別ソースキー。satisfaction/achievement
    # に接尾辞を付けないのは、夜にしか存在せず朝夜の軸を持たない量だから
    ('mind_pm', '主観 mind(夜)', 'eve', lambda d: d['mind_score'], '', 1),
    ('body_pm', '主観 body(夜)', 'eve', lambda d: d['body_score'], '', 1),
    ('head_pm', '主観 head(夜)', 'eve', lambda d: d['head_score'], '', 1),
    ('satisfaction', '満足感', 'eve', lambda d: d['satisfaction'], '', 1),
    ('achievement', '達成感', 'eve', lambda d: d['achievement'], '', 1),
]


def _load_sources(lo, hi) -> dict:
    """collect_metrics() / _metrics_frame() が共有する元データを読む

    tdf（入眠潜時・起床後臥床）だけ lo〜hi で絞る。sleep_levels.csv 由来の
    計算が日ごとに閉じているため、範囲を広げても各日の値は変わらない。
    """
    sleep = _main_sleep(_source('sleep'))
    if not sleep.empty:
        sleep = sleep.groupby('_date').first().reset_index()

    timing = _sleep_timing(lo, hi)
    if timing:
        tdf = pd.DataFrame([
            {'_date': pd.to_datetime(k),
             'fall_asleep': v['minutes_to_fall_asleep'],
             'after_wake': v['minutes_after_wakeup']}
            for k, v in timing.items()
        ])
    else:
        tdf = pd.DataFrame()

    return {
        'sleep': sleep,
        'hrv': _source('hrv'),
        'rhr': _source('rhr'),
        'br': _source('br'),
        'act': _source('act'),
        'man': _source('man'),
        'eve': _source('eve'),
        'body': _source('body'),
        'grip': _source('grip'),
        'tdf': tdf,
    }


def _series_for(df, pick):
    """spec の pick 関数を適用し、日付 index の数値 Series にする。空なら None"""
    if df.empty:
        return None
    series = pd.to_numeric(pick(df), errors='coerce')
    series.index = df['_date'].values
    return series


def _window_mean(series, lo, hi):
    if series is None:
        return None
    w = series[(series.index >= lo) & (series.index <= hi)].dropna()
    return float(w.mean()) if len(w) else None


def _metric_row(label, series, ts, recent, prior, unit, digits) -> dict:
    if series is None:
        return {'label': label, 'unit': unit, 'digits': digits,
                'today': None, 'recent': None, 'prior': None}
    today = series[series.index == ts].dropna()
    return {
        'label': label, 'unit': unit, 'digits': digits,
        'today': float(today.iloc[0]) if len(today) else None,
        'recent': _window_mean(series, *recent),
        'prior': _window_mean(series, *prior),
    }


def collect_metrics(target: dt.date) -> list[dict]:
    """当日値・直近7日平均・前7日平均を指標ごとに集める"""
    ts = pd.Timestamp(target)
    recent = (ts - pd.Timedelta(days=6), ts)
    prior = (ts - pd.Timedelta(days=13), ts - pd.Timedelta(days=7))

    sources = _load_sources(prior[0], ts)
    debt = _sleep_debt_series(prior[0], ts)

    rows = []
    for col, label, key, pick, unit, digits in _METRIC_SPECS:
        series = _series_for(sources[key], pick)
        rows.append(_metric_row(label, series, ts, recent, prior, unit, digits))
        if col == 'wake_count':
            # 睡眠負債は metrics_daily.csv に出さない列なので _METRIC_SPECS に
            # 無いが、STATE.md の現在値表には元の並び通り中途覚醒の次に挟む
            debt_series = _series_for(debt, lambda d: d['debt'])
            rows.append(_metric_row('睡眠負債', debt_series, ts, recent, prior, 'h', 1))
    return rows


def _metrics_frame(lo: pd.Timestamp, hi: pd.Timestamp) -> pd.DataFrame:
    """日付 index × 指標（英語 snake_case 列）の横持ちフレーム

    reports/metrics_daily.csv の生成元。collect_metrics() が当日値・直近7日
    平均・前7日平均へ畳む直前の日次系列を、畳まずにそのまま返す。

    sleep_debt は意図的に含めない。欠測日を睡眠0hで計上して膨張し、相関では
    実データとして扱われてしまう。累積量なので単日の欠測補正もできない。
    _state_series() のストリーク用途に閉じ込めたままにする。
    欠測は欠測のまま（空セル）にする。fillna(0) はしない。
    """
    sources = _load_sources(lo, hi)
    index = pd.date_range(lo, hi, freq='D')
    out = pd.DataFrame(index=index)
    out.index.name = 'date'
    for col, _label, key, pick, _unit, _digits in _METRIC_SPECS:
        series = _series_for(sources[key], pick)
        if series is None:
            out[col] = pd.NA
            continue
        # 同一日に複数行あるソースは先勝ちにする（today.iloc[0] と同じ扱い）
        out[col] = series.groupby(level=0).first().reindex(index)
    return out


def collect_missing(target: dt.date) -> list[str]:
    """毎日あるはずのソースのうち、当日の行が無いものを列挙する"""
    ts = pd.Timestamp(target)
    missing = []
    for label, path, col in DAILY_SOURCES:
        df = _read(path, col)
        if df.empty or not (df['_date'] == ts).any():
            missing.append(label)
    return missing


def collect_sparse(target: dt.date) -> list[dict]:
    """疎なソースの最終記録・経過日数・期限切れ判定

    期限切れは「経過日数 > expect_every_days」。一度も記録が無ければ、間隔を
    持つものだけ期限切れにする。間隔を持たないもの（null・フォーム）は判定しない
    （overdue=None）
    """
    ts = pd.Timestamp(target)
    rows = []
    for m in SPARSE_SOURCES:
        df = _read(m.csv, m.date_column)
        past = df[df['_date'] <= ts] if not df.empty else df
        last = None if past.empty else past['_date'].max()
        days = None if last is None else (ts - last).days
        every = m.expect_every_days
        overdue = None if every is None else (days is None or days > every)
        rows.append({'name': m.name, 'last': last, 'days': days, 'every': every,
                     'overdue': overdue, 'when': m.when})
    return rows


def _fmt_elapsed(row: dict) -> str:
    if row['days'] is None:
        return '記録なし'
    return '当日' if row['days'] == 0 else f"{row['days']}日前"


def collect_last_seen(target: dt.date) -> list[str]:
    """疎なソースの最終記録を「表示名 N日前（MM-DD）」で返す。期限切れには印を足す"""
    out = []
    for row in collect_sparse(target):
        text = f"{row['name']} {_fmt_elapsed(row)}"
        if row['last'] is not None:
            text += f"（{row['last'].strftime('%m-%d')}）"
        if row['overdue']:
            text += f"・期限切れ（{row['every']}日ごと）"
        out.append(text)
    return out


def collect_bowel(target: dt.date) -> dict | None:
    """当日の排便記録と直近7日の内訳。記録が一度も無ければ None

    **平均は出さない。** ブリストルは 1〜7 の順序尺度で 4 が最良の U 字
    なので、型の平均は 1 と 7 の日を「理想的（4）」と書いてしまう。
    回数の日平均も出さない。記録の無い日を 0 とみなすと未記録と便秘が
    同じ値になり、欠測を捏造する（分母を記録のあった日に取り替えると
    今度はほぼ常に 1 以上になって情報が消える）。件数と日数をそのまま
    並べ、解釈は読み手に渡す。
    """
    df = _read('data/bowel.csv', 'date')
    if df.empty or 'bristol' not in df.columns:
        return None
    ts = pd.Timestamp(target)
    types = pd.to_numeric(df['bristol'], errors='coerce')

    today = types[df['_date'] == ts].dropna()
    window = types[(df['_date'] >= ts - pd.Timedelta(days=6))
                   & (df['_date'] <= ts)].dropna()
    days = df.loc[window.index, '_date'].nunique() if len(window) else 0

    return {
        'today': [int(v) for v in today],
        'today_rows': int((df['_date'] == ts).sum()),
        'week_count': int(len(window)),
        'week_days': days,
        'week_categories': {
            name: int(((window >= lo) & (window <= hi)).sum())
            for name, (lo, hi) in CATEGORY_BOUNDS.items()
        },
    }


def collect_schedule(target: dt.date) -> list[str]:
    """対象日にかかる予定を「名前（終日）」「名前 HH:MM-HH:MM」で返す。無ければ空"""
    df = gcalendar.load(BASE_DIR / 'data' / 'calendar' / 'events.csv')
    items = []
    for _, row in gcalendar.events_on(df, target).iterrows():
        if row['all_day'] == 'True':
            items.append(f"{row['summary']}（終日）")
        else:
            start, end = gcalendar.bounds(row)
            items.append(f"{row['summary']} {start:%H:%M}-{end:%H:%M}")
    return items


def collect_comment(target: dt.date) -> str | None:
    man = _read('data/daily_morning.csv', 'date')
    if man.empty or 'comment' not in man.columns:
        return None
    row = man[man['_date'] == pd.Timestamp(target)]
    if row.empty:
        return None
    value = row.iloc[0]['comment']
    return None if pd.isna(value) else str(value).strip() or None


def _fmt(value, unit, digits):
    if value is None:
        return '-'
    return f'{value:,.{digits}f}{unit}'


def _fmt_delta(recent, prior, unit, digits):
    if recent is None or prior is None:
        return '-'
    return f'{recent - prior:+,.{digits}f}{unit}'


def _fmt_bowel(bowel: dict) -> str:
    """当日の型を並べ、直近7日は件数・日数・3分類の内訳を出す"""
    if bowel['today']:
        today = f"{bowel['today_rows']}回（型 {'、'.join(str(v) for v in bowel['today'])}）"
    elif bowel['today_rows']:
        # 送信はあったが型が読めない（未回答・パース不能）。0回と書かない
        today = f"{bowel['today_rows']}回（型 不明）"
    else:
        today = '記録なし'
    cats = '・'.join(f'{name}{n}' for name, n in bowel['week_categories'].items())
    return (f"当日 {today} / 直近7日 {bowel['week_count']}件・"
            f"{bowel['week_days']}日（{cats}）")


def render_skeleton(target: dt.date) -> str:
    metrics = collect_metrics(target)
    missing = collect_missing(target)
    comment = collect_comment(target)
    bowel = collect_bowel(target)

    lines = [START_MARKER, '', '| 指標 | 当日 | 直近7日 | 前7日 | 変化 |',
             '|---|---|---|---|---|']
    for m in metrics:
        lines.append(
            f"| {m['label']} | {_fmt(m['today'], m['unit'], m['digits'])} "
            f"| {_fmt(m['recent'], m['unit'], m['digits'])} "
            f"| {_fmt(m['prior'], m['unit'], m['digits'])} "
            f"| {_fmt_delta(m['recent'], m['prior'], m['unit'], m['digits'])} |"
        )
    lines.append('')
    schedule = collect_schedule(target)
    if schedule:
        lines.append(f"**予定**: {'、'.join(schedule)}")
        lines.append('')
    if bowel:
        lines.append(f'**排便**: {_fmt_bowel(bowel)}')
        lines.append('')
    if comment:
        lines.append(f'**コメント（日次記録）**: {comment}')
        lines.append('')
    lines.append(f"**欠測**: {'、'.join(missing) if missing else 'なし'}")
    last_seen = collect_last_seen(target)
    if last_seen:
        lines.append('')
        lines.append(f"**最終記録（疎な指標）**: {'、'.join(last_seen)}")
    lines.append('')
    lines.append(END_MARKER)
    return '\n'.join(lines)


def week_file(target: dt.date) -> Path:
    iso = target.isocalendar()
    return JOURNAL_DIR / f'{iso.year}-W{iso.week:02d}.md'


def week_header(target: dt.date) -> str:
    iso = target.isocalendar()
    monday = target - dt.timedelta(days=iso.weekday - 1)
    sunday = monday + dt.timedelta(days=6)
    return (f'# {iso.year}-W{iso.week:02d} '
            f'({monday.strftime("%m/%d")} - {sunday.strftime("%m/%d")})')


def upsert_entry(target: dt.date) -> str:
    """週ファイルへ骨組みを追記/更新する。戻り値は行った操作"""
    path = require_private_write(week_file(target))
    ensure_dir(path.parent)

    heading = f'## {target.isoformat()} ({WEEKDAY_JA[target.weekday()]})'
    skeleton = render_skeleton(target)

    if not path.exists():
        path.write_text(f'{week_header(target)}\n\n{heading}\n\n{skeleton}\n',
                        encoding='utf-8')
        return 'created'

    text = path.read_text(encoding='utf-8')

    # 見出しは日付だけで探す（曜日表記の揺れに引きずられないため）
    pattern = re.compile(rf'^## {re.escape(target.isoformat())}\b.*$', re.MULTILINE)
    match = pattern.search(text)

    if match is None:
        # 日付順に差し込む。後ろにより新しい日付があればその手前へ
        insert_at = len(text)
        for m in re.finditer(r'^## (\d{4}-\d{2}-\d{2})\b.*$', text, re.MULTILINE):
            if m.group(1) > target.isoformat():
                insert_at = m.start()
                break
        body = f'{heading}\n\n{skeleton}\n\n'
        text = text[:insert_at].rstrip('\n') + '\n\n' + body + text[insert_at:].lstrip('\n')
        path.write_text(text.rstrip('\n') + '\n', encoding='utf-8')
        return 'inserted'

    # エントリの範囲を求める（次の ## まで）
    next_m = re.search(r'^## ', text[match.end():], re.MULTILINE)
    end = match.end() + (next_m.start() if next_m else len(text) - match.end())
    entry = text[match.start():end]

    if START_MARKER not in entry:
        # 人・agent が書いた既存エントリ。機械は触らない
        return 'skipped'

    new_entry = re.sub(
        rf'{re.escape(START_MARKER)}.*?{re.escape(END_MARKER)}',
        lambda _: skeleton, entry, count=1, flags=re.DOTALL)
    if new_entry == entry:
        return 'unchanged'
    path.write_text(text[:match.start()] + new_entry + text[end:], encoding='utf-8')
    return 'updated'


def warn_unwritten(target: dt.date, weeks: int = 3) -> list[str]:
    """散文が書かれていない箇所を警告文のリストで返す（書き込みはしない）

    骨組みは毎日入るので、散文の不在は目視では気づけない。実際 W33-W36 は
    4週ぶん要約が空のまま埋もれた。日ごとの未記入はレビューを毎日回さない
    以上ふつうなので出さず、「レビューが止まっている」ことだけを出す。
    """
    warnings = []

    recent = [target - dt.timedelta(days=n) for n in range(7)]
    files = {week_file(d) for d in recent}
    if not any(REVIEW_MARKER in f.read_text(encoding='utf-8')
               for f in files if f.exists()):
        warnings.append('直近7日に review ブロックが無い（レビューが止まっている）')

    # 完了した週のみ。進行中の当週は未記入が正常
    monday = target - dt.timedelta(days=target.isocalendar().weekday - 1)
    for n in range(1, weeks + 1):
        day = monday - dt.timedelta(weeks=n)
        path = week_file(day)
        if not path.exists():
            continue
        if WEEKLY_MARKER not in path.read_text(encoding='utf-8'):
            warnings.append(f'{path.stem}: Weekly Summary が無い')

    return warnings


def ensure_index_row(target: dt.date) -> str:
    """索引に該当週の行が無ければ追加する。既存の要約は上書きしない"""
    path = require_private_write(INDEX_FILE)
    if not path.exists():
        return 'no-index'
    iso = target.isocalendar()
    name = f'{iso.year}-W{iso.week:02d}'
    text = path.read_text(encoding='utf-8')
    if f'[{name}]' in text:
        return 'exists'

    monday = target - dt.timedelta(days=iso.weekday - 1)
    sunday = monday + dt.timedelta(days=6)
    row = (f'| {monday.strftime("%m/%d")}-{sunday.strftime("%m/%d")} '
           f'| [{name}]({name}.md) | （骨組みのみ・要約未記入） |')

    # 索引は新しい順。常に先頭へ入れると古い週を後から足したとき順序が崩れる
    # （遡り生成で W33 → W34 の順に処理すると W34, W33, W35 と並ぶ）。
    # 自分より古い最初の週行の手前へ入れ、無ければ最後の週行の直後へ置く。
    # 月ファイルの行（YYYY-MM）は W パターンに掛からないので巻き込まない。
    weeks = list(re.finditer(r'^\|[^\n]*\[(\d{4}-W\d{2})\]\([^\n]*\n', text, re.MULTILINE))
    if weeks:
        older = next((m for m in weeks if m.group(1) < name), None)
        at = older.start() if older else weeks[-1].end()
        path.write_text(text[:at] + row + '\n' + text[at:], encoding='utf-8')
        return 'added'

    marker = re.search(r'^\|---\|---\|---\|\s*$', text, re.MULTILINE)
    if marker is None:
        return 'no-table'
    at = marker.end()
    path.write_text(text[:at] + '\n' + row + text[at:], encoding='utf-8')
    return 'added'


# ---------------------------------------------------------------------------
# STATE.md（現在の状態）
#
# 週ファイルは「その日そう判断した」という不変の経過で、追記しかしない。
# STATE.md はその逆で、毎回まるごと捨てて作り直す揮発した現在値。両者を
# 同じファイルに置くと、集約（毎日書き換わる）を追記の場所に置くことになり、
# agent が毎日 rollup を書き直す羽目になる。実際その運用で、事実が変わって
# いないのに表現だけが毎日漂流していた。
# ---------------------------------------------------------------------------

# ストリークを遡る上限。睡眠負債は1日ずつ計算するので伸ばすと比例して遅くなる
STREAK_LOOKBACK_DAYS = 60

# 欠測が何日続いたらストリークを打ち切るか。1〜2日の穴は取得の失敗でも起きる
# ので跨ぐが、それ以上は「続いていた」と言えない
STREAK_MAX_GAP = 2

# (表示名, 系列キー, 条件, 当日を数えるか)
#
# **ここで新しい判断を宣言しない。** 「6時間未満は問題」「3000歩未満は問題」は
# データの中の事実ではなく判断で、ここに書くと分析の方向をこの1箇所が固定する。
# 出してよいのは、**他所で既に宣言された判断**の持続だけ:
#
#   睡眠時間      日次レビューの観点「7-8時間が理想」
#   睡眠効率      同「85%以上が目標」
#   睡眠負債      config/targets.yaml（target 0 / direction zero）
#   主観スコア    config/daily_morning_def.yaml の score.low〜high "1-5"
#                 （下限=1。床に張り付いている状態を出す。「2以下」のような
#                 中間の線は引かない）
#
# 新しい条件を出したくなったら、先に宣言元（targets.yaml / スキルの観点）へ
# 書く。宣言は人が見る場所にあるので、方向の固定化が目に見える形でしか
# 起きない。境界値を変えるときも宣言元を直し、ここを合わせる。
#
# 当日を数えないものは、当日の値がまだ確定しない指標。当日を条件に入れると
# 毎朝ストリークが1日伸びる。
STREAK_SPECS = [
    ('睡眠時間 < 7h', 'sleep_hours', lambda v: v < 7.0, True),
    ('睡眠効率 < 85%', 'sleep_efficiency', lambda v: v < 85, True),
    ('睡眠負債 > 0h', 'sleep_debt', lambda v: v > 0, True),
    ('主観 mind が下限(1)', 'mind', lambda v: v <= 1, True),
    ('主観 body が下限(1)', 'body', lambda v: v <= 1, True),
    ('主観 head が下限(1)', 'head', lambda v: v <= 1, True),
    ('主観 sleep が下限(1)', 'sleep_score', lambda v: v <= 1, True),
]

# 取得パイプラインの鮮度。(表示名, パス, 日付列, 許容遅れ日数, 状態, 備考)
# パスの {year} は対象日の年で埋める（MF は年ごとにファイルが分かれる）。
#
# 状態の3分類。**「直さないと決めたもの」を要確認のまま置かない。** 毎日赤い行が
# あると表そのものが読み飛ばされるようになり、本当に新しい異常が埋もれる
# （SPARSE_SOURCES で疎な指標の不在を毎日「欠測」と書かないのと同じ理由）。
#   active   … 通常。遅れたら要確認
#   degraded … 取得は続くが構造的に不完全。鮮度は通常どおり評価しつつ、
#              欠損を常時注記する。取得が動いている分こちらの方が危険で、
#              欠けた数字を完全なものとして読まれる
#
# 運用をやめたソースはここから**行ごと消す**（`retired` のような状態は作らない）。
# 停止したものを毎日表に出しても、読み手にできることが何も無い。停止した事実と
# 理由は memory と CLAUDE.md が持つ。
#
# フォームの行は config/forms.yaml から作り、Fitbit の後に yaml の順で入れる。
# フォームの停止は yaml の status: deprecated（fetch だけ続け、ここには出さない）。
def pipeline_sources(forms) -> list[tuple]:
    return [
        ('Fitbit sleep', 'data/wearable/sleep.csv', 'dateOfSleep', 1, 'active', ''),
        ('Fitbit HRV', 'data/wearable/hrv.csv', 'date', 1, 'active', ''),
        ('Fitbit activity', 'data/wearable/activity.csv', 'date', 1, 'active', ''),
    ] + [
        (f.name, f.csv, f.date_column, f.stale_after_days, 'active', f.note)
        for f in forms_registry.pipeline_forms(forms)
    ] + [
        ('体組成', 'data/healthplanet_innerscan.csv', 'date', 3, 'active',
         '測らない日があるのが常態'),
        ('Toggl', 'data/toggl/focus_entries.csv', 'start', 2, 'active', ''),
        ('MoneyForward', 'data/mf/収入・支出詳細_{year}.csv', '日付', 4, 'degraded',
         '連携が切れた口座の明細が入らない。**MF の集計は過少**。再認証しない方針'),
    ]


PIPELINE_SOURCES = pipeline_sources(FORMS)

# 毎日出る既知のログ警告。新規と同じ場所に並べると新規が埋もれるので分けて出す。
# 消さないのは、件数や範囲が変わったときに文言も変わるため（9件→15件は見える）。
KNOWN_LOG_WARNINGS = [
    '連携が正常でない口座が',
    'activityCalories / sedentaryMinutes',
    'メイン睡眠に重なる短いセッション',
    'push 対象期間',
]

# ACTIONS.md の状態欄。ここに無い語は「未解決」に倒す（見落とすより出しすぎる）
ACTION_CLOSED = {'達成', '撤回', '不要'}


def _state_series(target: dt.date) -> dict:
    """ストリーク判定に使う日次系列を集める。値は日付 index の Series"""
    ts = pd.Timestamp(target)
    lo = ts - pd.Timedelta(days=STREAK_LOOKBACK_DAYS)
    out = {}

    def add(key, df, column, scale=1.0):
        if df.empty or column not in df.columns:
            return
        series = pd.to_numeric(df[column], errors='coerce') * scale
        series.index = pd.DatetimeIndex(df['_date'].values)
        series = series[(series.index >= lo) & (series.index <= ts)].dropna()
        if len(series):
            out[key] = series[~series.index.duplicated(keep='first')].sort_index()

    sleep = _main_sleep(_read('data/wearable/sleep.csv', 'dateOfSleep'))
    if not sleep.empty:
        sleep = sleep.groupby('_date').first().reset_index()
    add('sleep_hours', sleep, 'minutesAsleep', 1 / 60)
    add('sleep_efficiency', sleep, 'efficiency')

    man = _read('data/daily_morning.csv', 'date')
    add('mind', man, 'mind_score')
    add('body', man, 'body_score')
    add('head', man, 'head_score')
    add('sleep_score', man, 'sleep_score')

    add('sleep_debt', _sleep_debt_series(lo, ts), 'debt')
    return out


def _streak(series, predicate, target: dt.date, include_today: bool) -> dict | None:
    """target から遡って条件が続いている日数を数える

    欠測の扱いが要点。起点が欠測なら数え始めない（続いているか分からない）。
    途中の穴は STREAK_MAX_GAP まで跨ぐが、日数には数えず gaps に出す。
    穴を「条件を満たした日」として数えると欠測を不調に化けさせる。
    末尾の穴は捨てる（開始日は必ず実データのある日になる）。
    """
    ts = pd.Timestamp(target)
    start = ts if include_today else ts - pd.Timedelta(days=1)
    limit = ts - pd.Timedelta(days=STREAK_LOOKBACK_DAYS)

    hits = []
    gaps = 0
    run_gap = 0
    cursor = start
    while cursor >= limit:
        if cursor in series.index:
            value = series.loc[cursor]
            if pd.isna(value) or not predicate(float(value)):
                break
            hits.append(cursor)
            gaps += run_gap          # 穴の手前にも該当日があったので中の穴として確定
            run_gap = 0
        else:
            if not hits:
                break
            run_gap += 1
            if run_gap > STREAK_MAX_GAP:
                break
        cursor -= pd.Timedelta(days=1)

    if len(hits) < 2:
        return None
    first = hits[-1]
    return {'days': len(hits), 'gaps': gaps, 'first': first,
            'span': (start - first).days + 1, 'through_today': include_today}


def collect_streaks(target: dt.date) -> list[dict]:
    """継続中のストリークを長い順に返す"""
    series = _state_series(target)
    out = []
    for label, key, predicate, include_today in STREAK_SPECS:
        if key not in series:
            continue
        hit = _streak(series[key], predicate, target, include_today)
        if hit:
            out.append({'label': label, **hit})
    return sorted(out, key=lambda r: r['days'], reverse=True)


def collect_pipeline(target: dt.date) -> list[dict]:
    """各ソースの最終行と遅れ日数。未来日は当日で切る（MF は未来明細を持つ）"""
    ts = pd.Timestamp(target)
    rows = []
    for name, path, column, tolerance, status, note in PIPELINE_SOURCES:
        df = _read(path.format(year=target.year), column)
        past = df[df['_date'] <= ts] if not df.empty else df
        if past.empty:
            rows.append({'name': name, 'last': None, 'behind': None, 'tolerance': tolerance,
                         'ok': False, 'status': status, 'note': note})
            continue
        last = past['_date'].max()
        behind = (ts - last).days
        rows.append({'name': name, 'last': last, 'behind': behind, 'tolerance': tolerance,
                     'ok': behind <= tolerance, 'status': status, 'note': note})
    return rows


def collect_last_run() -> dict | None:
    """最後の daily-fetch.sh 実行のログから、完了と失敗ステップと警告を拾う

    ログの書式に依存するのはこの3つだけにしてある（完了マーカー・失敗行・
    警告行）。いずれも daily-fetch.sh と各スクリプトが固定文字列で出す。
    """
    log_dir = BASE_DIR / 'logs' / 'daily-routine'
    logs = sorted(log_dir.glob('*.log')) if log_dir.is_dir() else []
    if not logs:
        return None
    latest = logs[-1]
    text = latest.read_text(encoding='utf-8', errors='replace')
    failed = re.findall(r'^=== 失敗した取得: (.+) ===$', text, re.MULTILINE)
    fresh, known = [], []
    for line in re.findall(r'^\s*[⚠!].*$', text, re.MULTILINE):
        line = line.strip()
        if not line:
            continue
        bucket = known if any(k in line for k in KNOWN_LOG_WARNINGS) else fresh
        if line not in bucket:
            bucket.append(line)
    return {
        'date': latest.stem,
        'complete': '=== Daily Routine Complete ===' in text,
        'failed': failed[-1] if failed else None,
        'warnings': fresh[:6],
        'known_warnings': known[:6],
    }


def collect_open_actions() -> list[dict]:
    """ACTIONS.md の未解決行。ファイルが無ければ空

    台帳を別ファイルにしてあるのは、書き込みを1行に局所化するため。
    日次 review の散文に埋めると「何を出して、どうなったか」を引くのに
    週ファイル全体を読み直すことになる（実際そうなっていた）。
    """
    if not ACTIONS_FILE.exists():
        return []
    rows = []
    for line in ACTIONS_FILE.read_text(encoding='utf-8').splitlines():
        if not line.startswith('|'):
            continue
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if len(cells) < 3 or set(cells[0]) <= set('- :'):
            continue
        if not re.match(r'^\d{4}-\d{2}-\d{2}$', cells[0]):
            continue
        if cells[2] in ACTION_CLOSED:
            continue
        rows.append({'issued': cells[0], 'action': cells[1], 'status': cells[2],
                     'note': cells[4] if len(cells) > 4 else ''})
    return rows


def _fmt_streak(row: dict) -> str:
    when = row['first'].strftime('%m-%d')
    body = f"{row['days']}日（{when}〜"
    body += '当日' if row['through_today'] else '前日'
    body += '）'
    if row['gaps']:
        body += f" ※欠測{row['gaps']}日を挟む"
    return body


# STATE.md「直近7日の日別」に出す自律神経指標。(ラベル, ソースキー, 値の列, BASELINE_WINDOWS のキー, 桁数)
# ベースラインと z は mind レポートと同じ mind.calculate_baseline_metrics() で求める
_BASELINE_SPECS = [
    ('HRV', 'hrv', 'daily_rmssd', 'hrv_daily', 1),
    ('RHR', 'rhr', 'resting_heart_rate', 'rhr', 0),
]


def collect_daily_detail(target: dt.date, days: int = 7) -> list[dict]:
    """直近 days 日の入床・起床時刻と、HRV / RHR のベースライン・z を日ごとに返す

    ベースラインは全履歴に対して移動平均を取る（mind レポートと同じ関数・窓）。
    入床・起床は主睡眠（isMainSleep）の startTime / endTime。昼寝を選ばない。
    """
    ts = pd.Timestamp(target)
    dates = pd.date_range(ts - pd.Timedelta(days=days - 1), ts, freq='D')

    sleep = _main_sleep(_source('sleep'))
    if not sleep.empty:
        sleep = sleep.groupby('_date').first()

    frames = {}
    for _label, key, col, window, _digits in _BASELINE_SPECS:
        df = _source(key)
        if df.empty or col not in df.columns:
            frames[key] = pd.DataFrame()
            continue
        df = df.groupby('_date').first().sort_index()
        df[col] = pd.to_numeric(df[col], errors='coerce')
        frames[key] = mind_lib.calculate_baseline_metrics(
            df, col, baseline_window=mind_lib.BASELINE_WINDOWS[window])

    rows = []
    for day in dates:
        row = {'date': day.date(), 'bed': None, 'wake': None, 'vitals': []}
        if not sleep.empty and day in sleep.index:
            for field, src in (('bed', 'startTime'), ('wake', 'endTime')):
                value = sleep.loc[day].get(src)
                if pd.notna(value):
                    row[field] = pd.to_datetime(value).strftime('%H:%M')
        for label, key, col, _window, digits in _BASELINE_SPECS:
            df = frames[key]
            cell = {'label': label, 'digits': digits,
                    'value': None, 'z': None, 'baseline': None, 'std': None}
            if not df.empty and day in df.index:
                rec = df.loc[day]
                for name, src in (('value', col), ('z', f'{col}_z_score'),
                                  ('baseline', f'{col}_baseline'),
                                  ('std', f'{col}_baseline_std')):
                    v = rec.get(src)
                    cell[name] = float(v) if pd.notna(v) else None
            row['vitals'].append(cell)
        rows.append(row)
    return rows


def collect_weekly_sets(target: dt.date) -> dict | None:
    """対象日の ISO 週の部位別セット数（目標・今週・残り）。body レポートと同じ関数

    workouts.csv が無い、または `weekly_sets` の目標が空なら None。
    """
    # BASE_DIR からその都度組み立てる（テストが BASE_DIR を差し替えるため）
    workouts_csv = BASE_DIR / 'data' / 'hevy' / 'workouts.csv'
    if not workouts_csv.exists():
        return None
    targets = workout_lib.load_weekly_set_targets()
    if not targets:
        return None
    week_label = workout_lib.recent_iso_weeks(1, today=pd.Timestamp(target))[0]
    year_str, week_str = week_label.split('-W')
    monday = dt.date.fromisocalendar(int(year_str), int(week_str), 1)
    sessions = exercise_source.load_sessions(
        monday, monday + dt.timedelta(days=6),
        csv_path=BASE_DIR / 'data' / 'googlehealth' / 'exercise.csv')
    session_dates = set()
    if sessions is not None:
        strength = sessions[sessions['exercise_type'].isin(exercise_source.STRENGTH_TYPES)]
        session_dates = set(strength['start'].dt.date)
    return workout_lib.weekly_set_status(
        hevy_csv.parse_hevy_csv(workouts_csv), week_label, session_dates,
        workout_lib.load_muscle_mapping(), targets)


def _fmt_vital(cell: dict) -> tuple[str, str]:
    """(値セル, 基準セル)。|z| が閾値以上なら mind レポートと同じ (z±x.x) を付ける"""
    if cell['value'] is None:
        value = '-'
    else:
        value = f"{cell['value']:.{cell['digits']}f}"
        if cell['z'] is not None and abs(cell['z']) >= mind_lib.Z_FLAG_THRESHOLD:
            value += f" (z{cell['z']:+.1f})"
    if cell['baseline'] is None:
        base = '-'
    else:
        std = '-' if cell['std'] is None else f"{cell['std']:.1f}"
        base = f"{cell['baseline']:.1f} ± {std}"
    return value, base


def render_state(target: dt.date) -> str:
    """STATE.md の全文。生成物なので毎回まるごと差し替える"""
    lines = [
        '# STATE',
        '',
        '**生成物。手で編集しない**（`scripts/journal_skeleton.py` が毎日全上書きする）。',
        'ここは「いま何がどうなっているか」だけを持つ。「その日そう判断した」という',
        '経過は週ファイル（`YYYY-Wxx.md`）、来月も真な事実は memory に置く。',
        '',
        f'- 対象日: {target.isoformat()} ({WEEKDAY_JA[target.weekday()]})',
        '',
        '## 現在値',
        '',
        '| 指標 | 当日 | 直近7日 | 前7日 | 変化 |',
        '|---|---|---|---|---|',
    ]
    for m in collect_metrics(target):
        lines.append(
            f"| {m['label']} | {_fmt(m['today'], m['unit'], m['digits'])} "
            f"| {_fmt(m['recent'], m['unit'], m['digits'])} "
            f"| {_fmt(m['prior'], m['unit'], m['digits'])} "
            f"| {_fmt_delta(m['recent'], m['prior'], m['unit'], m['digits'])} |"
        )

    lines += ['', '## 直近7日の日別', '']
    detail = collect_daily_detail(target)
    header = ['日付', '入床', '起床']
    for label, *_ in _BASELINE_SPECS:
        header += [label, f'{label} 基準']
    lines += ['| ' + ' | '.join(header) + ' |', '|' + '---|' * len(header)]
    for row in detail:
        cells = [f"{row['date'].strftime('%m-%d')} ({WEEKDAY_JA[row['date'].weekday()]})",
                 row['bed'] or '-', row['wake'] or '-']
        for cell in row['vitals']:
            cells += list(_fmt_vital(cell))
        lines.append('| ' + ' | '.join(cells) + ' |')
    windows = '・'.join(f"{label} {mind_lib.BASELINE_WINDOWS[w]}日"
                        for label, _k, _c, w, _d in _BASELINE_SPECS)
    lines += ['', f'> 入床・起床は主睡眠の開始・終了（Fitbit）。布団を出た時刻ではない。'
                  f'基準は移動平均 ± SD（{windows}）。'
                  f'`(z±x.x)` は |z| ≥ {mind_lib.Z_FLAG_THRESHOLD} の日。']

    sets = collect_weekly_sets(target)
    if sets:
        lines += ['', f"## 今週の部位別セット数（{sets['week_label']}）", '',
                  '| 部位 | 今週 | 目標 | 残り |', '|---|---|---|---|']
        lines += [f"| {r['label']} | {r['actual']} | {r['target']} | {r['remaining']} |"
                  for r in sets['rows']]
        lines += ['', '> 目標は `config/exercise_muscles.yaml` の `weekly_sets`。']
        if sets['missing_export_dates']:
            lines.append('> Hevy の export に入っていないセッションがある（'
                         + ', '.join(sets['missing_export_dates'])
                         + '）。セット数は過少の可能性がある')

    lines += ['', '## 継続中のストリーク', '']
    streaks = collect_streaks(target)
    if streaks:
        lines += ['| 条件 | 継続 |', '|---|---|']
        lines += [f"| {r['label']} | {_fmt_streak(r)} |" for r in streaks]
        lines += ['', '> 2日以上のものだけ。',
                  '> **日数はレビュー本文に書かない。**データの訂正で後から変わるので、不変の記録に残すと嘘になる。']
    else:
        lines.append('継続中のものは無い（2日以上）。')

    lines += ['', '## 最終記録（疎な指標）', '']
    sparse = collect_sparse(target)
    if sparse:
        lines += ['| 指標 | 最終 | 経過 | 間隔 | 判定 | 測るとき |',
                  '|---|---|---|---|---|---|']
        for row in sparse:
            last = '-' if row['last'] is None else row['last'].strftime('%m-%d')
            every = '-' if row['every'] is None else f"{row['every']}日ごと"
            verdict = '-' if row['overdue'] is None else ('期限切れ' if row['overdue'] else 'OK')
            lines.append(f"| {row['name']} | {last} | {_fmt_elapsed(row)} | {every} "
                         f"| {verdict} | {row['when'] or '-'} |")
        lines += ['', '> 間隔ときっかけの定義は `config/measurements.yaml`。'
                      '期限切れの指標と、`測るとき` に当たる日だけ触れる。']
    else:
        lines.append('-')

    lines += ['', '## 未解決のアクション', '']
    actions = collect_open_actions()
    if actions:
        lines += ['| 発行日 | アクション | 状態 | 備考 |', '|---|---|---|---|']
        lines += [f"| {a['issued']} | {a['action']} | {a['status']} | {a['note']} |"
                  for a in actions]
        lines += ['', f'> 全履歴は [ACTIONS.md]({ACTIONS_FILE.name})。']
    else:
        lines.append(f'なし（台帳: [ACTIONS.md]({ACTIONS_FILE.name})）。')

    lines += ['', '## パイプライン', '',
              '| ソース | 最終 | 遅れ | 判定 | 備考 |', '|---|---|---|---|---|']
    for row in collect_pipeline(target):
        if row['status'] == 'degraded':
            verdict = '欠損あり' if row['ok'] else '欠損あり・要確認'
        else:
            verdict = 'OK' if row['ok'] else '要確認'
        if row['last'] is None:
            lines.append(f"| {row['name']} | - | - | {verdict} | データなし |")
            continue
        lines.append(
            f"| {row['name']} | {row['last'].strftime('%m-%d')} | {row['behind']}日 "
            f"| {verdict} | {row['note']} |")
    lines += ['', '> `欠損あり` は取得が動いているのにデータが構造的に欠けているもので、'
                  '**数値をそのまま読むと過少になる**。']

    run = collect_last_run()
    if run:
        lines += ['', f"**最終実行**: {run['date']} "
                      f"({'完了' if run['complete'] else '未完了'})"]
        if run['failed']:
            lines.append(f"**失敗ステップ**: {run['failed']}")
        if run['warnings']:
            lines += ['', '**ログの警告（新規）**:']
            lines += [f'- {w}' for w in run['warnings']]
        if run['known_warnings']:
            lines += ['', '**ログの警告（既知・毎日出る）**:']
            lines += [f'- {w}' for w in run['known_warnings']]

    lines += ['', *[f'⚠️ {w}' for w in warn_unwritten(target)]]
    return '\n'.join(lines).rstrip('\n') + '\n'


def write_state(target: dt.date) -> str:
    path = require_private_write(STATE_FILE)
    ensure_dir(path.parent)
    path.write_text(render_state(target), encoding='utf-8')
    return str(path)


def _full_history_bounds() -> tuple[pd.Timestamp, pd.Timestamp] | None:
    """metrics_daily.csv の対象期間（各ソースが持つ範囲の和集合）を求める"""
    dates = []
    for key in _SOURCE_KEYS:
        df = _source(key)
        if not df.empty:
            dates.append(df['_date'].min())
            dates.append(df['_date'].max())
    timing_df = _read('data/wearable/sleep_levels.csv', 'dateOfSleep')
    if not timing_df.empty:
        dates.append(timing_df['_date'].min())
        dates.append(timing_df['_date'].max())
    if not dates:
        return None
    return min(dates), max(dates)


def write_metrics_csv() -> str:
    """reports/metrics_daily.csv を生成する

    期間は全履歴（各ソースが持つ範囲の和集合）。相関分析用なので窓で
    切らない。STATE.md と同じ「生成物」の扱いで、毎回**全上書き**する。
    merge も追記もしない — 指標の定義を変えたときに古い定義の値が
    残らないようにするため（merge_csv() は df_old の列を保持するので
    merge すると新旧の定義が混在して見えなくなる）。
    """
    path = require_private_write(METRICS_FILE)
    ensure_dir(path.parent)
    bounds = _full_history_bounds()
    if bounds is None:
        frame = pd.DataFrame(columns=[c for c, *_ in _METRIC_SPECS])
        frame.index.name = 'date'
    else:
        frame = _metrics_frame(*bounds)
    frame.to_csv(path, date_format='%Y-%m-%d')
    return str(path)


def write_weight_csv() -> str:
    """reports/weight_daily.csv を生成する（全上書き）

    date, weight, source の3列だけの全期間の体重。metrics_daily.csv の weight と同じ値で、
    経路の優先順は lib.analytics.weight_daily.SOURCES
    """
    path = require_private_write(WEIGHT_FILE)
    ensure_dir(path.parent)
    load_weight_daily(BASE_DIR).to_csv(path, index=False, date_format='%Y-%m-%d')
    return str(path)


def main():
    parser = argparse.ArgumentParser(description='Journal skeleton writer')
    parser.add_argument('--date', type=dt.date.fromisoformat, default=None,
                        help='対象日（既定: 今日）')
    parser.add_argument('--since', type=dt.date.fromisoformat, default=None,
                        help='この日から --date までを遡って生成')
    parser.add_argument('--state-only', action='store_true',
                        help='週ファイルに触らず STATE.md だけ作り直す')
    args = parser.parse_args()

    end = args.date or dt.date.today()
    start = args.since or end
    if start > end:
        print(f'エラー: --since {start} が対象日 {end} より後', file=sys.stderr)
        return 1

    if not args.state_only:
        day = start
        while day <= end:
            action = upsert_entry(day)
            index = ensure_index_row(day)
            print(f'{day} {week_file(day).name}: {action} (index: {index})')
            day += dt.timedelta(days=1)

    # STATE.md / metrics_daily.csv / weight_daily.csv はどれも生成物なので毎回まるごと差し替える。
    # 遡り生成でも「いまの状態」は1つしか無いので、対象日ではなく最終日ぶんだけを書く
    print(f'STATE: {write_state(end)}')
    print(f'METRICS: {write_metrics_csv()}')
    print(f'WEIGHT: {write_weight_csv()}')

    for w in warn_unwritten(end):
        print(f'\u26a0\ufe0f {w}', file=sys.stderr)
    return 0


if __name__ == '__main__':
    exit(main())
