"""STATE.md の「パイプライン」（取得元ごとの鮮度）と、最後の daily-fetch.sh のログ"""

import datetime as dt
import re

import pandas as pd

from lib import forms_registry
from lib.journal import paths, sources

# 取得パイプラインの鮮度。(表示名, パス, 日付列, 許容遅れ日数, 状態, 備考)
# パスの {year} は対象日の年で埋める（MF は年ごとにファイルが分かれる）。
#
# 状態の3分類。**「直さないと決めたもの」を要確認のまま置かない。** 毎日赤い行が
# あると表そのものが読み飛ばされるようになり、本当に新しい異常が埋もれる
# （sources.SPARSE_SOURCES で疎な指標の不在を毎日「欠測」と書かないのと同じ理由）。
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


PIPELINE_SOURCES = pipeline_sources(sources.FORMS)

# 毎日出る既知のログ警告。新規と同じ場所に並べると新規が埋もれるので分けて出す。
# 消さないのは、件数や範囲が変わったときに文言も変わるため（9件→15件は見える）。
KNOWN_LOG_WARNINGS = [
    '連携が正常でない口座が',
    'activityCalories / sedentaryMinutes',
    'メイン睡眠に重なる短いセッション',
    'push 対象期間',
]


def collect_pipeline(target: dt.date) -> list[dict]:
    """各ソースの最終行と遅れ日数。未来日は当日で切る（MF は未来明細を持つ）"""
    ts = pd.Timestamp(target)
    rows = []
    for name, path, column, tolerance, status, note in PIPELINE_SOURCES:
        df = sources._read(path.format(year=target.year), column)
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
    log_dir = paths.BASE_DIR / 'logs' / 'daily-routine'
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
