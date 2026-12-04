#!/usr/bin/env python
# coding: utf-8
"""
ジャーナルの骨組み（数値・変化・欠測）を週ファイルへ追記する

gtd の reviewing-health の記録手順は対話が主目的で、人がレビューを回さないと1行も残らない。
実際 2026-08-07 から3週間、うつエピソードで HRV が大きく動いた期間が丸ごと
空いた。記録が最も必要な状態が、記録が最も途切れやすい状態と一致している。

そこで数値の骨組みだけを機械が毎日書く。考察・Action Plan は gtd の reviewing-health の記録手順が
`<!-- review:start -->` 区間へ書き、機械はその不在を警告するだけ。骨組みは
`<!-- skeleton:start -->` 〜 `<!-- skeleton:end -->` に囲まれており、
再実行するとこの区間だけを差し替える。区間外に書かれた考察は保持する。

**マーカーを持たない既存エントリには一切触れない。** journal 移行前に人と
agent が書いた日次エントリ（2026-08-07 など）を機械が書き換えないため。

同時に `reports/journal/STATE.md` を全上書きで生成する。週ファイルが
「その日そう判断した」という**不変の経過**なのに対し、STATE.md は
「いま何がどうなっているか」という**揮発する現在値**で、性質が正反対のため
別ファイルに分けてある。ストリーク（連続日数）と鮮度は毎日計算し直せるので
agent に書かせない。書かせると毎日言い換えが発生して事実が漂流する。

中身は src/lib/journal/（sources・metrics・skeleton・streaks・pipeline・state）。

Usage:
    uv run scripts/journal_skeleton.py                 # 今日
    uv run scripts/journal_skeleton.py --date 2026-08-20
    uv run scripts/journal_skeleton.py --since 2026-08-10   # 範囲を遡って生成
    uv run scripts/journal_skeleton.py --state-only    # STATE.md だけ作り直す
"""

import argparse
import datetime as dt
import sys
from pathlib import Path

project_root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project_root / 'src'))

from lib.journal import metrics, skeleton, state  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description='Journal skeleton writer')
    parser.add_argument('--date', type=dt.date.fromisoformat, default=None,
                        help='対象日（既定: 今日）')
    parser.add_argument('--since', type=dt.date.fromisoformat, default=None,
                        help='この日から --date までを遡って生成')
    parser.add_argument('--state-only', action='store_true',
                        help='週ファイルに触らず STATE.md だけ作り直す')
    args = parser.parse_args()

    end = args.date or dt.date.today()
    start = args.since or end
    if start > end:
        print(f'エラー: --since {start} が対象日 {end} より後', file=sys.stderr)
        return 1

    if not args.state_only:
        day = start
        while day <= end:
            action = skeleton.upsert_entry(day)
            index = skeleton.ensure_index_row(day)
            print(f'{day} {skeleton.week_file(day).name}: {action} (index: {index})')
            day += dt.timedelta(days=1)

    # STATE.md / metrics_daily.csv / weight_daily.csv はどれも生成物なので毎回まるごと差し替える。
    # 遡り生成でも「いまの状態」は1つしか無いので、対象日ではなく最終日ぶんだけを書く
    print(f'STATE: {state.write_state(end)}')
    print(f'METRICS: {metrics.write_metrics_csv()}')
    print(f'WEIGHT: {metrics.write_weight_csv()}')

    for w in skeleton.warn_unwritten(end):
        print(f'\u26a0\ufe0f {w}', file=sys.stderr)
    return 0


if __name__ == '__main__':
    exit(main())
