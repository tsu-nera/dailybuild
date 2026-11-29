"""
時間の画面（Grafana の time）の表。Toggl Focus の全エントリを日付×プロジェクトの時間に畳む

Toggl のサマリーレポートの初期表示（合計・日ごとの積み上げ・プロジェクト別）を Grafana で見るための材料。
プロジェクト名はデータから取るので、ここにもダッシュボードにも名前を書かない。睡眠などの自動エントリも含める。
日をまたぐエントリ（睡眠）は JST の 0時で切って、それぞれの日に載せる（start の日にまとめると日ごとの棒がずれる）。
Track（time_entries.csv）は deprecated なのでつながない（瞑想の画面と同じ）。
"""

import datetime as dt
from pathlib import Path

import pandas as pd

# プロジェクトの無いエントリ（Toggl の画面の「Without project」）
NO_PROJECT = '(プロジェクトなし)'
COLUMNS = ['date', 'date_ms', 'project', 'hours']


def build(focus_csv: Path, today: dt.date) -> list[dict]:
    """日付・プロジェクトごとの時間。計測中（stop が空）は入れず、today より後の日は作らない

    date_ms は日付の UTC 0時（ミリ秒）。ダッシュボードの timezone が utc なので、Grafana の
    ${__from} / ${__to} と比べて時間範囲で絞る列になる。start / stop は JST の壁時計の時刻
    """
    df = pd.read_csv(focus_csv, usecols=['start', 'stop', 'project_name'], parse_dates=['start', 'stop'])
    df = df[df['stop'].notna()]
    totals: dict[tuple[dt.date, str], float] = {}
    for r in df.itertuples():
        project = r.project_name if isinstance(r.project_name, str) and r.project_name else NO_PROJECT
        start = r.start.to_pydatetime()
        stop = r.stop.to_pydatetime()
        while start < stop:
            midnight = dt.datetime.combine(start.date() + dt.timedelta(days=1), dt.time())
            end = min(stop, midnight)
            key = (start.date(), project)
            totals[key] = totals.get(key, 0.0) + (end - start).total_seconds() / 3600
            start = end
    rows = []
    for (day, project), hours in sorted(totals.items()):
        if day > today:
            continue
        ms = int(dt.datetime.combine(day, dt.time(), dt.timezone.utc).timestamp() * 1000)
        rows.append({'date': day.isoformat(), 'date_ms': ms, 'project': project, 'hours': round(hours, 2)})
    return rows
