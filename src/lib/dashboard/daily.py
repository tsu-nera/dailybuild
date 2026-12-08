"""body / sleep / mind 画面の日次表（daily.csv）"""

import datetime as dt
from pathlib import Path

import pandas as pd

from lib import exercise_source
from lib.analytics import activity, body_composition
from lib.analytics.nutrition_logging import load_nutrition_with_logging_mode
from lib.analytics.sleep.nightly import debt_by_day, main_sleep
from lib.dashboard.columns import COLUMNS
from lib.dashboard.paths import (EXERCISE_CSV, GRIP_CSV, NUTRITION_CSV, NUTRITION_LOGGING_YAML, REPO_ROOT,
                                 SLEEP_CSV, SPO2_CSV)
from lib.utils.private_data import require_private_path

# 握力のベースライン: 当日を除く直前の窓の中央値。点が足りない日は出さない（立ち上げ期に1-2点で帯を作らない）
GRIP_BASE_DAYS = 28
GRIP_BASE_MIN_POINTS = 7

# 摂取カロリーの7日平均: 有効な日が7日中4日未満の窓は出さない。実績を見て直す
KCAL_7D_WINDOW_DAYS = 7
KCAL_7D_MIN_DAYS = 4


def _clock_h(ts, evening: bool = False) -> float | None:
    if ts is None or pd.isna(ts):
        return None
    t = pd.Timestamp(ts)
    h = t.hour + t.minute / 60
    return round(h + 24 if evening and h < 12 else h, 2)


def _by_date(path: Path, date_col: str = 'date') -> pd.DataFrame:
    """日付 index（datetime.date）の DataFrame。無ければ空。同じ日が複数あれば最後の行"""
    if not path.exists():
        return pd.DataFrame()
    df = pd.read_csv(path)
    df['_date'] = pd.to_datetime(df[date_col]).dt.date
    return df.drop_duplicates('_date', keep='last').set_index('_date')


def _num(df: pd.DataFrame, day: dt.date, col: str, digits: int = 1) -> float | None:
    if df.empty or day not in df.index or col not in df.columns:
        return None
    v = pd.to_numeric(df.at[day, col], errors='coerce')
    return None if pd.isna(v) else round(float(v), digits)


def _kcal_by_day(nutrition_csv: Path, nutrition_config: Path) -> dict[dt.date, float]:
    """日付 → calories（記録モードと下限を適用済み）。欠測の日はキーに入れない。下限の判定は nutrition_logging 側"""
    if not nutrition_csv.exists():
        return {}
    df = load_nutrition_with_logging_mode(nutrition_csv, nutrition_config)
    df = df.assign(_date=df['date'].dt.date).drop_duplicates('_date', keep='last')
    kcal = pd.to_numeric(df.set_index('_date')['calories'], errors='coerce').dropna()
    return {day: round(float(v), 1) for day, v in kcal.items()}


def _kcal_7d(kcal: dict[dt.date, float], day: dt.date) -> float | None:
    window = [kcal[d] for i in range(KCAL_7D_WINDOW_DAYS)
              if (d := day - dt.timedelta(days=i)) in kcal]
    if len(window) < KCAL_7D_MIN_DAYS:
        return None
    return round(sum(window) / len(window), 1)


def _sport_by_day(sessions, calc) -> dict:
    stats = calc(sessions) if sessions is not None else None
    return {pd.Timestamp(r['date']).date(): r for r in (stats or {}).get('daily', [])}


def daily_start(today: dt.date, comp: pd.DataFrame, *paths: Path) -> dt.date:
    """daily.csv の最初の日（体組成と各 CSV の1列目の日付の最小）。推移は Grafana の時間範囲で絞るので、表は全期間を持つ"""
    firsts = [pd.to_datetime(pd.read_csv(p, usecols=[0]).iloc[:, 0]).min().date()
              for p in paths if p.exists()]
    if not comp.empty:
        firsts.append(comp['date'].min().date())
    return min(firsts, default=today)


def _private(rel: str) -> Path:
    return require_private_path(REPO_ROOT / rel)


def daily_table(today: dt.date, collect_detail) -> list[dict]:
    """collect_detail は lib/journal/state.collect_daily_detail（STATE.md と同じベースライン）"""
    comp = body_composition.read_body_composition(_private)
    lo = daily_start(today, comp, SLEEP_CSV)
    return build_daily(lo, today, comp=comp, detail=collect_detail(today, days=(today - lo).days + 1))


def build_daily(lo: dt.date, hi: dt.date, *, comp: pd.DataFrame, detail: list[dict], sleep_csv: Path = SLEEP_CSV,
                spo2_csv: Path = SPO2_CSV,
                nutrition_csv: Path = NUTRITION_CSV, exercise_csv: Path = EXERCISE_CSV,
                grip_csv: Path = GRIP_CSV, nutrition_config: Path = NUTRITION_LOGGING_YAML) -> list[dict]:
    """body / sleep / mind 画面の日次表。データの無い日・指標は空セル（0にしない）

    comp は lib.analytics.body_composition の体組成（体重は全期間・体脂肪率などは HealthPlanet の日だけ）。
    detail は lo..hi の collect_daily_detail()。HRV / RHR のベースラインを STATE.md・mind レポートと同じ関数・窓にする。
    帯（lo / hi）は ±1SD。z の判定は Grafana でしない。
    """
    raw_sleep = pd.read_csv(sleep_csv)
    main = main_sleep(raw_sleep, lo, hi).set_index('date')
    debt = debt_by_day(raw_sleep, lo, hi)

    comp = comp.set_index(comp['date'].dt.date)
    spo2 = _by_date(spo2_csv)
    nut = _by_date(nutrition_csv)
    kcal = _kcal_by_day(nutrition_csv, nutrition_config)
    grip = _by_date(grip_csv)
    grip_series = (pd.to_numeric(grip['grip_kg'], errors='coerce').dropna()
                   if 'grip_kg' in grip.columns else pd.Series(dtype=float))
    sessions = exercise_source.load_sessions(lo, hi, csv_path=exercise_csv)
    cycling = _sport_by_day(sessions, activity.calc_cycling_stats_for_period)
    vitals = {r['date']: {c['label']: c for c in r['vitals']} for r in detail}

    rows = []
    for day in pd.date_range(lo, hi, freq='D').date:
        row = {c: None for c in COLUMNS['daily']}
        row['date'] = day.isoformat()
        for col, src, digits in (('weight', 'weight', 1), ('body_fat_rate', 'body_fat_rate', 1),
                                 ('body_water_rate', 'body_water_rate', 1), ('muscle_kg', 'muscle_mass', 1),
                                 ('lbm_kg', 'lbm', 1), ('ffmi', 'ffmi', 2)):
            row[col] = _num(comp, day, src, digits)
        # nutrition.csv は記録の無い日を 0 で持つ行がある。0 kcal は記録なしとして空にする
        if (_num(nut, day, 'calories') or 0) > 0:
            row['protein_g'] = _num(nut, day, 'protein')
        row['kcal'] = kcal.get(day)
        row['kcal_7d'] = _kcal_7d(kcal, day)
        if day in cycling:
            row['cycling_min'] = cycling[day]['duration']
            hr = cycling[day]['avg_hr']
            row['cycling_hr'] = None if hr is None else round(hr)
        if day in main.index:
            r = main.loc[day]
            for col, src in (('deep_min', 'deepMinutes'), ('light_min', 'lightMinutes'), ('rem_min', 'remMinutes')):
                v = pd.to_numeric(r.get(src), errors='coerce')
                row[col] = None if pd.isna(v) else int(v)
            row['bed_h'] = _clock_h(pd.to_datetime(r['startTime']), evening=True)
            row['wake_h'] = _clock_h(pd.to_datetime(r['endTime']))
        row['debt_h'] = debt.get(day)
        for key, label, digits in (('hrv', 'HRV', 1), ('rhr', 'RHR', 1)):
            c = vitals.get(day, {}).get(label)
            if not c:
                continue
            row[key] = None if c['value'] is None else round(c['value'], digits)
            if c['baseline'] is not None:
                row[f'{key}_base'] = round(c['baseline'], 1)
                if c['std'] is not None:
                    row[f'{key}_lo'] = round(c['baseline'] - c['std'], 1)
                    row[f'{key}_hi'] = round(c['baseline'] + c['std'], 1)
        row['spo2_avg'] = _num(spo2, day, 'avg_spo2')
        row['spo2_min'] = _num(spo2, day, 'min_spo2')
        row['grip'] = _num(grip, day, 'grip_kg')
        window = grip_series[(grip_series.index < day)
                             & (grip_series.index >= day - dt.timedelta(days=GRIP_BASE_DAYS))]
        if len(window) >= GRIP_BASE_MIN_POINTS:
            row['grip_base'] = round(float(window.median()), 1)
        rows.append(row)
    return rows
