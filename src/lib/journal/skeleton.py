"""週ファイル（reports/journal/YYYY-Wxx.md）の骨組みと索引（JOURNAL.md）"""

import datetime as dt
import re
from pathlib import Path

import pandas as pd

from lib import gcalendar
from lib.bowel.render import CATEGORY_BOUNDS
from lib.journal import metrics, paths, sources
from lib.utils.private_data import ensure_dir, require_private_write

WEEKDAY_JA = ['月', '火', '水', '木', '金', '土', '日']



START_MARKER = '<!-- skeleton:start -->'
END_MARKER = '<!-- skeleton:end -->'

# 散文側のマーカー。書くのは agent（gtd の reviewing-health の記録手順）で、機械は不在を検出するだけ。
REVIEW_MARKER = '<!-- review:start -->'
WEEKLY_MARKER = '<!-- weekly:start -->'


def collect_missing(target: dt.date) -> list[str]:
    """毎日あるはずのソースのうち、当日の行が無いものを列挙する"""
    ts = pd.Timestamp(target)
    missing = []
    for label, path, col in sources.DAILY_SOURCES:
        df = sources._read(path, col)
        if df.empty or not (df['_date'] == ts).any():
            missing.append(label)
    return missing


def collect_sparse(target: dt.date) -> list[dict]:
    """疎なソースの最終記録・経過日数・期限切れ判定

    期限切れは「経過日数 > expect_every_days」。一度も記録が無ければ、間隔を
    持つものだけ期限切れにする。間隔を持たないもの（null・フォーム）は判定しない
    （overdue=None）
    """
    ts = pd.Timestamp(target)
    rows = []
    for m in sources.SPARSE_SOURCES:
        df = sources._read(m.csv, m.date_column)
        past = df[df['_date'] <= ts] if not df.empty else df
        last = None if past.empty else past['_date'].max()
        days = None if last is None else (ts - last).days
        every = m.expect_every_days
        overdue = None if every is None else (days is None or days > every)
        rows.append({'name': m.name, 'last': last, 'days': days, 'every': every,
                     'overdue': overdue, 'when': m.when})
    return rows


def _fmt_elapsed(row: dict) -> str:
    if row['days'] is None:
        return '記録なし'
    return '当日' if row['days'] == 0 else f"{row['days']}日前"


def collect_last_seen(target: dt.date) -> list[str]:
    """疎なソースの最終記録を「表示名 N日前（MM-DD）」で返す。期限切れには印を足す"""
    out = []
    for row in collect_sparse(target):
        text = f"{row['name']} {_fmt_elapsed(row)}"
        if row['last'] is not None:
            text += f"（{row['last'].strftime('%m-%d')}）"
        if row['overdue']:
            text += f"・期限切れ（{row['every']}日ごと）"
        out.append(text)
    return out


def collect_bowel(target: dt.date) -> dict | None:
    """当日の排便記録と直近7日の内訳。記録が一度も無ければ None

    **平均は出さない。** ブリストルは 1〜7 の順序尺度で 4 が最良の U 字
    なので、型の平均は 1 と 7 の日を「理想的（4）」と書いてしまう。
    回数の日平均も出さない。記録の無い日を 0 とみなすと未記録と便秘が
    同じ値になり、欠測を捏造する（分母を記録のあった日に取り替えると
    今度はほぼ常に 1 以上になって情報が消える）。件数と日数をそのまま
    並べ、解釈は読み手に渡す。
    """
    df = sources._read('data/bowel.csv', 'date')
    if df.empty or 'bristol' not in df.columns:
        return None
    ts = pd.Timestamp(target)
    types = pd.to_numeric(df['bristol'], errors='coerce')

    today = types[df['_date'] == ts].dropna()
    window = types[(df['_date'] >= ts - pd.Timedelta(days=6))
                   & (df['_date'] <= ts)].dropna()
    days = df.loc[window.index, '_date'].nunique() if len(window) else 0

    return {
        'today': [int(v) for v in today],
        'today_rows': int((df['_date'] == ts).sum()),
        'week_count': int(len(window)),
        'week_days': days,
        'week_categories': {
            name: int(((window >= lo) & (window <= hi)).sum())
            for name, (lo, hi) in CATEGORY_BOUNDS.items()
        },
    }


def collect_schedule(target: dt.date) -> list[str]:
    """対象日にかかる予定を「名前（終日）」「名前 HH:MM-HH:MM」で返す。無ければ空"""
    df = gcalendar.load(paths.BASE_DIR / 'data' / 'calendar' / 'events.csv')
    items = []
    for _, row in gcalendar.events_on(df, target).iterrows():
        if row['all_day'] == 'True':
            items.append(f"{row['summary']}（終日）")
        else:
            start, end = gcalendar.bounds(row)
            items.append(f"{row['summary']} {start:%H:%M}-{end:%H:%M}")
    return items


def collect_comment(target: dt.date) -> str | None:
    man = sources._read('data/daily_morning.csv', 'date')
    if man.empty or 'comment' not in man.columns:
        return None
    row = man[man['_date'] == pd.Timestamp(target)]
    if row.empty:
        return None
    value = row.iloc[0]['comment']
    return None if pd.isna(value) else str(value).strip() or None



def _fmt_bowel(bowel: dict) -> str:
    """当日の型を並べ、直近7日は件数・日数・3分類の内訳を出す"""
    if bowel['today']:
        today = f"{bowel['today_rows']}回（型 {'、'.join(str(v) for v in bowel['today'])}）"
    elif bowel['today_rows']:
        # 送信はあったが型が読めない（未回答・パース不能）。0回と書かない
        today = f"{bowel['today_rows']}回（型 不明）"
    else:
        today = '記録なし'
    cats = '・'.join(f'{name}{n}' for name, n in bowel['week_categories'].items())
    return (f"当日 {today} / 直近7日 {bowel['week_count']}件・"
            f"{bowel['week_days']}日（{cats}）")


def render_skeleton(target: dt.date) -> str:
    rows = metrics.collect_metrics(target)
    missing = collect_missing(target)
    comment = collect_comment(target)
    bowel = collect_bowel(target)

    lines = [START_MARKER, '', *metrics.metric_table(rows)]
    lines.append('')
    schedule = collect_schedule(target)
    if schedule:
        lines.append(f"**予定**: {'、'.join(schedule)}")
        lines.append('')
    if bowel:
        lines.append(f'**排便**: {_fmt_bowel(bowel)}')
        lines.append('')
    if comment:
        lines.append(f'**コメント（日次記録）**: {comment}')
        lines.append('')
    lines.append(f"**欠測**: {'、'.join(missing) if missing else 'なし'}")
    last_seen = collect_last_seen(target)
    if last_seen:
        lines.append('')
        lines.append(f"**最終記録（疎な指標）**: {'、'.join(last_seen)}")
    lines.append('')
    lines.append(END_MARKER)
    return '\n'.join(lines)


def week_file(target: dt.date) -> Path:
    iso = target.isocalendar()
    return paths.JOURNAL_DIR / f'{iso.year}-W{iso.week:02d}.md'


def week_header(target: dt.date) -> str:
    iso = target.isocalendar()
    monday = target - dt.timedelta(days=iso.weekday - 1)
    sunday = monday + dt.timedelta(days=6)
    return (f'# {iso.year}-W{iso.week:02d} '
            f'({monday.strftime("%m/%d")} - {sunday.strftime("%m/%d")})')


def upsert_entry(target: dt.date) -> str:
    """週ファイルへ骨組みを追記/更新する。戻り値は行った操作"""
    path = require_private_write(week_file(target))
    ensure_dir(path.parent)

    heading = f'## {target.isoformat()} ({WEEKDAY_JA[target.weekday()]})'
    skeleton = render_skeleton(target)

    if not path.exists():
        path.write_text(f'{week_header(target)}\n\n{heading}\n\n{skeleton}\n',
                        encoding='utf-8')
        return 'created'

    text = path.read_text(encoding='utf-8')

    # 見出しは日付だけで探す（曜日表記の揺れに引きずられないため）
    pattern = re.compile(rf'^## {re.escape(target.isoformat())}\b.*$', re.MULTILINE)
    match = pattern.search(text)

    if match is None:
        # 日付順に差し込む。後ろにより新しい日付があればその手前へ
        insert_at = len(text)
        for m in re.finditer(r'^## (\d{4}-\d{2}-\d{2})\b.*$', text, re.MULTILINE):
            if m.group(1) > target.isoformat():
                insert_at = m.start()
                break
        body = f'{heading}\n\n{skeleton}\n\n'
        text = text[:insert_at].rstrip('\n') + '\n\n' + body + text[insert_at:].lstrip('\n')
        path.write_text(text.rstrip('\n') + '\n', encoding='utf-8')
        return 'inserted'

    # エントリの範囲を求める（次の ## まで）
    next_m = re.search(r'^## ', text[match.end():], re.MULTILINE)
    end = match.end() + (next_m.start() if next_m else len(text) - match.end())
    entry = text[match.start():end]

    if START_MARKER not in entry:
        # 人・agent が書いた既存エントリ。機械は触らない
        return 'skipped'

    new_entry = re.sub(
        rf'{re.escape(START_MARKER)}.*?{re.escape(END_MARKER)}',
        lambda _: skeleton, entry, count=1, flags=re.DOTALL)
    if new_entry == entry:
        return 'unchanged'
    path.write_text(text[:match.start()] + new_entry + text[end:], encoding='utf-8')
    return 'updated'


def warn_unwritten(target: dt.date, weeks: int = 3) -> list[str]:
    """散文が書かれていない箇所を警告文のリストで返す（書き込みはしない）

    骨組みは毎日入るので、散文の不在は目視では気づけない。実際 W33-W36 は
    4週ぶん要約が空のまま埋もれた。日ごとの未記入はレビューを毎日回さない
    以上ふつうなので出さず、「レビューが止まっている」ことだけを出す。
    """
    warnings = []

    recent = [target - dt.timedelta(days=n) for n in range(7)]
    files = {week_file(d) for d in recent}
    if not any(REVIEW_MARKER in f.read_text(encoding='utf-8')
               for f in files if f.exists()):
        warnings.append('直近7日に review ブロックが無い（レビューが止まっている）')

    # 完了した週のみ。進行中の当週は未記入が正常
    monday = target - dt.timedelta(days=target.isocalendar().weekday - 1)
    for n in range(1, weeks + 1):
        day = monday - dt.timedelta(weeks=n)
        path = week_file(day)
        if not path.exists():
            continue
        if WEEKLY_MARKER not in path.read_text(encoding='utf-8'):
            warnings.append(f'{path.stem}: Weekly Summary が無い')

    return warnings


def ensure_index_row(target: dt.date) -> str:
    """索引に該当週の行が無ければ追加する。既存の要約は上書きしない"""
    path = require_private_write(paths.INDEX_FILE)
    if not path.exists():
        return 'no-index'
    iso = target.isocalendar()
    name = f'{iso.year}-W{iso.week:02d}'
    text = path.read_text(encoding='utf-8')
    if f'[{name}]' in text:
        return 'exists'

    monday = target - dt.timedelta(days=iso.weekday - 1)
    sunday = monday + dt.timedelta(days=6)
    row = (f'| {monday.strftime("%m/%d")}-{sunday.strftime("%m/%d")} '
           f'| [{name}]({name}.md) | （骨組みのみ・要約未記入） |')

    # 索引は新しい順。常に先頭へ入れると古い週を後から足したとき順序が崩れる
    # （遡り生成で W33 → W34 の順に処理すると W34, W33, W35 と並ぶ）。
    # 自分より古い最初の週行の手前へ入れ、無ければ最後の週行の直後へ置く。
    # 月ファイルの行（YYYY-MM）は W パターンに掛からないので巻き込まない。
    weeks = list(re.finditer(r'^\|[^\n]*\[(\d{4}-W\d{2})\]\([^\n]*\n', text, re.MULTILINE))
    if weeks:
        older = next((m for m in weeks if m.group(1) < name), None)
        at = older.start() if older else weeks[-1].end()
        path.write_text(text[:at] + row + '\n' + text[at:], encoding='utf-8')
        return 'added'

    marker = re.search(r'^\|---\|---\|---\|\s*$', text, re.MULTILINE)
    if marker is None:
        return 'no-table'
    at = marker.end()
    path.write_text(text[:at] + '\n' + row + text[at:], encoding='utf-8')
    return 'added'
