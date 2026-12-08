"""
config/longevity.yaml（老化の指標の台帳）の読み込みと、Grafana の longevity 画面用の表の計算

台帳は「どの CSV のどの列が、どの指標か」だけを持つ。sources が空の指標は未測定で、
網羅表に空欄の行として出す（測り始めたら source を足すだけで埋まる）。
検証は measurements_registry と同じく読み込み時に全件行い、1件でも壊れていれば RegistryError。
台帳の column / date_column / where の列が CSV に無いときも例外にする（typo が黙って未測定に見えるのを防ぐ）。

source の任意項目:
- where: 列名 → 値。すべての列が値と等しい行だけを使う（右目と左目・縦持ちの項目名）。比較は文字列
- scale: 値に掛ける数（CSV ごとの単位の違いをそろえる）
- optional: true のとき CSV ファイルが無ければ観測なしとして読み飛ばす（フォームを作った直後など、
  最初の回答が CSV になる前の source 用。列の typo は optional でも例外。既定は false で、
  CSV が無いのは取得の故障なので落とす）
適用の順は where → 数値化 → scale → point の同日重複の除去。where より先に重複を落とすと、
同じ日の右目と左目が1行に潰れる。
csv が $ で始まるときは設定（.env など）の値をパスとして読む（$SATORU_SESSION_LOG。resolve 側で扱う）。
csv が LOADERS のキー（body_composition）のときは CSV でなく lib の窓口が組み立てた表を読む。

指標の任意項目 hazard（ref / per / hr / cite、任意で clamp）は余命の差の計算用（build_lifespan）。
生命表は config/life_table.csv（age,qx。先頭の # 行は出典のコメント）。
"""

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import yaml

from lib.analytics.body_composition import read_body_composition
from lib.analytics.fitness import read_fitness
from lib.forms_registry import RegistryError
from lib import meditation
from lib.meditation import ARTIFACT_MAX_PCT

LONGEVITY_YAML = Path(__file__).resolve().parents[2] / 'config' / 'longevity.yaml'
LIFE_TABLE_CSV = Path(__file__).resolve().parents[2] / 'config' / 'life_table.csv'

CATALOG_COLUMNS = ['section', 'key', 'name', 'unit', 'last_date', 'count']
LABS_COLUMNS = ['date', 'key', 'name', 'value', 'unit', 'source']
# 上に並べるカード。value / prev_value は daily なら30日平均とその1年前、point なら最新と前回の検査
NOW_COLUMNS = ['section', 'key', 'name', 'unit', 'value', 'date', 'prev_value', 'prev_date', 'basis',
               'label', 'prev_label']  # label はカードの見出し（短い日付つき）
NOW_WINDOW_DAYS = 30
# 余命の表。先頭行は生命表の平均余命（reach_year = 今年 + 余命）、続けて hazard を持つ指標1行ずつ。合計行は無い
LIFESPAN_COLUMNS = ['key', 'name', 'unit', 'value', 'date', 'ref', 'clamped', 'hr', 'life_diff',
                    'reach_year', 'cite']

KINDS = ('daily', 'point')
METRIC_FIELDS = ('key', 'name', 'section', 'unit', 'sources')
METRIC_OPTIONAL = ('card', 'hazard')
HAZARD_FIELDS = ('ref', 'per', 'hr', 'cite')
HAZARD_OPTIONAL = ('clamp', 'combine')
SOURCE_FIELDS = ('csv', 'column', 'date_column', 'kind')
SOURCE_OPTIONAL = ('where', 'scale', 'optional')

# 台帳の csv に書く satoru の session_log の参照（パスは設定 SATORU_SESSION_LOG が持つ）
SATORU_SESSION_LOG = '$' + meditation.SATORU_SESSION_LOG


def _drop_artifact_sessions(df: pd.DataFrame) -> pd.DataFrame:
    """瞑想の画面と同じ基準で、除外率が ARTIFACT_MAX_PCT 以上（または不明）の回を落とす"""
    pct = pd.to_numeric(df['artifact_reject_pct'], errors='coerce')
    return df[pct < ARTIFACT_MAX_PCT]


# CSV ごとの前処理
PREPROCESS: dict[str, Callable[[pd.DataFrame], pd.DataFrame]] = {
    SATORU_SESSION_LOG: _drop_artifact_sessions,
}

# 台帳の csv に書ける、CSV でない表。値は resolve を受け取って DataFrame を返す。
# 体組成は経路のつなぎ方（体重は全期間・体脂肪率などは HealthPlanet だけ）と ffmi などの計算列を窓口が持つ
LOADERS: dict[str, Callable[[Callable[[str], Path]], pd.DataFrame]] = {
    'body_composition': read_body_composition,
    'fitness': read_fitness,
}


@dataclass(frozen=True)
class Source:
    csv: str
    column: str
    date_column: str
    kind: str
    where: tuple[tuple[str, str], ...] = ()
    scale: float | None = None
    optional: bool = False


@dataclass(frozen=True)
class Hazard:
    ref: float
    per: float
    hr: float
    cite: str
    clamp: tuple[float | None, float | None] = (None, None)
    combine: bool = True


@dataclass(frozen=True)
class Metric:
    key: str
    name: str
    section: int
    unit: str
    sources: tuple[Source, ...]
    card: bool = False
    hazard: Hazard | None = None


@dataclass(frozen=True)
class Observation:
    date: dt.date
    value: float
    kind: str
    source: str  # csv のファイル名（拡張子なし）


def _check_fields(where, entry, required, optional=()):
    missing = [f for f in required if f not in entry]
    if missing:
        raise RegistryError(f"{where}: 必須項目が無い: {', '.join(missing)}")
    unknown = set(entry) - set(required) - set(optional)
    if unknown:
        raise RegistryError(f"{where}: 未知の項目: {', '.join(sorted(unknown))}")


def _parse_source(entry, where) -> Source:
    if not isinstance(entry, dict):
        raise RegistryError(f'{where}: マッピングではない')
    _check_fields(where, entry, SOURCE_FIELDS, SOURCE_OPTIONAL)
    for field in SOURCE_FIELDS:
        if not isinstance(entry[field], str) or not entry[field]:
            raise RegistryError(f'{where}: {field} は空でない文字列')
    if entry['kind'] not in KINDS:
        raise RegistryError(f"{where}: kind は {' / '.join(KINDS)} のどちらか: {entry['kind']!r}")
    cond = entry.get('where', {})
    if 'where' in entry and (not isinstance(cond, dict) or not cond
            or not all(isinstance(k, str) and k and isinstance(v, str) for k, v in cond.items())):
        raise RegistryError(f'{where}: where は列名（文字列）から値（文字列）へのマッピング: {cond!r}')
    scale = entry.get('scale')
    if scale is not None and (isinstance(scale, bool) or not isinstance(scale, int | float)):
        raise RegistryError(f'{where}: scale は数値: {scale!r}')
    optional = entry.get('optional', False)
    if not isinstance(optional, bool):
        raise RegistryError(f'{where}: optional は true / false: {optional!r}')
    return Source(**{f: entry[f] for f in SOURCE_FIELDS}, where=tuple(cond.items()),
                  scale=None if scale is None else float(scale), optional=optional)


def _is_number(v) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool)


def _parse_hazard(entry, where) -> Hazard:
    if not isinstance(entry, dict):
        raise RegistryError(f'{where}: マッピングではない')
    _check_fields(where, entry, HAZARD_FIELDS, HAZARD_OPTIONAL)
    for field in ('ref', 'per', 'hr'):
        if not _is_number(entry[field]):
            raise RegistryError(f'{where}: {field} は数値: {entry[field]!r}')
    if entry['per'] == 0 or entry['hr'] <= 0:
        raise RegistryError(f'{where}: per は0以外、hr は正の数')
    if not isinstance(entry['cite'], str) or not entry['cite']:
        raise RegistryError(f'{where}: cite は空でない文字列')
    clamp = entry.get('clamp', [None, None])
    if (not isinstance(clamp, list) or len(clamp) != 2
            or not all(c is None or _is_number(c) for c in clamp)):
        raise RegistryError(f'{where}: clamp は [下限, 上限]（null 可）: {clamp!r}')
    combine = entry.get('combine', True)
    if not isinstance(combine, bool):
        raise RegistryError(f'{where}: combine は true / false: {combine!r}')
    return Hazard(ref=entry['ref'], per=entry['per'], hr=entry['hr'], cite=entry['cite'],
                  clamp=(clamp[0], clamp[1]), combine=combine)


def _parse(entry, index) -> Metric:
    where = f'metrics[{index}]'
    if not isinstance(entry, dict):
        raise RegistryError(f'{where}: マッピングではない')
    where = f"metrics[{index}]（{entry.get('key', '?')}）"
    _check_fields(where, entry, METRIC_FIELDS, METRIC_OPTIONAL)
    if not isinstance(entry.get('card', False), bool):
        raise RegistryError(f"{where}: card は true / false: {entry['card']!r}")
    for field in ('key', 'name'):
        if not isinstance(entry[field], str) or not entry[field]:
            raise RegistryError(f'{where}: {field} は空でない文字列')
    if not isinstance(entry['unit'], str):
        raise RegistryError(f'{where}: unit は文字列（無ければ空文字）')
    section = entry['section']
    if isinstance(section, bool) or not isinstance(section, int) or not 0 <= section <= 9:
        raise RegistryError(f'{where}: section は0〜9の整数: {section!r}')
    sources = entry['sources']
    if not isinstance(sources, list):
        raise RegistryError(f'{where}: sources はリスト（未測定は空リスト）')
    parsed = tuple(_parse_source(s, f'{where}.sources[{i}]') for i, s in enumerate(sources))
    hazard = _parse_hazard(entry['hazard'], f'{where}.hazard') if 'hazard' in entry else None
    return Metric(key=entry['key'], name=entry['name'], section=section,
                  unit=entry['unit'], sources=parsed, card=entry.get('card', False), hazard=hazard)


def load_registry(path: Path = LONGEVITY_YAML) -> list[Metric]:
    """台帳を yaml の順に返す。壊れたエントリがあれば RegistryError"""
    with Path(path).open(encoding='utf-8') as f:
        data = yaml.safe_load(f) or {}
    entries = data.get('metrics') if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise RegistryError(f'{path}: metrics のリストが無い')
    items = [_parse(e, i) for i, e in enumerate(entries)]
    seen = set()
    for item in items:
        if item.key in seen:
            raise RegistryError(f'key が重複している: {item.key}')
        seen.add(item.key)
    return items


def read_observations(metrics: list[Metric],
                      resolve: Callable[[str], Path]) -> dict[str, list[Observation]]:
    """指標ごとの観測値（key → Observation のリスト）。CSV は重複なく1回だけ読む

    resolve は台帳の相対パスを実パスにする（dashboard.py は require_private_path を渡す）。
    point の source は同じ日の行が重複していても1行にする（先の行を残す）。重複の除去は
    where で行を絞った後に行う。
    """
    frames: dict[str, pd.DataFrame] = {}
    result: dict[str, list[Observation]] = {}
    for m in metrics:
        obs: list[Observation] = []
        for src in m.sources:
            if src.csv in LOADERS:
                if src.csv not in frames:
                    frames[src.csv] = LOADERS[src.csv](resolve)
            elif src.csv not in frames:
                path = resolve(src.csv)
                if src.optional and not path.exists():
                    continue
                df = pd.read_csv(path)
                if src.csv in PREPROCESS:
                    df = PREPROCESS[src.csv](df)
                frames[src.csv] = df
            df = frames[src.csv]
            for col in (src.column, src.date_column, *(c for c, _ in src.where)):
                if col not in df.columns:
                    raise RegistryError(
                        f'{m.key}: {src.csv} に列 {col!r} が無い（台帳の typo か CSV の見出し変更）')
            for col, val in src.where:
                df = df[df[col].astype(str) == val]
            value = pd.to_numeric(df[src.column], errors='coerce')
            if src.scale is not None:
                value = value * src.scale
            part = pd.DataFrame({
                'date': pd.to_datetime(df[src.date_column], errors='coerce').dt.date,
                'value': value,
            }).dropna()
            if src.kind == 'point':
                part = part.drop_duplicates('date')
            stem = Path(src.csv).stem
            obs += [Observation(d, float(v), src.kind, stem)
                    for d, v in zip(part['date'], part['value'])]
        result[m.key] = obs
    return result


def monthly_keys(metrics: list[Metric]) -> list[str]:
    """月次の表に列を持つ指標（daily の source が1つ以上）"""
    return [m.key for m in metrics if any(s.kind == 'daily' for s in m.sources)]


def build_catalog(metrics: list[Metric], observations: dict[str, list[Observation]]) -> list[dict]:
    """網羅表。未測定・観測値なしの指標は last_date / count が None（空セル）"""
    rows = []
    for m in sorted(metrics, key=lambda m: m.section):  # sorted は安定なので区画内は台帳の順
        obs = observations.get(m.key, [])
        rows.append({
            'section': m.section, 'key': m.key, 'name': m.name, 'unit': m.unit,
            'last_date': max(o.date for o in obs).isoformat() if obs else None,
            'count': len(obs) if obs else None,
        })
    return rows


def _full_age(birth: dt.date, day: dt.date) -> int:
    return day.year - birth.year - ((day.month, day.day) < (birth.month, birth.day))


def build_monthly(metrics: list[Metric], observations: dict[str, list[Observation]],
                  today: dt.date, birth: dt.date | None = None) -> list[dict]:
    """daily の観測値の月平均を横持ちで。値の無い月は None（0にしない）

    calendar_age はその月の1日時点の満年齢（体内年齢のグラフの参照線）。birth が無ければ空
    """
    keys = monthly_keys(metrics)
    values: dict[tuple[str, dt.date], list[float]] = {}
    for key in keys:
        for o in observations.get(key, []):
            if o.kind == 'daily':
                values.setdefault((key, o.date.replace(day=1)), []).append(o.value)
    if not values:
        return []
    month = min(m for _, m in values)
    last = today.replace(day=1)
    rows = []
    while month <= last:
        row = {'month': month.isoformat(), 'calendar_age': _full_age(birth, month) if birth else None}
        for key in keys:
            vals = values.get((key, month))
            row[key] = round(sum(vals) / len(vals), 2) if vals else None
        rows.append(row)
        month = (month.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    return rows


def build_labs(metrics: list[Metric], observations: dict[str, list[Observation]]) -> list[dict]:
    """point の観測値を縦持ちで。同じ (source, date, key) は1行"""
    rows, seen = [], set()
    for order, m in enumerate(sorted(metrics, key=lambda m: m.section)):
        for o in observations.get(m.key, []):
            if o.kind != 'point' or (o.source, o.date, m.key) in seen:
                continue
            seen.add((o.source, o.date, m.key))
            rows.append((o.date, order, {'date': o.date.isoformat(), 'key': m.key, 'name': m.name,
                                         'value': o.value, 'unit': m.unit, 'source': o.source}))
    rows.sort(key=lambda r: (r[0], r[1]))
    return [r[2] for r in rows]


def _ymd(d: dt.date) -> str:
    return f'{d.year}/{d.month}/{d.day}'


def _mean(vals: list[float]) -> float | None:
    return round(sum(vals) / len(vals), 2) if vals else None


def build_now(metrics: list[Metric], observations: dict[str, list[Observation]],
              age: int | None = None, today: dt.date | None = None,
              birth: dt.date | None = None) -> list[dict]:
    """card: true の指標の今と比べる値。先頭に暦年齢（age が渡されたとき）と、人生の週（birth が渡されたとき）

    daily の観測がある指標は、最後の観測日までの30日平均と、同じ窓を365日前へずらした平均。
    窓の終わりを今日ではなく最後の観測日にするのは、取得が止まった指標（VO2max）も
    最後の状態を日付つきで出すため。daily が無ければ point の最新と、その前の検査日の値。
    """
    rows = []
    if age is not None:
        rows.append({'section': 0, 'key': 'age', 'name': '暦年齢', 'unit': '歳', 'value': age,
                     'date': today.isoformat() if today else None, 'prev_value': None,
                     'prev_date': None, 'basis': '暦', 'label': '暦年齢', 'prev_label': None})
    if birth is not None and today is not None:
        rows += life_week_rows(birth, today)
    for m in sorted(metrics, key=lambda m: m.section):
        if not m.card:
            continue
        row = {c: None for c in NOW_COLUMNS}
        row.update(section=m.section, key=m.key, name=m.name, unit=m.unit)
        row.update(_current_value(observations.get(m.key, [])))
        rows.append(row)
    if age is not None and today is not None and any(m.hazard for m in metrics):
        rows.append(life_age_row(metrics, observations, age, today))
    return rows


def _current_value(obs: list[Observation]) -> dict:
    """指標の「今の値」。build_now の value / date / prev_* / basis / label を dict で返す（観測なしは空 dict）"""
    span = dt.timedelta(days=NOW_WINDOW_DAYS - 1)
    daily = [o for o in obs if o.kind == 'daily']
    if daily:
        end = max(o.date for o in daily)
        prev_end = end - dt.timedelta(days=365)
        return dict(
            value=_mean([o.value for o in daily if end - span <= o.date <= end]),
            date=end.isoformat(),
            prev_value=_mean([o.value for o in daily if prev_end - span <= o.date <= prev_end]),
            prev_date=prev_end.isoformat(), basis=f'{NOW_WINDOW_DAYS}日平均',
            label=f'直近 〜{end.month}/{end.day}', prev_label='1年前')
    if obs:
        by_date: dict[dt.date, float] = {}
        for o in sorted(obs, key=lambda o: o.date):
            by_date.setdefault(o.date, o.value)  # 同じ日に複数の source があれば先の値
        dates = sorted(by_date)
        out = dict(value=by_date[dates[-1]], date=dates[-1].isoformat(), basis='検査',
                   label=_ymd(dates[-1]))
        if len(dates) > 1:
            out.update(prev_value=by_date[dates[-2]], prev_date=dates[-2].isoformat(),
                       prev_label=f'前回 {_ymd(dates[-2])}')
        return out
    return {}


def load_life_table(path: Path = LIFE_TABLE_CSV) -> dict[int, float]:
    """生命表（age → qx）。# で始まる行は出典のコメント"""
    df = pd.read_csv(path, comment='#')
    return {int(a): float(q) for a, q in zip(df['age'], df['qx'])}


def life_expectancy(age: int, hr: float = 1.0, table: dict[int, float] | None = None) -> float:
    """age 歳の平均余命（年）。各年の死亡率 q を q' = 1 - (1 - q) ** hr に直す（比例ハザード）

    生存人年は年央近似（l × (1 - q'/2)）。最終年齢は q = 1。
    """
    table = load_life_table() if table is None else table
    last = max(table)
    surv, total = 1.0, 0.0
    for a in range(age, last + 1):
        q = table[a] if a < last else 1.0
        q = 1 - (1 - q) ** hr
        total += surv * (1 - q / 2)
        surv *= 1 - q
    return total


def _birthday(birth: dt.date, year: int) -> dt.date:
    try:
        return birth.replace(year=year)
    except ValueError:  # 2/29 生まれは平年の 3/1
        return dt.date(year, 3, 1)


def life_week_rows(birth: dt.date, today: dt.date, table: dict[int, float] | None = None) -> list[dict]:
    """longevity_now の区画0の行: 人生の第何週か・残り週・残り日数・経過割合

    到達予定日 = 直近の誕生日 + 平均余命（生命表の土台。指標で調整した余命は使わない）。
    割合の割り算はここで持つ（Grafana で割らない）
    """
    age = _full_age(birth, today)
    e = life_expectancy(age, 1.0, table)
    end = _birthday(birth, birth.year + age) + dt.timedelta(days=round(e * 365.25))
    left = (end - today).days
    values = [('life_week', '人生の週', '週', (today - birth).days // 7 + 1, '第N週'),
              ('life_expectancy', '平均余命', '年', round(e, 1), '生命表'),
              ('reach_year', '到達年', '年', end.year, f'{end.year}/{end.month}/{end.day}'),
              ('weeks_left', '残り週', '週', left // 7, f'{end.year}/{end.month}/{end.day} まで'),
              ('days_left', '残り日数', '日', left, f'{end.year}/{end.month}/{end.day} まで'),
              ('life_progress', '経過割合', '%', round((today - birth).days / (end - birth).days * 100, 1),
               '生命表の平均余命まで')]
    return [{**{c: None for c in NOW_COLUMNS}, 'section': 0, 'key': k, 'name': n, 'unit': u, 'value': v,
             'date': today.isoformat(), 'basis': '生命表', 'label': lab}
            for k, n, u, v, lab in values]


def _clamp(value: float, lo: float | None, hi: float | None) -> float:
    if lo is not None:
        value = max(value, lo)
    if hi is not None:
        value = min(value, hi)
    return value


def _hazard_hr(hz: Hazard, value: float) -> tuple[float, float]:
    """(打ち切り後の値, HR)"""
    clamped = _clamp(value, *hz.clamp)
    return clamped, hz.hr ** ((clamped - hz.ref) / hz.per)


def equivalent_age(e: float, table: dict[int, float]) -> float | None:
    """生命表で平均余命が e になる年齢（1歳刻みを線形補間）。表の範囲外は None"""
    ages = sorted(table)
    prev = life_expectancy(ages[0], 1.0, table)
    for a in ages[1:]:
        cur = life_expectancy(a, 1.0, table)
        if cur <= e <= prev:
            return a - 1 + (prev - e) / (prev - cur)
        prev = cur
    return None


def life_age_row(metrics: list[Metric], observations: dict[str, list[Observation]],
                 age: int, today: dt.date, table: dict[int, float] | None = None) -> dict:
    """余命年齢: hazard の combine が true の指標の HR を掛け合わせた余命と、同じ余命を生命表で持つ年齢

    combine: false の指標（相関して二重に数えるもの）は入れない。値の無い指標は掛けない（HR 1 扱いにせず名前から外す）
    """
    table = load_life_table() if table is None else table
    hr, used = 1.0, []
    for m in sorted(metrics, key=lambda m: m.section):
        if m.hazard is None or not m.hazard.combine:
            continue
        value = _current_value(observations.get(m.key, [])).get('value')
        if value is None:
            continue
        hr *= _hazard_hr(m.hazard, value)[1]
        used.append(m.name)
    row = {**{c: None for c in NOW_COLUMNS}, 'section': 0, 'key': 'life_age', 'name': '余命年齢', 'unit': '歳',
           'date': today.isoformat(), 'basis': '生命表', 'label': '・'.join(used)}
    if used:
        eq = equivalent_age(life_expectancy(age, hr, table), table)
        row['value'] = round(eq, 1) if eq is not None else None
    return row


def build_lifespan(metrics: list[Metric], observations: dict[str, list[Observation]],
                   age: int | None, today: dt.date) -> list[dict]:
    """生命表の平均余命と、hazard を持つ指標ごとの余命の差。合計行は作らない（指標どうしが相関する）

    余命の差 = e(age; HR) - e(age; 1)、HR = hr ** ((clamp(value) - ref) / per)。
    値の無い指標は value / hr / life_diff が None（0 にしない）。age が無ければ空。
    """
    if age is None:
        return []
    table = load_life_table()
    base = life_expectancy(age, 1.0, table)
    rows = [{**{c: None for c in LIFESPAN_COLUMNS}, 'key': 'life_expectancy',
             'name': '平均余命（生命表）', 'unit': '年', 'value': round(base, 2),
             'date': today.isoformat(), 'reach_year': int(round(today.year + base))}]
    for m in sorted(metrics, key=lambda m: m.section):
        hz = m.hazard
        if hz is None:
            continue
        row = {c: None for c in LIFESPAN_COLUMNS}
        row.update(key=m.key, name=m.name, unit=m.unit, ref=hz.ref, cite=hz.cite)
        cur = _current_value(observations.get(m.key, []))
        value = cur.get('value')
        if value is not None:
            clamped, hr = _hazard_hr(hz, value)
            row.update(value=value, date=cur['date'], clamped=round(clamped, 2), hr=round(hr, 3),
                       life_diff=round(life_expectancy(age, hr, table) - base, 2))
        rows.append(row)
    return rows
