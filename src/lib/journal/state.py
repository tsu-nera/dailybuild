"""reports/journal/STATE.md（いま何がどうなっているか）。毎回まるごと作り直す"""

import datetime as dt
import re

import pandas as pd

from lib import exercise_source, hevy_csv
from lib.analytics import mind as mind_lib
from lib.analytics import workout as workout_lib
from lib.journal import metrics, paths, pipeline, skeleton, sources, streaks
from lib.utils.private_data import ensure_dir, require_private_write

# ---------------------------------------------------------------------------
# STATE.md（現在の状態）
#
# 週ファイルは「その日そう判断した」という不変の経過で、追記しかしない。
# STATE.md はその逆で、毎回まるごと捨てて作り直す揮発した現在値。両者を
# 同じファイルに置くと、集約（毎日書き換わる）を追記の場所に置くことになり、
# agent が毎日 rollup を書き直す羽目になる。実際その運用で、事実が変わって
# いないのに表現だけが毎日漂流していた。
# ---------------------------------------------------------------------------

# ACTIONS.md の状態欄。ここに無い語は「未解決」に倒す（見落とすより出しすぎる）
ACTION_CLOSED = {'達成', '撤回', '不要'}


def collect_open_actions() -> list[dict]:
    """ACTIONS.md の未解決行。ファイルが無ければ空

    台帳を別ファイルにしてあるのは、書き込みを1行に局所化するため。
    日次 review の散文に埋めると「何を出して、どうなったか」を引くのに
    週ファイル全体を読み直すことになる（実際そうなっていた）。
    """
    if not paths.ACTIONS_FILE.exists():
        return []
    rows = []
    for line in paths.ACTIONS_FILE.read_text(encoding='utf-8').splitlines():
        if not line.startswith('|'):
            continue
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if len(cells) < 3 or set(cells[0]) <= set('- :'):
            continue
        if not re.match(r'^\d{4}-\d{2}-\d{2}$', cells[0]):
            continue
        if cells[2] in ACTION_CLOSED:
            continue
        rows.append({'issued': cells[0], 'action': cells[1], 'status': cells[2],
                     'note': cells[4] if len(cells) > 4 else ''})
    return rows


def _fmt_streak(row: dict) -> str:
    when = row['first'].strftime('%m-%d')
    body = f"{row['days']}日（{when}〜"
    body += '当日' if row['through_today'] else '前日'
    body += '）'
    if row['gaps']:
        body += f" ※欠測{row['gaps']}日を挟む"
    return body


# STATE.md「直近7日の日別」に出す自律神経指標。(ラベル, ソースキー, 値の列, BASELINE_WINDOWS のキー, 桁数)
# ベースラインと z は mind レポートと同じ mind.calculate_baseline_metrics() で求める
_BASELINE_SPECS = [
    ('HRV', 'hrv', 'daily_rmssd', 'hrv_daily', 1),
    ('RHR', 'rhr', 'resting_heart_rate', 'rhr', 0),
]


def collect_daily_detail(target: dt.date, days: int = 7) -> list[dict]:
    """直近 days 日の入床・起床時刻と、HRV / RHR のベースライン・z を日ごとに返す

    ベースラインは全履歴に対して移動平均を取る（mind レポートと同じ関数・窓）。
    入床・起床は主睡眠（isMainSleep）の startTime / endTime。昼寝を選ばない。
    """
    ts = pd.Timestamp(target)
    dates = pd.date_range(ts - pd.Timedelta(days=days - 1), ts, freq='D')

    sleep = sources._main_sleep(sources._source('sleep'))
    if not sleep.empty:
        sleep = sleep.groupby('_date').first()

    frames = {}
    for _label, key, col, window, _digits in _BASELINE_SPECS:
        df = sources._source(key)
        if df.empty or col not in df.columns:
            frames[key] = pd.DataFrame()
            continue
        df = df.groupby('_date').first().sort_index()
        df[col] = pd.to_numeric(df[col], errors='coerce')
        frames[key] = mind_lib.calculate_baseline_metrics(
            df, col, baseline_window=mind_lib.BASELINE_WINDOWS[window])

    rows = []
    for day in dates:
        row = {'date': day.date(), 'bed': None, 'wake': None, 'vitals': []}
        if not sleep.empty and day in sleep.index:
            for field, src in (('bed', 'startTime'), ('wake', 'endTime')):
                value = sleep.loc[day].get(src)
                if pd.notna(value):
                    row[field] = pd.to_datetime(value).strftime('%H:%M')
        for label, key, col, _window, digits in _BASELINE_SPECS:
            df = frames[key]
            cell = {'label': label, 'digits': digits,
                    'value': None, 'z': None, 'baseline': None, 'std': None}
            if not df.empty and day in df.index:
                rec = df.loc[day]
                for name, src in (('value', col), ('z', f'{col}_z_score'),
                                  ('baseline', f'{col}_baseline'),
                                  ('std', f'{col}_baseline_std')):
                    v = rec.get(src)
                    cell[name] = float(v) if pd.notna(v) else None
            row['vitals'].append(cell)
        rows.append(row)
    return rows


def collect_weekly_sets(target: dt.date) -> dict | None:
    """対象日の ISO 週の部位別セット数（目標・今週・残り）。body レポートと同じ関数

    workouts.csv が無い、または `weekly_sets` の目標が空なら None。
    """
    # paths.BASE_DIR からその都度組み立てる（テストが paths.BASE_DIR を差し替えるため）
    workouts_csv = paths.BASE_DIR / 'data' / 'hevy' / 'workouts.csv'
    if not workouts_csv.exists():
        return None
    targets = workout_lib.load_weekly_set_targets()
    if not targets:
        return None
    week_label = workout_lib.recent_iso_weeks(1, today=pd.Timestamp(target))[0]
    year_str, week_str = week_label.split('-W')
    monday = dt.date.fromisocalendar(int(year_str), int(week_str), 1)
    sessions = exercise_source.load_sessions(
        monday, monday + dt.timedelta(days=6),
        csv_path=paths.BASE_DIR / 'data' / 'googlehealth' / 'exercise.csv')
    session_dates = set()
    if sessions is not None:
        strength = sessions[sessions['exercise_type'].isin(exercise_source.STRENGTH_TYPES)]
        session_dates = set(strength['start'].dt.date)
    return workout_lib.weekly_set_status(
        hevy_csv.parse_hevy_csv(workouts_csv), week_label, session_dates,
        workout_lib.load_muscle_mapping(), targets)


def _fmt_vital(cell: dict) -> tuple[str, str]:
    """(値セル, 基準セル)。|z| が閾値以上なら mind レポートと同じ (z±x.x) を付ける"""
    if cell['value'] is None:
        value = '-'
    else:
        value = f"{cell['value']:.{cell['digits']}f}"
        if cell['z'] is not None and abs(cell['z']) >= mind_lib.Z_FLAG_THRESHOLD:
            value += f" (z{cell['z']:+.1f})"
    if cell['baseline'] is None:
        base = '-'
    else:
        std = '-' if cell['std'] is None else f"{cell['std']:.1f}"
        base = f"{cell['baseline']:.1f} ± {std}"
    return value, base


def render_state(target: dt.date) -> str:
    """STATE.md の全文。生成物なので毎回まるごと差し替える"""
    lines = [
        '# STATE',
        '',
        '**生成物。手で編集しない**（`scripts/journal_skeleton.py` が毎日全上書きする）。',
        'ここは「いま何がどうなっているか」だけを持つ。「その日そう判断した」という',
        '経過は週ファイル（`YYYY-Wxx.md`）、来月も真な事実は memory に置く。',
        '',
        f'- 対象日: {target.isoformat()} ({skeleton.WEEKDAY_JA[target.weekday()]})',
        '',
        '## 現在値',
        '',
        *metrics.metric_table(metrics.collect_metrics(target)),
    ]

    lines += ['', '## 直近7日の日別', '']
    detail = collect_daily_detail(target)
    header = ['日付', '入床', '起床']
    for label, *_ in _BASELINE_SPECS:
        header += [label, f'{label} 基準']
    lines += ['| ' + ' | '.join(header) + ' |', '|' + '---|' * len(header)]
    for row in detail:
        cells = [f"{row['date'].strftime('%m-%d')} ({skeleton.WEEKDAY_JA[row['date'].weekday()]})",
                 row['bed'] or '-', row['wake'] or '-']
        for cell in row['vitals']:
            cells += list(_fmt_vital(cell))
        lines.append('| ' + ' | '.join(cells) + ' |')
    windows = '・'.join(f"{label} {mind_lib.BASELINE_WINDOWS[w]}日"
                        for label, _k, _c, w, _d in _BASELINE_SPECS)
    lines += ['', f'> 入床・起床は主睡眠の開始・終了（Fitbit）。布団を出た時刻ではない。'
                  f'基準は移動平均 ± SD（{windows}）。'
                  f'`(z±x.x)` は |z| ≥ {mind_lib.Z_FLAG_THRESHOLD} の日。']

    sets = collect_weekly_sets(target)
    if sets:
        lines += ['', f"## 今週の部位別セット数（{sets['week_label']}）", '',
                  '| 部位 | 今週 | 目標 | 残り |', '|---|---|---|---|']
        lines += [f"| {r['label']} | {r['actual']} | {r['target']} | {r['remaining']} |"
                  for r in sets['rows']]
        lines += ['', '> 目標は `config/exercise_muscles.yaml` の `weekly_sets`。']
        if sets['missing_export_dates']:
            lines.append('> Hevy の export に入っていないセッションがある（'
                         + ', '.join(sets['missing_export_dates'])
                         + '）。セット数は過少の可能性がある')

    lines += ['', '## 継続中のストリーク', '']
    active = streaks.collect_streaks(target)
    if active:
        lines += ['| 条件 | 継続 |', '|---|---|']
        lines += [f"| {r['label']} | {_fmt_streak(r)} |" for r in active]
        lines += ['', '> 2日以上のものだけ。',
                  '> **日数はレビュー本文に書かない。**データの訂正で後から変わるので、不変の記録に残すと嘘になる。']
    else:
        lines.append('継続中のものは無い（2日以上）。')

    lines += ['', '## 最終記録（疎な指標）', '']
    sparse = skeleton.collect_sparse(target)
    if sparse:
        lines += ['| 指標 | 最終 | 経過 | 間隔 | 判定 | 測るとき |',
                  '|---|---|---|---|---|---|']
        for row in sparse:
            last = '-' if row['last'] is None else row['last'].strftime('%m-%d')
            every = '-' if row['every'] is None else f"{row['every']}日ごと"
            verdict = '-' if row['overdue'] is None else ('期限切れ' if row['overdue'] else 'OK')
            lines.append(f"| {row['name']} | {last} | {skeleton._fmt_elapsed(row)} | {every} "
                         f"| {verdict} | {row['when'] or '-'} |")
        lines += ['', '> 間隔ときっかけの定義は `config/measurements.yaml`。'
                      '期限切れの指標と、`測るとき` に当たる日だけ触れる。']
    else:
        lines.append('-')

    lines += ['', '## 未解決のアクション', '']
    actions = collect_open_actions()
    if actions:
        lines += ['| 発行日 | アクション | 状態 | 備考 |', '|---|---|---|---|']
        lines += [f"| {a['issued']} | {a['action']} | {a['status']} | {a['note']} |"
                  for a in actions]
        lines += ['', f'> 全履歴は [ACTIONS.md]({paths.ACTIONS_FILE.name})。']
    else:
        lines.append(f'なし（台帳: [ACTIONS.md]({paths.ACTIONS_FILE.name})）。')

    lines += ['', '## パイプライン', '',
              '| ソース | 最終 | 遅れ | 判定 | 備考 |', '|---|---|---|---|---|']
    for row in pipeline.collect_pipeline(target):
        if row['status'] == 'degraded':
            verdict = '欠損あり' if row['ok'] else '欠損あり・要確認'
        else:
            verdict = 'OK' if row['ok'] else '要確認'
        if row['last'] is None:
            lines.append(f"| {row['name']} | - | - | {verdict} | データなし |")
            continue
        lines.append(
            f"| {row['name']} | {row['last'].strftime('%m-%d')} | {row['behind']}日 "
            f"| {verdict} | {row['note']} |")
    lines += ['', '> `欠損あり` は取得が動いているのにデータが構造的に欠けているもので、'
                  '**数値をそのまま読むと過少になる**。']

    run = pipeline.collect_last_run()
    if run:
        lines += ['', f"**最終実行**: {run['date']} "
                      f"({'完了' if run['complete'] else '未完了'})"]
        if run['failed']:
            lines.append(f"**失敗ステップ**: {run['failed']}")
        if run['warnings']:
            lines += ['', '**ログの警告（新規）**:']
            lines += [f'- {w}' for w in run['warnings']]
        if run['known_warnings']:
            lines += ['', '**ログの警告（既知・毎日出る）**:']
            lines += [f'- {w}' for w in run['known_warnings']]

    lines += ['', *[f'⚠️ {w}' for w in skeleton.warn_unwritten(target)]]
    return '\n'.join(lines).rstrip('\n') + '\n'


def write_state(target: dt.date) -> str:
    path = require_private_write(paths.STATE_FILE)
    ensure_dir(path.parent)
    path.write_text(render_state(target), encoding='utf-8')
    return str(path)
