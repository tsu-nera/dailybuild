"""消耗品・お金・瞑想・筋トレ・老化・時間の画面の表。計算は各 lib に任せ、ここでは読み込み先を渡して並べる"""

import datetime as dt
from pathlib import Path

from lib import assets, balances, consumables, hevy_csv, longevity, meditation
from lib.analytics import workout
from lib.analytics.hr_zones import calc_age, load_personal_config
from lib.dashboard.paths import (CONSUMABLES_CSV, ITEMS_CSV, MARKET_CSV, METRICS_DAILY_CSV,
                                 MF_ASSETS_CSV, MF_BALANCES_CSV, PURCHASE_CSVS, PURCHASE_RULES_CSV,
                                 REPO_ROOT, STOCKTAKE_CSV, TOGGL_FOCUS_CSV, WORKOUTS_CSV)
from lib.toggl import summary as toggl_summary
from lib.utils.env import require_env_path
from lib.utils.private_data import require_private_path

# Hevy の日時はタイムゾーンを持たない端末の時刻（日本で記録している）
JST = "Asia/Tokyo"


def consumable_tables(today: dt.date) -> dict[str, list[dict]]:
    items, purchases = consumables.build(
        require_private_path(CONSUMABLES_CSV), require_private_path(PURCHASE_RULES_CSV),
        {k: require_private_path(v) for k, v in PURCHASE_CSVS.items()}, require_private_path(STOCKTAKE_CSV), today)
    return {'consumables': items, 'consumable_purchases': purchases}


def asset_tables() -> dict[str, list[dict]]:
    rows, goods = assets.build(require_private_path(MF_ASSETS_CSV), require_private_path(ITEMS_CSV),
                               require_private_path(MARKET_CSV))
    return {'assets': rows, 'assets_now': rows[-1:], 'goods': goods}


def balance_tables(today: dt.date) -> dict[str, list[dict]]:
    days, now = balances.build(require_private_path(MF_BALANCES_CSV), today)
    return {'balances_daily': days, 'balances_now': now}


def meditation_tables(today: dt.date) -> dict[str, list[dict]]:
    session_log = require_private_path(meditation.satoru_session_log())
    if not session_log.exists():
        raise SystemExit(f'{session_log} が無い（設定 {meditation.SATORU_SESSION_LOG} の値を確かめる）')
    muse = meditation.build_muse(session_log, require_private_path(METRICS_DAILY_CSV))
    return {**meditation.build(require_private_path(TOGGL_FOCUS_CSV), today), 'meditation_muse': muse,
            'meditation_eval': meditation.build_eval(muse, meditation.load_types()),
            'meditation_probe': meditation.build_probe(session_log)}


def strength_tables(today: dt.date, workouts_csv: Path = WORKOUTS_CSV) -> dict[str, list[dict]]:
    df = hevy_csv.parse_hevy_csv(require_private_path(workouts_csv))
    labels = workout.weeks_since(df['start_dt'].min(), today)
    table, _ = workout.weekly_muscle_sets(df, workout.load_muscle_mapping(), labels)
    stats = workout.weekly_training_stats(df, labels)
    targets = workout.load_weekly_set_targets()
    weeks, sets = [], []
    for wk in labels:
        start = dt.date.fromisocalendar(int(wk[:4]), int(wk[-2:]), 1).isoformat()
        weeks.append({'week': wk, 'week_start': start, 'days': int(table.loc[wk, 'training_days']),
                      **{k: int(v) for k, v in stats.loc[wk].items()}})
        for code, label in workout.MUSCLE_LABELS.items():
            n = int(table.loc[wk, code]) if code in table.columns else 0
            sets.append({'week': wk, 'week_start': start, 'muscle': label, 'sets': n, 'target': targets.get(code)})
    muscles = [{'muscle': label, 'target': targets.get(code)} for code, label in workout.MUSCLE_LABELS.items()]
    by_muscle = workout.session_muscle_sets(df, workout.load_muscle_mapping())
    workouts = []
    for r in workout.workout_sessions(df).itertuples():
        start = r.start_dt.tz_localize(JST)
        muscle = by_muscle.loc[r.start_dt] if r.start_dt in by_muscle.index else {}
        workouts.append({'start': start.isoformat(), 'start_ms': int(start.timestamp() * 1000), 'minutes': r.minutes,
                         'volume_kg': r.volume_kg, 'reps': r.reps, 'sets': r.sets,
                         **{f'sets_{c}': int(muscle[c]) if c in muscle else 0 for c in workout.MUSCLE_LABELS}})
    return {'strength_weeks': weeks, 'strength_sets': sets, 'strength_muscles': muscles,
            'strength_workouts': workouts}


def longevity_tables(today: dt.date) -> dict[str, list[dict]]:
    """老化の画面の表。台帳の読み込み・計算は lib/longevity.py"""
    metrics = longevity.load_registry()

    def resolve(rel: str) -> Path:
        # $NAME は設定の値が持つパス（satoru の session_log）。private のデータなので同じ検査を掛ける
        if rel.startswith('$'):
            return require_private_path(require_env_path(rel[1:]))
        return require_private_path(REPO_ROOT / rel)

    obs = longevity.read_observations(metrics, resolve)
    return {'longevity_catalog': longevity.build_catalog(metrics, obs),
            'longevity_monthly': longevity.build_monthly(metrics, obs, today, _birth()),
            'longevity_labs': longevity.build_labs(metrics, obs),
            'longevity_now': longevity.build_now(metrics, obs, _age(today), today, _birth()),
            'longevity_lifespan': longevity.build_lifespan(metrics, obs, _age(today), today)}


def _birth() -> dt.date | None:
    """config/personal.yaml の birth_date。無ければ None"""
    birth = load_personal_config().get('birth_date')
    return dt.date.fromisoformat(str(birth)) if birth else None


def _age(today: dt.date) -> int | None:
    """暦年齢。誕生日が無ければ None"""
    birth = _birth()
    return calc_age(birth, today) if birth else None


def time_tables(today: dt.date) -> dict[str, list[dict]]:
    return {'time_daily': toggl_summary.build(require_private_path(TOGGL_FOCUS_CSV), today)}
