# Grafana（人が見るレポート画面）

vaio で動く Grafana。日次レポート（body / sleep / mind の markdown）に代わる人の画面で、
Claude のセッション無しにスマホから見る。claude.ai の Dashboard 試作（`scripts/dashboard/index.html`）は更新に
セッションが要るので、日次で更新されるこちらが本線。

## 画面

ジャンルごとのフォルダに分ける。JSON は `scripts/ops/grafana/dashboards/<ジャンル>/<uid>.json` に置き、ディレクトリ名がそのまま
Grafana のフォルダになる（provisioning の `foldersFromFilesStructure`）。フォルダはファイルの置き場所で決まるので、画面の UI では移さない。
各画面はタグ `dailybuild` とジャンルのタグ（`health` / `habits` / `money` / `home`）を持ち、上部の「健康 ▾ 習慣 ▾ お金 ▾ 暮らし ▾」のドロップダウン
（ジャンルのタグで引くリンク）で行き来する。リンクは `keepTime: false`（画面ごとに既定の期間が 6時間〜20年と違い、引き継ぐと `goals` の6時間で `mind` 等の時系列が空になる）。画面を足すときはジャンルのディレクトリに置き、タグとリンクを既存の画面と揃える。
ジャンルを足すときは全画面の `links` に1つ足す（ドロップダウンは画面ごとに持つ）。

`habits` は習慣ごとの画面（瞑想・筋トレ・早起きなど）を置く場所で、`health` は体の状態（`body` / `sleep` / `mind`）を見る場所。
2026-11-14 に週の目標を `health` から移し、同じ日に「目標」へ改めた（月次の目標も置く場所にするため）。uid は `goals` のままなので `/d/goals` のリンクは変わらない。
`goals` は毎日見る一覧で、習慣ごとの推移は個別の画面（weekly review で対話しながら見る）に置く。一覧と個別の画面は同じ CSV を読み、
一覧は1行1目標の表1枚（`goals_list.csv`。項目・目標・今週・先週）で、行の項目を押すとその習慣の画面へ飛ぶ。stat を並べると値の数で
文字の大きさが決まり、目標と実績が別のパネルに離れて読めなかった（2026-11-14）。個別の画面は `links` の先頭に「← 目標」を持つ。
Toggl Focus の習慣（クライアント `良い習慣` / `悪い習慣` のプロジェクト）の行は `reports/habits_daily.csv` と `config/private/habits.yaml` から習慣ごとに1行自動で出る
（項目 `<習慣名> (日)`、良い習慣は目標に `target_per_week`、悪い習慣は目標が空。日数は `lib/habits/weekly.py` が数え、`dashboard.py` は並べるだけ。`link` は空）。
プロジェクトを足す・アーカイブするだけで出し入れでき、`dashboard.py` に習慣名を書かない。
早起き・睡眠・筋トレのように時刻や量で判定する目標は、個別の画面を作り `goal_list()` に行を足す（`link` 列に画面の uid）。月次の目標は `period` を `月` にした行で足す。

画面は文章・コメント・パネルの説明では uid で指す。表示名（画面の列）は変わるので、書くのは画面の JSON とこの表だけにする（2026-11-15 に Body/Sleep/Mind を日本語にしたとき、地の文の写しを10箇所追いかけた）。

| uid | フォルダ | 画面 | 中身 | 既定の期間 |
|---|---|---|---|---|
| `goals` | habits | 目標 | 毎日見る一覧。1行1目標の表（目標・今週・先週）と、折りたたんだデータ鮮度 | 週単位の表 |
| `early-rising` | habits | 早起き | 今週の睡眠・入床/離床の達成・負債、夜ごと・週ごとの推移 | 週単位の表 |
| `meditation` | habits | 瞑想 | 1日ごとの時間、週ごとの合計・回数（棒は月曜の位置）、1回ごとの記録（Toggl Focus の「瞑想」、`lib/meditation.py`） | 90日 |
| `time` | habits | 時間 | Toggl のサマリーレポートの初期表示に近い（日ごとのプロジェクト別の積み上げ・プロジェクト別の円と表）。Toggl Focus の全エントリ（睡眠などの自動エントリも含む）を時間範囲で絞って足す（`lib/toggl/summary.py`） | 今週 |
| `longevity` | health | 老化 | 区画別の老化の指標（台帳 `config/longevity.yaml`）。一番上は展開した区画0「年齢と余命」（年齢のカード＝暦年齢・人生の第N週・体内年齢（タニタ）・体力年齢・余命年齢、余命のカード＝生命表の平均余命・到達年・残り週・残り日数、経過の横棒、指標ごとの余命の差、体内年齢と暦年齢の線）。次に `card: true` の指標の今と1年前の表1枚（台帳に `card: true` を足せば行が増える。指標ごとの stat は置かない）。その下に区画1〜8の折りたたみ行に月次の線・検査値の点と表、最後に網羅表（区画0〜9。区画9は測っている指標が無く網羅表だけ）。PAF は satoru の session_log をリポジトリ外から直接読む | 10年 |
| `body` | health | 体 | 体重・除脂肪量・筋肉量・体脂肪率・体水分率・FFMI・サイクリング・タンパク質 | 90日 |
| `strength` | health | 筋トレ | 上に時間範囲で絞った数値カード（トレーニング・時間・ボリューム・セット・部位別セット数）、週ごとの頻度・時間・ボリューム（重量のあるセットだけ）・レップ、部位別セット数（Hevy の6部位）と週目標 | 1年 |
| `sleep` | health | 睡眠 | 睡眠時間・負債・入床/起床・ステージ・効率・入眠潜時/起床後臥床・中途覚醒 | 30日 |
| `assets` | money | 資産（B/S） | 今日時点の資産の内訳・資産の推移（積み上げ）・持ち物の中古相場と買値の差（`lib/assets.py`）。下段に口座別残高の種類別の積み上げ・負債（カード利用残高）・純資産・口座ごとの最新残高（`lib/balances.py`。時系列はパネル単位で90日） | 12年 |
| `consumables` | home | 消耗品 | 一覧。手放していない品目の分類・次に買う頃・尽きる頃・月額・最終購入。分類は見出しで絞り込める。品名をクリックすると詳細へ（台帳は docs/inventory.md） | 表のみ |
| `consumable-detail` | home | 消耗品の詳細 | 1品目の次に買う頃などの数字・1単位あたりの値段（店ごと）・購入履歴・台帳の欄。`?var-item=<key>` で開く（品目を指定しないと最初の品目） | 20年 |
| `mind` | health | 心 | HRV / RHR（ベースライン ±1SD の帯）・呼吸数・SpO2・歩数・朝の主観4指標 | 30日 |

`body` `sleep` `mind` `meditation` は時系列で、期間は右上の時間範囲で変える（`daily.csv` は睡眠・体重の最初の日から、`metrics_daily.csv` は全期間）。
日付だけの CSV を UTC 0時として読むので、`longevity` も含め timezone は `utc`（`browser` にすると日付が9時間ずれて見える）。
期間の終わりは `now+1d` にする。`now` だと当日の行（UTC 0時＝JST 09:00）が JST 09:00 まで範囲の外になり、朝の取得分が見えない。

日次レポートから移さなかったもの（2026-11-10、#255）:

- 心拍ゾーン（Z1〜Z5・Zone2）: 日次レポートでも全日 `-`。Zone2 目標は廃止済み
- カロリー分析（Balance / In / Out / TEF / EAT）: 摂取カロリーの記録が疎で、体重トレンドを kcal に換算しない方針
- 皮膚温Δ・深部体温・血圧: 疎で、日次の判断に使っていない。必要なら `scratch` で足す
- HRV の深睡眠 RMSSD・SpO2 / 呼吸数のベースライン: 判断に使っているのは HRV（日次）と RHR のベースラインだけ
- 睡眠中の心拍分析（Dip 率・最低心拍の時刻）・睡眠サイクル・栄養と睡眠: sleep レポート固有の探索用の節で、日次レビューの判断に使っていない

## データの流れ

```
daily-fetch.sh ─┬ dashboard.py build ─────▶ reports/dashboard/*.csv ─┬▶ nginx(files) ─▶ Infinity ─▶ Grafana
                └ journal_skeleton.py ───▶ reports/metrics_daily.csv ─┘
```

nginx が配るのは次の CSV（`http://files/<name>.csv`）。設定は `scripts/ops/grafana/nginx/default.conf`。

| CSV | 作り手 | 用途 |
|---|---|---|
| `nights` `weeks` `sets` `status` `current` `sets_now` `freshness` `goals_list` | `dashboard.py` | 習慣の画面（目標・早起き）。`sets` `sets_now` は目標の一覧の筋トレの行が読む。`goals_list` は目標の一覧で、習慣ごとの今週・先週の日数（`habits_daily.csv`）も含む |
| `assets` `assets_now` `goods` | `dashboard.py` | お金の画面。MF の資産推移＋持ち物の中古相場（`data/inventory/market.csv`）。相場の無い物・相場の履歴が始まる前は空セル |
| `balances_daily` `balances_now` | `dashboard.py` | お金の画面の口座別残高。`data/mf/balances.csv`（変わった行だけ）を日次に戻した種類別の合計・負債・純資産・欠測の口座数と、口座ごとの最新（gone は出さない）。負債のページの最初の行より前は負債・純資産が空。`balances.csv` が無いうちは見出しだけ（docs/moneyforward.md） |
| `meditation_daily` `meditation_weeks` `meditation_now` | `dashboard.py` | 瞑想の画面（`daily` / `weeks` は時系列で、週は `week_start`）と一覧の瞑想（`now`）。Toggl Focus の「瞑想」だけを読む（Track・Muse・Fitbit はつながない）。記録の無い日・週は0回の行 |
| `meditation_muse` | `dashboard.py` | 瞑想の画面の Muse の回の結果（主観・前夜の睡眠時間（`metrics_daily` の `sleep_hours` を日付で）・TP の入り→終わり・レポートの要約の数字＝前頭 α・IAF・Fmθ・θ/α・RMSSD・呼吸数・RSA振幅・除外率）。satoru の `logs/session_log.csv` を読む（`pipeline_version` のある行だけ）。vaio の satoru は daily-fetch の `satoru` ステップと satoru の session-review が pull する |
| `meditation_eval` | `dashboard.py` | 瞑想の画面のサマタ評価の比較。種類（サマタ・ヴィパッサナー・メッター）ごとの回数と目安・主観と TP の変化の中央値。除外率30%以上の回は変化の値を使わない（`lib/meditation.py` の `ARTIFACT_MAX_PCT`） |
| `strength_weeks` `strength_sets` `strength_muscles` `strength_workouts` | `dashboard.py` | `strength` の画面。部位は Hevy の6部位（`workout.MUSCLE_LABELS`）を目標の有無に関係なく全部出す。Hevy の記録が始まった週から今週まで（記録の無い週は 0）。計算は `lib/analytics/workout.py`（頻度は `weekly_muscle_sets` の `training_days`、時間・ボリューム・レップは `weekly_training_stats`） |
| `longevity_catalog` `longevity_monthly` `longevity_labs` | `dashboard.py` | `longevity` の画面（`lib/longevity.py`、台帳は `config/longevity.yaml`）。体力年齢・推定 VO2peak・息が上がる運動の時間は `lib/analytics/fitness.py`（台帳の `csv: fitness`。Nes 2011 の非運動推定を HUNT3 の年代別平均に照らす。運動頻度は cardio・peak ゾーンだけを数え、fat burn ゾーンの運動は入らない）。catalog は台帳の全指標1行ずつで、未測定（sources が空）は最終日・件数が空セル。monthly は `kind: daily` の指標の月平均を全期間（最初の月から今月）で横持ち、値の無い月は空セル。`calendar_age` はその月の1日時点の満年齢（体内年齢の参照線）。labs は `kind: point` の縦持ちで、同じ source・日・key の重複行は1行 |
| `longevity_now` | `dashboard.py` | `longevity` の区画0のカードと「指標の今と1年前」の表。先頭に section 0 の行（暦年齢 `age`・人生の第何週か `life_week`・平均余命 `life_expectancy`・到達年 `reach_year`・残り週 `weeks_left`・残り日数 `days_left`・経過割合 `life_progress`。到達予定日は直近の誕生日＋生命表の平均余命で、指標で調整した余命は使わない）、続けて台帳で `card: true` の指標1行ずつ、最後に余命年齢 `life_age`（hazard の `combine` が true の指標の HR を掛け合わせた余命と同じ余命を生命表で持つ年齢。`label` に使った指標名。VO2max は安静時心拍と二重に数えるので `combine: false`）。daily は最後の観測日までの30日平均と、同じ窓を365日前へずらした平均（取得が止まった指標も最後の状態を日付つきで出す）。point は最新と前回の検査値 |
| `longevity_lifespan` | `dashboard.py` | `longevity` の余命。1行目は生命表（`config/life_table.csv`、令和6年簡易生命表・男）の暦年齢の平均余命と到達する暦年（`reach_year`）。続けて台帳で `hazard` を持つ指標（`vo2max` `rhr` `bp_systolic`）1行ずつ。`life_diff` は `e(age; HR) − e(age; 1)`、`HR = hr ** ((clamp(値) − ref) / per)`、値は `longevity_now` と同じ定義。**合計行は無い**（指標どうしが相関し、HR を掛けると同じ効果を重ねて数える）。値の無い指標は value / hr / life_diff が空セル。HR は暦年齢以降ずっと一定として扱うので差は大きめに出る。`ref` が仮のものがある（`cite` に明記） |
| `time_daily` | `dashboard.py` | `time` の画面。1行1日1プロジェクトの時間。日をまたぐエントリ（睡眠）は JST の 0時で切ってそれぞれの日に載せる。`date_ms`（日付の UTC 0時）を `${__from}` / `${__to}` と比べて絞り、プロジェクトごとの合計は Grafana の groupBy（sum）。プロジェクト名はデータから出すので、どこにも名前を書かない |
| `daily` | `dashboard.py` | `body` / `sleep` / `mind` の画面。`metrics_daily.csv` に無い計算（FFMI・ステージ・負債・ベースライン帯・運動・タンパク質）を睡眠（2015-04〜）・体重（2012-02〜）の早い方の最初の日から。体組成は `lib/analytics/body_composition.py` の窓口から読むので、`weight` は全期間（HealthPlanet → Google Health）、体脂肪率・FFMI などは HealthPlanet の日（2020-01〜）だけ |
| `metrics_daily` | `journal_skeleton.py` | 日次の全指標（列は [derived-data.md](derived-data.md)）。対話で足すパネルの材料 |

`reports/` の他のファイル（journal の md など）は mount はされるが配らない（nginx の `alias` で1本だけ出す）。
`events.jsonl` は配らない。Infinity は JSON Lines を読む parser を持たず、確かめられていない（2026-11-10）。

- 計算は **`src/lib/analytics/`**（Markdown のレポートと同じ層。例: FFMI は `body.py`、早起きの判定・週の目安は `sleep/nightly.py`）。`scripts/dashboard.py` は lib の結果を Grafana 用の CSV に並べるだけで、新しい計算をここに書かない（`metrics_daily.csv` は `journal_skeleton.py`）。Grafana では判定も、何で割るかの定義が要る集計（平均・割合）もしない。例外は時間範囲で絞った行を数える・足す（count / sum）ことだけで、範囲は画面で自由に選ぶので前もって計算できない（`strength` の数値カード・`time` の画面。行は1行1件の事実にし、`${__from}` / `${__to}`（ミリ秒）と比べる列を持たせる）。
  claude.ai 版（同じスクリプトの JSON）と同じ数字になる
- `dashboard.py` の CSV（上の表）は毎日**全上書き**で、
  `data/` には置かない。欠測は0でなく空セル
- `current.csv` は「今週」の1行（先週の値は `prev_` 接頭辞、`gap_h = total_h - goal_h`）。
  Grafana の filter 式で今週を選ばせると判定がダッシュボード側に入るので、今週・先週の選択は dashboard.py がやる
- 目標値は `config/targets.yaml`（`bed_time` / `rise_time` / `sleep_debt_h`）と
  `config/exercise_muscles.yaml` の `weekly_sets`。ダッシュボード JSON に目標を直書きしない（`status.csv` を参照）。
  例外は夜ごとの睡眠時間の 7h の参照線だけ（`status.csv` の `sleep_per_night_h` と同じ値）

## 起動・更新（vaio）

```bash
cd ~/repo/dailybuild/scripts/ops/grafana
cp .env.example .env   # GF_SECURITY_ADMIN_PASSWORD と GRAFANA_BIND（tailnet の IP）を編集
docker compose up -d
docker compose pull && docker compose up -d   # イメージ更新
```

- アクセスは tailnet の `http://<vaio の tailnet IP>:3000`。匿名閲覧は無効。nginx（`files`）はホストのポートを開けない
- bind mount は `DAILYBUILD_PRIVATE`（既定 `~/repo/dailybuild-private`）の `reports/dashboard` と `reports` を直接指す
  （`reports` の symlink を docker に解決させない）
- 取得系の merge 後は vaio のコードが自動更新されないので ssh で pull する

## ダッシュボードの編集

**画面での編集を正本にする**（provisioning は `allowUiUpdates: true`）。画面で足したパネルは、agent が
HTTP API で取り出して `dashboards/<ジャンル>/<uid>.json` に書き戻して commit する:

```bash
curl -s -u admin:$GF_SECURITY_ADMIN_PASSWORD http://<host>:3000/api/dashboards/uid/<uid> \
  | jq '.dashboard | del(.id, .version)' > scripts/ops/grafana/dashboards/<ジャンル>/<uid>.json
```

## 対話で足すパネル（scratch）

「この期間だけこれを見たい」は、正本の画面に足さず `scratch` ダッシュボード（uid `scratch`）に置く。

- agent が HTTP API（`POST /api/dashboards/db`）で直接書く。**commit しない**（`dashboards/` に置かない）
- 材料は主に `metrics_daily.csv` の列。Grafana では列を選ぶだけで、集計・判定は書かない（下の「パネル・指標を足す」と同じ規約）
- 期間は Grafana の時間範囲（URL の `from` / `to`）で指定し、パネルに日付を直書きしない
- 要らなくなったら `DELETE /api/dashboards/uid/scratch` で消す。残したいパネルは正本のダッシュボードへ移し、上の手順で JSON を取り出して commit する

## 表示規約

- 欠測は空白（null）。0に潰さない
- 今日（当日の行）は途中。週の平均・合計の比較には使わない
- 良し悪しのスコアや色分けは付けない。目標は列か線で示す

## パネル・指標を足す

1. 計算を `src/lib/dashboard/` の画面のモジュール（目標は `goals.py`、日次表は `daily.py`、その他の画面は `screens.py`）に足し、`columns.py` の `COLUMNS` に列を足す（CSV に出る）。新しい画面の表は `scripts/dashboard.py` の `GROUPS`（対応表）に1グループ足す（サブコマンドを増やさない。`build --only <グループ>` で作り直せる）
2. Grafana では Infinity の query で列を選ぶだけにする。集計・今週の選択・達成判定を Grafana に書かない
3. Infinity の query は `type: csv` / `source: url` / `parser: backend` / `format: table` /
   `url: http://files/<name>.csv`、列は `selector` / `text` / `type` を明示する
4. query には `url_options: {method: GET}` を必ず入れる。無いと画面側の Infinity が
   `Cannot read properties of undefined (reading 'method')` で落ち、全パネルが空になる。
   `/api/ds/query` に直接投げると通るので API だけの確認では見つからない（2026-11-07）。
   確認は `scripts/ops/grafana/shot.py <uid>...`（headless Chromium。パネルごとのテキストとエラーを stdout に出し、
   スマホ幅・PC 幅の画像を `tmp/grafana/` に書く。値はテキストで見て、画像は見た目を変えたときだけ開く）
5. `filterExpression` は `selector` ではなく列の `text` 名で評価する。絞る列も `columns` に入れる。空欄は `== ""` で引ける（`== null` は全行落ちる）
6. 時系列パネルは `date` 列を `type: timestamp`・`timestampFormat: 2006-01-02` で読み、ダッシュボードの timezone を `utc` にする
7. 一覧→詳細は、一覧の表の列に data link（`/d/<詳細の uid>?var-item=${__data.fields.key}`）を付け、詳細は変数で絞る。key 列は override の `custom.hidden` で隠す。変数の表示名と値を分けるには Infinity の列の `text` を `__text` / `__value` にする（`consumables` → `consumable-detail`）
