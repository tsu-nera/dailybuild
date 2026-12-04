"""読み込むソースの登録（毎日あるもの・疎なもの）と、CSV を日付つきで読む窓口"""

import pandas as pd

from lib import forms_registry
from lib.analytics.body_composition import load_body_composition
from lib.journal import paths
from lib.measurements_registry import Measurement, load_measurements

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
    full = paths.BASE_DIR / path
    if not full.exists():
        return pd.DataFrame()
    df = pd.read_csv(full)
    if df.empty or date_column not in df.columns:
        return pd.DataFrame()
    df['_date'] = pd.to_datetime(df[date_column], errors='coerce').dt.normalize()
    return df.dropna(subset=['_date'])


def _main_sleep(df):
    """主睡眠だけに絞る。昼寝を睡眠時間として数えないため"""
    if df.empty or 'isMainSleep' not in df.columns:
        return df
    flag = df['isMainSleep'].astype(str).str.lower().isin(['true', '1'])
    return df[flag]


# 日次指標の元データ。source key -> (path, 日付列)。metrics.collect_metrics() と
# metrics._metrics_frame() の両方が同じソースを読むための単一の定義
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
    df = load_body_composition(paths.BASE_DIR)
    if df.empty:
        return pd.DataFrame()
    return df.assign(_date=df['date'])
