"""画面用 CSV の列順と書き出し。Grafana 側は列名で選ぶ"""

import csv
from pathlib import Path

from lib import assets, balances, consumables, longevity, meditation
from lib.analytics import workout
from lib.toggl import summary as toggl_summary
from lib.utils.private_data import ensure_dir, require_private_write

_WEEK_COLS = ['week', 'days', 'nights', 'total_h', 'goal_h', 'avg_h', 'bed_hit', 'bed_n',
              'rise_hit', 'rise_n', 'debt_end_h']
# axis_max は Grafana の縦軸の上限。目標の点線が実績より上にあっても軸の外に出ないようにする
_SET_COLS = ['week', 'muscle', 'sets', 'target', 'remaining', 'axis_max']
# CSV の列順（Grafana 側は列名で選ぶ）
COLUMNS = {
    'status': ['generated_at', 'today', 'this_week', 'last_sleep_date', 'last_hevy_date',
               'bed_target', 'rise_target', 'debt_target_h', 'sleep_per_night_h'],
    'nights': ['date', 'week', 'weekday', 'sleep_h', 'bed', 'bed_late_min', 'rise',
               'rise_late_min', 'debt_h'],
    'weeks': _WEEK_COLS,
    'sets': _SET_COLS,
    'current': _WEEK_COLS + [f'prev_{c}' for c in _WEEK_COLS] + ['gap_h'],
    'sets_now': _SET_COLS,
    'freshness': ['name', 'last', 'behind', 'tolerance'],
    # 目標の一覧（1行1目標）。period は週・月を同じ表に並べるための列。link は行から飛ぶ画面の uid
    'goals_list': ['period', 'habit', 'metric', 'unit', 'target', 'this', 'prev', 'link'],
    # body / sleep / mind 画面。metrics_daily.csv に無い計算（FFMI・ステージ・ベースライン帯・運動）を持つ。
    # bed_h / wake_h は時計の時刻を数値にしたもの（入床は 12時より前なら +24。01:30 → 25.5）
    'daily': ['date',
              'weight', 'body_fat_rate', 'body_water_rate', 'muscle_kg', 'lbm_kg', 'ffmi',
              'cycling_min', 'cycling_hr', 'protein_g', 'kcal', 'kcal_7d',
              'deep_min', 'light_min', 'rem_min', 'bed_h', 'wake_h', 'debt_h',
              'hrv', 'hrv_base', 'hrv_lo', 'hrv_hi', 'rhr', 'rhr_base', 'rhr_lo', 'rhr_hi',
              'spo2_avg', 'spo2_min', 'grip', 'grip_base'],
    # 消耗品画面（lib/consumables.py）
    'consumables': consumables.ITEM_COLUMNS,
    'consumable_purchases': consumables.PURCHASE_COLUMNS,
    # お金の画面（lib/assets.py）。assets_now は最新の1行（Grafana で最新を選ばせない）
    'assets': assets.ASSET_COLUMNS,
    'assets_now': assets.ASSET_COLUMNS,
    'goods': assets.GOODS_COLUMNS,
    # 口座別残高（lib/balances.py）。日次の合計と、口座ごとの最新
    'balances_daily': balances.DAILY_COLUMNS,
    'balances_now': balances.LATEST_COLUMNS,
    # 瞑想の画面（lib/meditation.py）。meditation_now は今週の1行（先週は prev_ 接頭辞）
    'meditation_daily': meditation.DAILY_COLUMNS,
    'meditation_weeks': meditation.WEEK_COLUMNS,
    'meditation_now': meditation.NOW_COLUMNS,
    'meditation_muse': meditation.MUSE_COLUMNS,
    'meditation_eval': meditation.EVAL_COLUMNS,
    'meditation_probe': meditation.PROBE_COLUMNS,
    # 筋トレの画面（lib/analytics/workout.py）。Hevy の記録が始まった週から今週まで、記録の無い週は 0
    'strength_weeks': ['week', 'week_start', 'days', 'workouts', 'minutes', 'volume_kg', 'reps', 'sets'],
    # 筋トレの画面の上の数値カード。1行1ワークアウトで、Grafana が時間範囲で絞って数える・足す。
    # start_ms は絞り込み式（${__from} / ${__to} はミリ秒）と比べるための列
    'strength_workouts': ['start', 'start_ms', 'minutes', 'volume_kg', 'reps', 'sets']
                         + [f'sets_{c}' for c in workout.MUSCLE_LABELS],
    'strength_sets': ['week', 'week_start', 'muscle', 'sets', 'target'],
    # 部位の一覧（Hevy の6部位の並び）。画面の部位の変数が読む。目標の無い部位は target が空
    'strength_muscles': ['muscle', 'target'],
    # 老化の画面（lib/longevity.py。台帳は config/longevity.yaml）。monthly の列は台帳の daily 指標の key
    'longevity_catalog': longevity.CATALOG_COLUMNS,
    'longevity_monthly': ['month', 'calendar_age'] + longevity.monthly_keys(longevity.load_registry()),
    'longevity_labs': longevity.LABS_COLUMNS,
    'longevity_now': longevity.NOW_COLUMNS,
    'longevity_lifespan': longevity.LIFESPAN_COLUMNS,
    # 時間の画面（lib/toggl/summary.py）。1行1日1プロジェクト。Grafana が時間範囲で絞って足す
    'time_daily': toggl_summary.COLUMNS,
}


def write_csvs(tables: dict[str, list[dict]], csv_dir: Path) -> list[Path]:
    """表ごとに全上書き。欠測（None）は空セルのまま書く（0にしない）"""
    ensure_dir(csv_dir)
    paths = []
    for name, rows in tables.items():
        path = require_private_write(csv_dir / f'{name}.csv')
        with path.open('w', newline='', encoding='utf-8') as f:
            # 行が0件でも見出しは残す。DictWriter は None を空セルで書く
            w = csv.DictWriter(f, fieldnames=COLUMNS[name])
            w.writeheader()
            w.writerows(rows)
        paths.append(path)
    return paths
