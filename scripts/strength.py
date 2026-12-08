"""筋トレの週次レビューの材料: 体組成の月平均・胸の種目のセット記録・胸囲とウエスト。

gtd の reviewing-strength スキルが読む。
uv run scripts/strength.py [--weeks 6] [--months 6]
"""
import argparse
import sys
import unicodedata
from pathlib import Path

import pandas as pd
import yaml

DB = Path(__file__).parent.parent
DATA = DB / "data"
sys.path.insert(0, str(DB / "src"))
from lib.analytics.body_composition import load_body_composition  # noqa: E402


def norm(s):
    return " ".join(unicodedata.normalize("NFKC", s).split())


def body_monthly(months):
    d = load_body_composition(DB)
    d = d[d.date >= pd.Timestamp.today().normalize() - pd.DateOffset(months=months)]
    g = d.groupby(d.date.dt.to_period("M")).agg(
        測定日数=("weight", "count"), 体重=("weight", "mean"), 体脂肪率=("body_fat_rate", "mean"),
        除脂肪量=("lbm", "mean"), FFMI=("ffmi", "mean"), 体水分率=("body_water_rate", "mean"))
    print("## 体組成の月平均\n")
    print(g.round(2).to_markdown())


def chest_sets(weeks):
    cfg = yaml.safe_load(open(DB / "config/exercise_muscles.yaml"))["exercises"]
    chest = {norm(k) for k, v in cfg.items() if v["muscle"] == "chest"}
    w = pd.read_csv(DATA / "hevy/workouts.csv")
    # start_time は "1 12月 2026, 19:29"（日 月 年）。ISO で grep すると何も当たらない
    w["dt"] = pd.to_datetime(w.start_time.str.replace("月", "", regex=False), format="%d %m %Y, %H:%M")
    w = w[(w.dt >= pd.Timestamp.today().normalize() - pd.Timedelta(weeks=weeks)) & w.exercise_title.map(norm).isin(chest)]
    w = w[w.set_type != "warmup"].sort_values(["dt", "set_index"])
    print(f"\n## 胸の種目のセット（直近{weeks}週、warmup 除く）\n")
    out = w.assign(日時=w.dt.dt.strftime("%m-%d %a %H:%M"), 週=w.dt.dt.strftime("W%V"))[
        ["週", "日時", "exercise_title", "weight_kg", "reps", "rpe"]]
    print(out.to_markdown(index=False))
    print(f"\n最終 export: {w.dt.max() if len(w) else 'なし'}（workouts.csv の更新 {pd.Timestamp((DATA / 'hevy/workouts.csv').stat().st_mtime, unit='s', tz='Asia/Tokyo'):%m-%d %H:%M}）")


def girth():
    rows = []
    m = pd.read_csv(DATA / "hevy/measurements.csv")
    for col, name in [("chest_cm", "胸囲"), ("waist_cm", "ウエスト")]:
        for _, r in m[m[col].notna()].iterrows():
            rows.append((r.date, name, r[col], "Hevy"))
    b = pd.read_csv(DATA / "body_sizes.csv")
    for _, r in b[b.measure.isin(["胸囲", "ウエスト"])].iterrows():
        rows.append((r.date, r.measure, r.value, "body_sizes.csv"))
    f = DATA / "girth.csv"
    if f.exists():
        g = pd.read_csv(f)
        for col, name in [("chest_cm", "胸囲"), ("waist_cm", "ウエスト")]:
            for _, r in g[g[col].notna()].iterrows():
                rows.append((r.date, name, r[col], "フォーム"))
    print("\n## 胸囲・ウエスト（全期間）\n")
    if not rows:
        print("記録なし")
        return
    df = pd.DataFrame(rows, columns=["日付", "部位", "cm", "出典"]).sort_values("日付")
    print(df.to_markdown(index=False))
    # 1回の値はメジャーのずれに埋もれるので、最新の測定から4週の平均で見る
    df["日付"] = pd.to_datetime(df["日付"])
    print()
    for name, d in df.groupby("部位"):
        last = d[d["日付"] > d["日付"].max() - pd.Timedelta(days=28)]
        print(f"- {name} 4週平均: {last.cm.mean():.1f}cm（{len(last)}回、最新 {d['日付'].max():%m-%d}）")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--weeks", type=int, default=6)
    ap.add_argument("--months", type=int, default=6)
    a = ap.parse_args()
    body_monthly(a.months)
    chest_sets(a.weeks)
    girth()
