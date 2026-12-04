"""目標の画面（早起き・睡眠・筋トレのセット・習慣）の表"""

import datetime as dt
from pathlib import Path

import pandas as pd

from lib import hevy_csv
from lib.analytics import workout
from lib.analytics.sleep.nightly import SLEEP_PER_NIGHT_H, build_nights, week_label
from lib.dashboard.paths import SLEEP_CSV, STEPS_CSV, WORKOUTS_CSV
from lib.habits import config as habits_config
from lib.habits import weekly as habits_weekly
from lib.toggl import focus as toggl_focus
from lib.utils.targets import get_target

WEEKDAYS = 5


def build_sets(week_labels: list[str], workouts_csv: Path = WORKOUTS_CSV):
    targets = workout.load_weekly_set_targets()
    if not workouts_csv.exists() or not targets:
        return [], None
    df = hevy_csv.parse_hevy_csv(workouts_csv)
    table, _ = workout.weekly_muscle_sets(df, workout.load_muscle_mapping(), week_labels)
    rows = []
    for wk in week_labels:
        for p in workout.weekly_set_progress(table, wk, targets):
            rows.append({'week': wk, 'muscle': p['label'], 'sets': p['actual'],
                         'target': p['target'], 'remaining': p['remaining']})
    for r in rows:
        r['axis_max'] = max([r['target']] + [x['sets'] for x in rows if x['muscle'] == r['muscle']])
    last = pd.to_datetime(df['start_dt']).max()
    return rows, (None if pd.isna(last) else last.date().isoformat())


def build_tables(today: dt.date, weeks: int, *, pipeline: list[dict], sleep_csv: Path = SLEEP_CSV,
                 steps_csv: Path = STEPS_CSV, workouts_csv: Path = WORKOUTS_CSV) -> dict[str, list[dict]]:
    """表の名前 → 行のリスト。読み込み先を引数で受けるので、ガードは呼び出し側（CLI）に置く

    pipeline は STATE.md と同じ取得元ごとの鮮度（lib/journal/pipeline.collect_pipeline の結果）"""
    monday = today - dt.timedelta(days=today.weekday())
    lo = monday - dt.timedelta(weeks=weeks - 1)
    bed_target, rise_target = get_target('bed_time'), get_target('rise_time')

    nights, week_rows = build_nights(lo, today, bed_target, rise_target, sleep_csv, steps_csv)
    week_labels = [w['week'] for w in week_rows]
    sets, last_hevy = build_sets(week_labels, workouts_csv)
    last_sleep = max((n['date'] for n in nights if n['sleep_h'] is not None), default=None)
    this_week = week_label(today)

    # 今週の行を Grafana の filter 式で選ばせない（判定がダッシュボード側に入るため）
    cur = next((w for w in week_rows if w['week'] == this_week), None)
    prev = week_rows[week_rows.index(cur) - 1] if cur and week_rows.index(cur) > 0 else None
    current = []
    if cur:
        row = dict(cur)
        for k, v in (prev or {k: None for k in cur}).items():
            row[f'prev_{k}'] = v
        row['gap_h'] = round(cur['total_h'] - cur['goal_h'], 1)
        current.append(row)

    return {
        'status': [{
            'generated_at': dt.datetime.now().astimezone().isoformat(timespec='minutes'),
            'today': today.isoformat(),
            'this_week': this_week,
            'last_sleep_date': last_sleep,
            'last_hevy_date': last_hevy,
            'bed_target': bed_target,
            'rise_target': rise_target,
            'debt_target_h': get_target('sleep_debt_h'),
            'sleep_per_night_h': SLEEP_PER_NIGHT_H,
        }],
        'nights': nights,
        'weeks': week_rows,
        'sets': sets,
        'current': current,
        'sets_now': [r for r in sets if r['week'] == this_week],
        'freshness': [
            {'name': r['name'], 'last': None if r['last'] is None else r['last'].date().isoformat(),
             'behind': r['behind'], 'tolerance': r['tolerance']}
            for r in pipeline
        ],
    }


def habit_goal_rows(habits: list[dict], this_week: str, prev_week: str) -> list[dict]:
    """習慣ごとに1行（lib/habits/weekly.weekly_days の結果を並べ替えるだけで、ここでは数えない）"""
    return [{'period': '週', 'habit': h['habit'], 'metric': f"{h['habit']} (日)", 'unit': '日',
             'target': h['target'], 'this': h['days'].get(this_week), 'prev': h['days'].get(prev_week),
             'link': None}
            for h in habits]


def goal_list(tables: dict[str, list[dict]], habits: list[dict], prev_week: str) -> list[dict]:
    """目標の画面の表。目標と今週・先週の実績を1行に並べる（達成の判定や色はつけない）

    スマホ幅で4列（項目・目標・今週・先週）に収めるため、metric に習慣名と単位を含める。
    habits は lib/habits/weekly.weekly_days の結果（今週・先週を含む）"""
    status = tables['status'][0]
    cur = tables['current'][0] if tables['current'] else {}
    rows = [
        ('早起き', f"入床 {status['bed_target']}まで (平日)", '日', WEEKDAYS, 'bed_hit', 'early-rising'),
        ('早起き', f"離床 {status['rise_target']}まで (平日)", '日', WEEKDAYS, 'rise_hit', 'early-rising'),
        ('睡眠', '睡眠 1晩の平均 (h)', 'h', status['sleep_per_night_h'], 'avg_h', 'early-rising'),
        ('睡眠', '睡眠負債 週末 (h)', 'h', status['debt_target_h'], 'debt_end_h', 'early-rising'),
    ]
    out = [{'period': '週', 'habit': h, 'metric': m, 'unit': u, 'target': t,
            'this': cur.get(k), 'prev': cur.get(f'prev_{k}'), 'link': link}
           for h, m, u, t, k, link in rows]
    sets = {(r['week'], r['muscle']): r for r in tables['sets']}
    for r in tables['sets_now']:
        prev = sets.get((cur.get('prev_week'), r['muscle']), {})
        out.append({'period': '週', 'habit': '筋トレ', 'metric': f"筋トレ {r['muscle']} (セット)", 'unit': 'セット',
                    'target': r['target'], 'this': r['sets'], 'prev': prev.get('sets'), 'link': 'strength'})
    out += habit_goal_rows(habits, status['this_week'], prev_week)
    return out


def load_habit_weeks(today: dt.date) -> tuple[list[dict], str]:
    """今週・先週の習慣ごとの日数（weekly_days）と先週のキー"""
    this_week, prev_week = habits_weekly.week_key(today), habits_weekly.week_key(today - dt.timedelta(weeks=1))
    habits = habits_weekly.weekly_days(habits_config.load_daily(), toggl_focus.load_projects(),
                                       habits_config.load_clients(), habits_config.load_roster(),
                                       [prev_week, this_week])
    return habits, prev_week


def goal_tables(today: dt.date, weeks: int, pipeline: list[dict]) -> dict[str, list[dict]]:
    tables = build_tables(today, weeks, pipeline=pipeline)
    habits, prev_week = load_habit_weeks(today)
    tables['goals_list'] = goal_list(tables, habits, prev_week)
    return tables
