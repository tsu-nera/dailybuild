#!/usr/bin/env python
# coding: utf-8
"""
体組成の日次系列（全期間・1日1行）。体組成を読む画面・レポートはここだけを呼ぶ

経路のつなぎ方はこのモジュール（と体重の優先順を持つ weight_daily.SOURCES）だけが知る。
読み手が CSV を直に読んで経路を選ぶと、画面ごとに期間と値が食い違う。

- weight / source: weight_daily.SOURCES の優先順（HealthPlanet → Google Health）で日ごとに1経路。2012〜
- 体脂肪率・筋肉量・体水分率・骨量・体内年齢・内臓脂肪・筋質点数など: HealthPlanet だけ（2020-01〜）。
  機器ごとに推定式が違うので、経路をまたいでつながない
- lbm / ffmi: body.prepare_body_df() が足す派生列。HealthPlanet の行の体重と体脂肪量から出すので、
  体脂肪量がある日だけ値が入る（Google Health の体重と HealthPlanet の体脂肪量を混ぜない）

欠測は NaN のまま（0 にしない）。どの経路にも値の無い日は行を作らない。
source は体重の経路で、体重が無く HealthPlanet の体組成だけある日は空。

同じ日に HealthPlanet の行が複数あれば先の行を採る。weight_daily（reports/weight_daily.csv）と
同じ規則にして、体重と体組成が同じ測定から来るようにする。
"""

from collections.abc import Callable
from pathlib import Path

import pandas as pd

from lib.analytics.body import prepare_body_df
from lib.analytics.weight_daily import SOURCES, build_weight_daily

HEALTHPLANET = 'healthplanet'

# HealthPlanet だけが持つ列（weight 以外）
HEALTHPLANET_COLUMNS = ['body_fat_rate', 'body_fat_mass', 'visceral_fat_level', 'basal_metabolic_rate',
                        'muscle_mass', 'bone_mass', 'body_age', 'body_water_rate', 'muscle_quality_score']
DERIVED_COLUMNS = ['lbm', 'ffmi']
COLUMNS = ['date', 'weight', 'source', *HEALTHPLANET_COLUMNS, *DERIVED_COLUMNS]


def _healthplanet_columns(df):
    """HealthPlanet の行を1日1行にし、体組成の列と派生列だけを返す"""
    df = df.reindex(columns=['date', 'weight', *HEALTHPLANET_COLUMNS])
    df['date'] = pd.to_datetime(df['date']).dt.normalize()
    df = df.drop_duplicates(subset=['date'], keep='first')
    for col in ['weight', *HEALTHPLANET_COLUMNS]:
        df[col] = pd.to_numeric(df[col], errors='coerce')
    df = prepare_body_df(df)
    df = df[['date', *HEALTHPLANET_COLUMNS, *DERIVED_COLUMNS]]
    return df.dropna(subset=[*HEALTHPLANET_COLUMNS, *DERIVED_COLUMNS], how='all')


def build_body_composition(frames):
    """経路ごとの DataFrame から1日1行の体組成を作る

    Parameters
    ----------
    frames : dict[str, DataFrame]
        source 名（weight_daily.SOURCES の1列目）→ 元 CSV をそのまま読んだもの。無い経路は省いてよい

    Returns
    -------
    DataFrame
        COLUMNS の列。date（datetime64、時刻 0:00）昇順
    """
    weight = build_weight_daily(frames)
    hp = frames.get(HEALTHPLANET)
    if hp is None or hp.empty:
        comp = pd.DataFrame(columns=['date', *HEALTHPLANET_COLUMNS, *DERIVED_COLUMNS])
    else:
        comp = _healthplanet_columns(hp)
    if weight.empty and comp.empty:
        return pd.DataFrame(columns=COLUMNS)
    weight = weight.astype({'date': 'datetime64[ns]'})
    comp = comp.astype({'date': 'datetime64[ns]'})
    merged = weight.merge(comp, on='date', how='outer').sort_values('date')
    return merged[COLUMNS].reset_index(drop=True)


def read_frames(resolve: Callable[[str], Path]):
    """SOURCES の CSV を読む。resolve はリポジトリからの相対パスを実パスにする。無いファイルは省く"""
    frames = {}
    for source, path, *_ in SOURCES:
        full = resolve(path)
        if full.exists():
            frames[source] = pd.read_csv(full)
    return frames


def read_body_composition(resolve: Callable[[str], Path]):
    """resolve で SOURCES の CSV を読んで build_body_composition() に渡す"""
    return build_body_composition(read_frames(resolve))


def load_body_composition(base_dir: Path):
    """base_dir（リポジトリの根）から読む"""
    return read_body_composition(lambda rel: base_dir / rel)
