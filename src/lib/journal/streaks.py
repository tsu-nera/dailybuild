"""STATE.md の「継続中のストリーク」"""

import datetime as dt

import pandas as pd

from lib.journal import metrics, sources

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

    sleep = sources._main_sleep(sources._read('data/wearable/sleep.csv', 'dateOfSleep'))
    if not sleep.empty:
        sleep = sleep.groupby('_date').first().reset_index()
    add('sleep_hours', sleep, 'minutesAsleep', 1 / 60)
    add('sleep_efficiency', sleep, 'efficiency')

    man = sources._read('data/daily_morning.csv', 'date')
    add('mind', man, 'mind_score')
    add('body', man, 'body_score')
    add('head', man, 'head_score')
    add('sleep_score', man, 'sleep_score')

    add('sleep_debt', metrics._sleep_debt_series(lo, ts), 'debt')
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
