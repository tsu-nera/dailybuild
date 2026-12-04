"""日次指標（STATE.md の現在値表・週ファイルの骨組み・metrics_daily.csv / weight_daily.csv）"""

import datetime as dt

import pandas as pd

from lib.analytics import sleep as sleep_lib
from lib.analytics.sleep.sleep_analysis import calc_sleep_timing
from lib.analytics.weight_daily import load_weight_daily
from lib.journal import paths, sources
from lib.utils.private_data import ensure_dir, require_private_write


def _sleep_timing(lo, hi):
    """入眠潜時・起床後臥床を sleep_levels.csv から求める

    sleep.csv の minutesToFallAsleep / minutesAfterWakeup は使えない。
    2026-05 の Google Health 移行以降ずっと 0 が入っており、実測値ではなく
    「埋まらなくなった列」になっている（移行前は非ゼロ）。0 をそのまま
    載せると起床後臥床が常にゼロだったことになり、起床困難の記録が消える。
    """
    df = sources._read('data/wearable/sleep_levels.csv', 'dateOfSleep')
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
    df = sources._read('data/wearable/sleep.csv', 'dateOfSleep')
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
    sleep = sources._main_sleep(sources._source('sleep'))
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
        'hrv': sources._source('hrv'),
        'rhr': sources._source('rhr'),
        'br': sources._source('br'),
        'act': sources._source('act'),
        'man': sources._source('man'),
        'eve': sources._source('eve'),
        'body': sources._source('body'),
        'grip': sources._source('grip'),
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

    loaded = _load_sources(prior[0], ts)
    debt = _sleep_debt_series(prior[0], ts)

    rows = []
    for col, label, key, pick, unit, digits in _METRIC_SPECS:
        series = _series_for(loaded[key], pick)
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
    streaks._state_series() のストリーク用途に閉じ込めたままにする。
    欠測は欠測のまま（空セル）にする。fillna(0) はしない。
    """
    loaded = _load_sources(lo, hi)
    index = pd.date_range(lo, hi, freq='D')
    out = pd.DataFrame(index=index)
    out.index.name = 'date'
    for col, _label, key, pick, _unit, _digits in _METRIC_SPECS:
        series = _series_for(loaded[key], pick)
        if series is None:
            out[col] = pd.NA
            continue
        # 同一日に複数行あるソースは先勝ちにする（today.iloc[0] と同じ扱い）
        out[col] = series.groupby(level=0).first().reindex(index)
    return out


def _fmt(value, unit, digits):
    if value is None:
        return '-'
    return f'{value:,.{digits}f}{unit}'


def _fmt_delta(recent, prior, unit, digits):
    if recent is None or prior is None:
        return '-'
    return f'{recent - prior:+,.{digits}f}{unit}'


def _full_history_bounds() -> tuple[pd.Timestamp, pd.Timestamp] | None:
    """metrics_daily.csv の対象期間（各ソースが持つ範囲の和集合）を求める"""
    dates = []
    for key in sources._SOURCE_KEYS:
        df = sources._source(key)
        if not df.empty:
            dates.append(df['_date'].min())
            dates.append(df['_date'].max())
    timing_df = sources._read('data/wearable/sleep_levels.csv', 'dateOfSleep')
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
    path = require_private_write(paths.METRICS_FILE)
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
    path = require_private_write(paths.WEIGHT_FILE)
    ensure_dir(path.parent)
    load_weight_daily(paths.BASE_DIR).to_csv(path, index=False, date_format='%Y-%m-%d')
    return str(path)


def metric_table(rows: list[dict]) -> list[str]:
    """collect_metrics() の結果を「指標 | 当日 | 直近7日 | 前7日 | 変化」の表の行にする"""
    lines = ['| 指標 | 当日 | 直近7日 | 前7日 | 変化 |', '|---|---|---|---|---|']
    for m in rows:
        lines.append(
            f"| {m['label']} | {_fmt(m['today'], m['unit'], m['digits'])} "
            f"| {_fmt(m['recent'], m['unit'], m['digits'])} "
            f"| {_fmt(m['prior'], m['unit'], m['digits'])} "
            f"| {_fmt_delta(m['recent'], m['prior'], m['unit'], m['digits'])} |"
        )
    return lines
