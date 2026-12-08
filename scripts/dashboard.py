#!/usr/bin/env python3
"""
週の目標ダッシュボード（claude.ai の Artifact）に載せる数値を JSON に書き出す

ページ（scripts/dashboard/index.html）は数値を持たない。数値はこの JSON 1本で、
Artifact へは agent が添付ファイルとして上げ直す（スクリプトからは公開できない）。
目標値は config/targets.yaml（睡眠）と config/exercise_muscles.yaml の weekly_sets（筋トレ）
から読むので、目標を書き換えればダッシュボードも追随する。

同じ数値を Grafana 用の CSV 7本（nights / weeks / sets / status / current / sets_now /
freshness）としても reports/dashboard/ へ全上書きで書く（docs/grafana.md）。欠測は空セル。
加えて body / sleep / mind 画面用の daily.csv（睡眠・体組成の最初の日から今日まで、1日1行）と、
消耗品画面用の consumables.csv / consumable_purchases.csv（lib/consumables.py）、
お金の画面用の assets.csv / assets_now.csv / goods.csv（lib/assets.py）と balances_daily.csv / balances_now.csv（lib/balances.py）、
瞑想の画面用の meditation_{daily,weeks,now,muse,eval}.csv（lib/meditation.py。muse・eval は satoru の session_log。パスは .env の SATORU_SESSION_LOG）、
老化の画面用の longevity_{catalog,monthly,labs,now,lifespan}.csv（lib/longevity.py。台帳は config/longevity.yaml）、
時間の画面用の time_daily.csv（lib/toggl/summary.py）を書く。
計算は lib/dashboard/（画面ごとの表）とここ（グループの束ね）に1本で、Grafana 側では集計も判定もしない。習慣の行（goals_list）の日数だけは
lib/habits/weekly.py が数え、ここでは並べるだけ（数え方を habits_daily.csv に1本化するため）。

Usage:
    uv run scripts/dashboard.py build [--only goals,daily,consumables,assets,balances,meditation,strength,longevity,time] [--weeks 8]
                                      [--out tmp/dashboard/goals.json] [--csv-dir reports/dashboard]
        --only を省くと全グループ。指定したグループの CSV だけ作り直す（台帳を書いた直後・相場を引いた
        直後に Grafana へ反映する用。全体は約10秒）。--out の JSON は goals を作ったときだけ書く
"""

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

project_root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project_root / 'src'))

from lib.dashboard import daily, goals, screens  # noqa: E402
from lib.dashboard.columns import write_csvs  # noqa: E402
from lib.dashboard.paths import CSV_DIR, SLEEP_CSV  # noqa: E402
from lib.utils.private_data import require_private_path  # noqa: E402
from lib.journal.pipeline import collect_pipeline  # noqa: E402
from lib.journal.state import collect_daily_detail  # noqa: E402

# 画面ごとの表のまとまり。新しい画面はここに1グループ足す（サブコマンドを増やさない）
GROUPS = {
    'goals': lambda today, weeks: goals.goal_tables(today, weeks, collect_pipeline(today)),
    'daily': lambda today, weeks: {'daily': daily.daily_table(today, collect_daily_detail)},
    'consumables': lambda today, weeks: screens.consumable_tables(today),
    'assets': lambda today, weeks: screens.asset_tables(),
    'balances': lambda today, weeks: screens.balance_tables(today),
    'meditation': lambda today, weeks: screens.meditation_tables(today),
    'strength': lambda today, weeks: screens.strength_tables(today),
    'longevity': lambda today, weeks: screens.longevity_tables(today),
    'time': lambda today, weeks: screens.time_tables(today),
}


def build_groups(names, today: dt.date, weeks: int = 8) -> dict[str, list[dict]]:
    """names のグループの表をまとめて返す"""
    if {'goals', 'daily'} & set(names):
        # 読み込み元の symlink 未マウントは「データなし」で正常終了して欠測を捏造するので、ここで落とす
        require_private_path(SLEEP_CSV)
    tables = {}
    for name in names:
        tables.update(GROUPS[name](today, weeks))
    return tables


def _groups_arg(value: str) -> list[str]:
    names = [v.strip() for v in value.split(',') if v.strip()]
    unknown = [n for n in names if n not in GROUPS]
    if unknown or not names:
        raise argparse.ArgumentTypeError(f'不明なグループ: {",".join(unknown) or repr(value)}（{",".join(GROUPS)}）')
    return names


def cmd_build(args) -> int:
    tables = build_groups(args.only or list(GROUPS), dt.date.today(), args.weeks)
    written = write_csvs(tables, Path(args.csv_dir))
    if 'status' in tables:
        out = {k: tables[k] for k in ('status', 'nights', 'weeks', 'sets')}
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out, ensure_ascii=False, indent=1))
        counts = ' '.join(f'{k}={len(tables[k])}' for k in ('nights', 'weeks', 'sets', 'daily') if k in tables)
        print(f'{path}  {counts}', file=sys.stderr)
    for p in written:
        print(f'  {p}', file=sys.stderr)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    b = sub.add_parser('build', help='ダッシュボード用の JSON と Grafana 用の CSV を書き出す')
    b.add_argument('--only', type=_groups_arg, help=f'作るグループをカンマ区切りで（{",".join(GROUPS)}）。省略で全部')
    b.add_argument('--weeks', type=int, default=8)
    b.add_argument('--out', default=str(project_root / 'tmp/dashboard/goals.json'))
    b.add_argument('--csv-dir', default=str(CSV_DIR))
    b.set_defaults(func=cmd_build)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
