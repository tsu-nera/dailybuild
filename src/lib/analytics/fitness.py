"""
心肺の体力の日次系列: 息が上がる運動の時間・推定 VO2peak（Nes 2011）・体力年齢

Fitbit の VO2max（cardio_score.csv）は 2026-09 で取得が止まり、それ以前も安静時心拍からの推定だった。
ここでは運動をしなくても出せる HUNT の推定式で代わりの値を作る。

- vigorous_min: 心拍が Fitbit の cardio・peak ゾーンにいた分数。AZM は両ゾーンを1分=2で数えるので2で割る
- vo2_nes: Nes BM et al. Med Sci Sports Exerc 2011;43(11):2024-30（PMID 21502897）の男性の式。
  係数は Peterman JE et al. JAHA 2020（PMC7428991）の表1で確かめた（原論文の本文は未読）。
  入力は年齢・腹囲（健診）・安静時心拍・PA 指数。PA 指数は本来は質問紙（頻度×強さ×時間、0〜45）で、
  ここでは AZM から当てはめる（PA_* の定数）。直近 WINDOW_DAYS 日で数え、窓の中の観測が
  MIN_DAYS 日に満たない日は空にする
- fitness_age: vo2_nes を HUNT3 の実測の年代別平均（Loe H et al. PLoS One 2013;8(5):e64319 の表2、男性）に
  照らした年齢。年代の中央の年齢の間を直線で補い、端の外は隣の区間の傾きで外挿する

誤差: 式の SEE は 5.7 ml/kg/min で、体力年齢にすると ±14歳ほど。年をまたぐ変化を見るためのもの。
式の安静時心拍は起きて座った測定が前提で、Fitbit の値はそれより低いので推定は高めに出る。
女性の式は持たない（personal.yaml に性別が無く、本人は男性）。
"""

from collections.abc import Callable
from pathlib import Path

import pandas as pd

from lib.analytics.hr_zones import load_personal_config

AZM_CSV = 'data/wearable/active_zone_minutes.csv'
RHR_CSV = 'data/wearable/heart_rate.csv'
CHECKUP_CSV = 'data/checkup.csv'

# Nes 2011 男性: VO2peak = 100.27 − 0.296·年齢 + 0.226·PA − 0.369·腹囲(cm) − 0.155·安静時心拍
NES_MALE = {'intercept': 100.27, 'age': -0.296, 'pa': 0.226, 'waist': -0.369, 'rhr': -0.155}

WINDOW_DAYS = 28
MIN_DAYS = 14
# 「息が上がる・汗をかく運動をした日」= cardio・peak に10分以上いた日
HARD_DAY_MIN = 10
# PA 指数 = 頻度 × 強さ × 時間。頻度は HUNT の選択肢（週1回未満 0・週1回 1・週2〜3回 2・ほぼ毎日 3）に
# 週あたりの日数を丸めて当てる。強さは「息が上がる・汗をかく」の 5（限界までの 10 は AZM から判別できない）。
# 時間は1回30分以上の 1.5（AZM には運動の長さが無い。高強度に入るのは自転車・ランの30〜60分の回と仮定）
PA_FREQ_BOUNDS = [(0.75, 0), (1.5, 1), (4.0, 2)]  # 週の日数がこの値未満ならこの点。超えたら 3
PA_INTENSITY = 5
PA_DURATION = 1.5

# Loe 2013 表2 男性の VO2max 平均（ml/kg/min）。年代の中央の年齢に置く（70歳以上は 75）
HUNT3_MALE_NORM = [(25, 54.4), (35, 49.1), (45, 47.2), (55, 42.6), (65, 39.2), (75, 35.3)]

COLUMNS = ['date', 'vigorous_min', 'hard_days_per_week', 'pa_index', 'rhr_28d', 'waist', 'age',
           'vo2_nes', 'fitness_age']


def pa_frequency(days_per_week: float) -> int:
    for bound, score in PA_FREQ_BOUNDS:
        if days_per_week < bound:
            return score
    return 3


def vo2_nes_male(age: float, pa: float, waist: float, rhr: float) -> float:
    c = NES_MALE
    return c['intercept'] + c['age'] * age + c['pa'] * pa + c['waist'] * waist + c['rhr'] * rhr


def fitness_age(vo2: float) -> float:
    """VO2 を HUNT3 の年代別平均に照らした年齢（平均は年齢とともに下がる）"""
    pts = HUNT3_MALE_NORM
    for (a0, v0), (a1, v1) in zip(pts, pts[1:]):
        if vo2 >= v1 or (a1, v1) == pts[-1]:
            return a0 + (v0 - vo2) * (a1 - a0) / (v0 - v1)
    raise AssertionError('unreachable')


def build_fitness(azm: pd.DataFrame, rhr: pd.DataFrame, checkup: pd.DataFrame, birth) -> pd.DataFrame:
    """日ごとの系列。AZM の行がある日だけ行を作る"""
    a = azm.copy()
    a['date'] = pd.to_datetime(a['date'])
    a = a.set_index('date').sort_index()
    vig = (a['cardioActiveZoneMinutes'].fillna(0) + a['peakActiveZoneMinutes'].fillna(0)) / 2
    vig[a['activeZoneMinutes'].isna() & a['cardioActiveZoneMinutes'].isna()] = float('nan')

    win = f'{WINDOW_DAYS}D'
    observed = vig.notna().astype(float).rolling(win).sum()
    hard = (vig >= HARD_DAY_MIN).astype(float).where(vig.notna()).rolling(win).sum()
    hard_per_week = (hard / observed * 7).where(observed >= MIN_DAYS)

    r = rhr.copy()
    r['date'] = pd.to_datetime(r['date'])
    r = r.set_index('date').sort_index()['resting_heart_rate']
    r = r.reindex(r.index.union(vig.index))
    rhr_28 = r.rolling(win).mean().where(r.notna().astype(float).rolling(win).sum() >= MIN_DAYS)

    w = checkup[['date', '腹囲']].dropna().copy()
    w['date'] = pd.to_datetime(w['date'])
    w = w.set_index('date').sort_index()['腹囲']

    out = pd.DataFrame({'vigorous_min': vig})
    out['hard_days_per_week'] = hard_per_week
    out['pa_index'] = hard_per_week.map(
        lambda d: pa_frequency(d) * PA_INTENSITY * PA_DURATION if pd.notna(d) else float('nan'))
    out['rhr_28d'] = rhr_28.reindex(out.index)
    # 腹囲は健診の点。最初の健診より前は最初の値を当てる（腹囲は年単位でしか動かず、健診は年1〜2回）
    out['waist'] = w.reindex(out.index.union(w.index)).ffill().bfill().reindex(out.index) if len(w) else float('nan')
    born = pd.Timestamp(birth)
    out['age'] = (out.index - born).days / 365.2425
    vo2 = vo2_nes_male(out['age'], out['pa_index'], out['waist'], out['rhr_28d'])
    out['vo2_nes'] = vo2
    out['fitness_age'] = vo2.map(lambda v: fitness_age(v) if pd.notna(v) else float('nan'))
    out = out.reset_index().rename(columns={'index': 'date'})
    out['date'] = out['date'].dt.date
    return out[COLUMNS]


def read_fitness(resolve: Callable[[str], Path]) -> pd.DataFrame:
    """resolve で CSV を読んで build_fitness() に渡す（longevity の LOADERS の窓口）"""
    birth = load_personal_config().get('birth_date')
    if not birth:
        return pd.DataFrame(columns=COLUMNS)
    return build_fitness(pd.read_csv(resolve(AZM_CSV)), pd.read_csv(resolve(RHR_CSV)),
                         pd.read_csv(resolve(CHECKUP_CSV)), birth)
