# 気分記録・排便記録・PHQ-9・日次記録（Google Forms）

## フォームの追加・廃止の手順

どのフォームがあり、生きているか（登録）は `config/forms.yaml`（レジストリ）が持つ。
日次 fetch（`daily-fetch.sh`）・STATE.md の鮮度表と最終記録・`forms.py show --review` はここから列挙する。
フォーム固有の読み方（解釈。STATE.md の継続日数・主観スコア・レポートへの組み込み）はコードに残す。
以前はフォーム1つの廃止で6ファイルを直しており、直し漏れは例外を出さずに残った
（入力をやめたフォームの「陽性感情なし」の継続日数が毎日伸び続けた）。

- **追加**: 下の「新しいフォームの追加手順」。def yaml とレジストリの1エントリで始める（fetch・鮮度表・
  必要なら `review`）。固有の解釈は、数週間入力が続き、読み手のレビューが決まってから足す。
  2週間で止まるフォームに解釈を書くと、消し忘れが残る
- **廃止**: `status: deprecated` の1行変更。fetch だけ続け（入力されたら CSV に入る）、
  鮮度表・最終記録・レビューからは消える。そのフォームを読む解釈のコードがあれば合わせて外す
- **fetch も止める**: エントリごと消す（`retired` のような状態は作らない）
- `stale_after_days: null` は鮮度表に出さない（日次記録（夜）は入力されているが、鮮度表には元から無い）
- エントリの壊れ（必須項目の欠落・未知の `status` / `cadence`・CSV パスの重複）は読み込み時に例外になる。
  日次 fetch ではそれが「フォームのレジストリ」の失敗として1つ出る
- `config/forms.yaml` は public。PHQ-9 の設問文は書かない

### 新しいフォームの追加手順

手入力ログは短命なので（気分記録・protein 記録・BATD-R の帳票）、フォームごとにスクリプト・store・render・
テストを一式書かない。グリッド（1〜5）・数値・自由記述だけのフォームは、次の2つで fetch / show まで動く。

1. `config/<key>_def.yaml` を書く。形は `config/daily_evening_def.yaml` と同じ
   （`form_title` / `grid_title` か `grids` / `score` / `questions`）。スキーマの説明は
   `src/lib/forms/schema.py` の冒頭。1日1行なら `unit: day`（既定。同じ日の回答は最後の1件）、
   回答ごとに1行なら `unit: response`。日付の境界をずらすなら `day_start_hour`
2. `config/forms.yaml` に1エントリ足す。**`fetch` / `show` は書かない**（省略すると汎用の
   `forms.py fetch <key>` / `forms.py show <key>` になる。日次 fetch もこれを呼ぶ）
3. `uv run scripts/forms.py setup-form <key>` でフォームを作る（作成後に Drive の `dailybuild`
   フォルダへ移し、`form_id` と text/number 設問の `question_id` を yaml へ書き戻す）。
   以後 yaml を直したら `setup-form <key> --update`

回答は `csv`（レジストリ）へ、グリッド行構成の版は `data/<key>_grid_history.csv` へ入る。
`form_id` が空のうちは fetch が「未作成のためスキップ」で正常終了する。

選択式（ラジオ・チェックボックス）や採点・パースが要るフォームは汎用にしない。
固有のスクリプトを書き、レジストリの `fetch` / `show` にその argv を書く（排便記録・PHQ-9・
気分記録がこの形）。その場合も setup-form / fetch の手順・yaml の書き戻し・回答時刻の JST 化・
語彙とグリッド行の版履歴は `src/lib/forms/`（`cli` / `defs` / `responses`）を使い、
フォーム固有の解釈だけをスクリプトに書く。日次記録（朝・夜）は汎用の経路で動き、
`daily.py` は朝の `migrate-manual` のために残している（既存のサブコマンドも同じ処理を呼ぶ）。

## 握力

汎用の経路（`config/grip_def.yaml`、数値1問・グリッド無し）。値は**その朝に左右それぞれ測った最大値（kg）を1つ**で、
左右別の列は作らない。朝のフォーム（日次記録・朝）に1問足さず専用にしたのは、朝のフォームが測定の時刻に開かれない
ことが多く、数時間覚えておく運用だと忘れた日がうろ覚えの値になるため。測った直後に答える。

## 胸囲・ウエスト

汎用の経路（`config/girth_def.yaml`、数値2問）。無料版の Hevy には胸囲の入力欄が無いので、ウエストと合わせてここで取る。
**毎週1回、1回ずつ**測り、読む側（`scripts/strength.py`）が最新から4週の平均で見る。1回の値はメジャーのずれ（0.5〜1cm）に
埋もれ、目標の変化（+0.5〜1cm）と区別できないため、その場で3回測るより週をまたいで平均する形にした（2026-12-08）。
Hevy のウエストの過去の値（`data/hevy/measurements.csv`）も同じ表に出る。

## 聴力

汎用の経路（`config/hearing_def.yaml`、数値1問）。値は WHO のアプリ **hearWHO** のテスト1回のスコア（0〜100）。
雑音の中で3桁の数字を聞き取るテスト（digits-in-noise）で、イヤホンの較正を前提にしないので選んだ（純音で dB を測るアプリは
較正が無いと絶対値が当てにならない）。比べられるよう**毎回同じイヤホンで、静かな部屋で測る**。export が無いので手で写す。
老化の画面（`config/longevity.yaml` の `hearing`）は CSV が出来るまで `optional: true` で読み飛ばす。

## 気分記録

**deprecated（2026-10-28）。** 入力がほぼ止まったため、STATE.md（陽性感情なしのストリーク・最終記録）と
日次レビューは読まなくなった。レジストリ（`config/forms.yaml`）で `status: deprecated` にしてあり、
フォームと日次 fetch は残る。入力された回答は `data/emotion.csv` に入り続ける。

Google Form で入力し、Forms API で直接読む（回答先スプレッドシートは作らない。
Forms API にリンク設定が無く、そこだけ手作業として残るため）。3問構成
（選択式グリッド「いまの状態」1〜5（いまの気分の1行）・気持ち12個・
何があった？）。**Issue #104** で、気分1問だけの scaleQuestion から
グリッド1問（`questionGroupItem`）へ移行した（身体・頭の疲労感を manual.csv の
1日1点でなく timestamp 付きで取るため）。

- **2026-09-07 に 身体の軽さ / 頭の軽さ の2行を外した。** 同じ軸を日次記録の
  朝・夜フォーム（`daily.py`）が取っており、二重に記録していたため。行は
  **末尾から**削除したので `いまの気分` の questionId は保持され、過去回答は
  そのまま読める（先頭・中間の削除は行順変更と同じ事故になる。
  `test_sync_questions_grid_remove_trailing_rows_preserves_first_row_id`）。
  グリッド自体は残るので kind は変わらず、`--allow-kind-replace` は不要。
  `data/emotion.csv` の `body` / `head` 列は 2026-08-31〜09-07 の値を持った
  まま残る（マージが `preserve_existing_on_nan=True` のため消えない）。
  読む側（`src/lib/emotion/`）は両列を見ない

- **サービスアカウントでは作れない。** Drive の `storageQuota.limit` が 0 で
  ファイルを所有できず、`forms.create` が **500 Internal** になる（quota だと
  分かるエラーは返らない）。OAuth で本人が所有する
- **フォームを画面で編集しない。** 語彙の正は `config/emotion_def.yaml` で、
  `setup-form --update` が画面の内容を上書きする
- 削除された回答は CSV に残り続ける（マージは追加・更新のみ）
- グリッドの行ごとの必須/任意は `config/emotion_def.yaml` の `grid_required`
  で指定する（`gforms_client.grid_item()` の `required` は bool か行数分の
  list を受け取る）。行を足すときは既定を任意にすること。全行必須だと気分だけ
  記録したいときも毎回すべて答える必要が生じ、記録が続くコストに直接効く
- グリッドの列（1〜5）は **valence（高=良好）であって感情・身体感覚の強さでは
  ない**。`mind_score` / `body_score` と同じ向き。列見出しは全行共通のため、
  向きも全行で強制的に揃う（「疲労感」のように高=悪化の項目名は採れない）。
  グリッドの回答も `textAnswers` に文字列で入るので数値化はこちら側
  （`emotion.py`）で行う
- **yaml を先に改名すると `fetch` が実行できなくなる。** 移行手順に「先に
  `fetch` して未取得回答を materialize する」とあるが、それは
  `--allow-kind-replace` で質問が `deleteItem` される破壊的経路のためのガード
  （`has_unfetched_responses()`）。タイトル変更のみ（questionId 保持）の場合は
  `build_dataframe()` が `ValueError: フォームに質問がない` で落ちるので、
  先に `setup-form --update` を回してよい（2026-09-05 の改名で実際に踏んだ）
- **行タイトルの改名は questionId を保つが、意味は変える。** 2026-09-05 に
  `頭の冴え` → `頭の軽さ` へ改名した（身体の軽さと同じ軸に揃えるため。グリッドの
  列見出しは全行共通で向きが「高=良好」に強制されるので、「重さ」では逆になる）。
  `build_dataframe()` は現在のフォームから `title -> questionId` を引くため、
  **改名後も過去回答は同じ `head` 列に着地し続ける**。列は連続するが構成概念が
  変わっているので、改名前の24件（2026-08-31〜09-05）と接いで読まないこと。
  版は `data/emotion_grid_history.csv` にある（行そのものは 09-07 に廃止）
- **`data/emotion_vocab_history.csv` に語彙の版を残している。** 語彙を後から
  変えると過去のデータが読めなくなる（0件が「感じなかった」のか「選択肢が
  無かった」のか区別できない）ため、**語彙そのものが変わったときだけ**
  1行追記する。per-row の版列は持たない（毎回全件取り直すのでマージが濁る）
- **`data/emotion_grid_history.csv` にグリッドの行構成（行タイトルの並び順）の
  版を残している。** 同じ理由・同じ実装（`update_vocab_history()` を labels
  でなく行タイトルのリストで呼ぶだけ）。ファイルを分けているのは、語彙と
  グリッド行が別の構成要素で、同じファイルに混ぜると revision_id だけでは
  「何の版か」が読み取れなくなるため。身体・頭の列は 2026-08-31〜09-07 に
  しか値が入らず、これが無いと空欄が「軽かった」のか「まだ聞いていなかった／
  もう聞いていない」のか区別できない
- **追記判定に `revisionId` を使ってはいけない。** `revisionId` は質問文の
  変更でも `setup-form --update` の空打ちでも上がる（実測: 08 → 09）ので、
  これをキーにすると語彙が同じ行が積み上がり、「いつ語彙が変わったか」を
  知るのに結局 `labels` を diff する羽目になる。`revision_id` 列は
  「その語彙が最初に観測された版」の記録として持つだけ
- **フォームの質問はタイトルでなく種類（scale/choice/text/グリッド）で突き
  合わせて更新している。** index で突き合わせると既存 item の型を作り変える
  ことになり、questionId が保持されたまま中身が変わって過去の回答が別の質問に
  化ける（`gforms_client.sync_questions()`）。グリッド（`questionGroupItem`）も
  1つの種類として扱うが、**フォーム全体でグリッドは1個の運用が前提**（現状の
  3問構成では他に同型が無いのでタイトルで揉めることは起きない）
- **既存 item のうち items のどの kind にも対応しないもの（leftover）が
  残ると、既定では `GoogleFormsError` で止まる。** 画面で手編集された想定外の
  質問を検出するためのガードで、無条件には外さない。質問の種類そのものを
  作り変える意図的な移行（scaleQuestion → questionGroupItem 化など）のときは
  `sync_questions(..., allow_kind_replace=True)`（CLI では
  `setup-form --update --allow-kind-replace`）を明示したときだけ leftover を
  `deleteItem` で削除する opt-in にしてある（#103/#105 の
  `preserve_existing_on_nan` と同じ「既定は安全、意図的な変更のみ opt-in」の
  考え方）。削除される質問は実行前に `gforms_client.preview_kind_mismatch()` で
  列挙し、CLI が標準出力に出してから実行する（黙って消さない）。
  `deleteItem` は `createItem`/`updateItem` より先に適用する
  （`location.index` は delete 後に残る item だけで数えた最終順序を前提に
  計算しているため。先に delete しないと未削除の leftover が残った状態で
  絶対 index を適用することになり、意図しない位置へ挿入・移動される）
- **グリッドの行（questions[] の中身）はタイトルでなく出現順（FIFO）で
  対応付ける。** これは気分記録が3問とも型が違う（scale/checkbox/text）ため
  問題にならなかった旧構成とは事情が異なる。**グリッド化で「同型が複数並ぶ」
  状態になったので、PHQ-9 の9問と同じ制約が行単位で効く。** `emotion_def.yaml`
  の `grid_rows` の並びを変えて `setup-form --update` を回すと、既存回答の
  questionId が別の行に付け替わる（`tests/test_emotion.py` の
  `test_sync_questions_grid_row_order_change_is_detected` で固定）。行を
  **足す**のは末尾に追加するだけで既存行の questionId は保持される
  （`test_sync_questions_grid_add_row_preserves_existing_row_ids`）
- **`updateItem` は `questionId` を明示しないと新しい ID を採番し直す。**
  タイトルだけの変更でも起きる。そうなると過去の回答は古い ID のまま孤立し、
  タイトル → questionId で引いている CSV 側から二度と読めない（実際に一度
  発生させ、回答に残っていた古い ID を明示指定して復旧した）。グリッドの行も
  同様に、行ごとの `questionId` を明示的に埋め込む

### 移行手順（気分1問 → グリッド化、Issue #104）

本番フォームと既存回答を書き換える取り消しにくい操作なので、**人間が手動で
実行する**（この Issue の PR ではコード・テストのみで実行しない）。

**この移行で起きること:** 現在の本番フォームは `いまの気分`（scaleQuestion）・
`いまの気持ち`（choiceQuestion）・`何があった？`（textQuestion）の3問で、
グリッドはまだ無い。ここへグリッド化した `config/emotion_def.yaml` を当てると、
旧 `いまの気分`（scaleQuestion）はどの新 kind（questionGroupItem/choice/text）
にも一致しない leftover になり、`sync_questions()` は既定で `GoogleFormsError`
を投げて止まる（`setup-form --update` 単体では移行できない）。意図的な型移行
なので `setup-form --update --allow-kind-replace` で明示的に許可する必要が
あり、これを付けると **旧 `いまの気分` の質問は `deleteItem` で削除され、
その questionId は失われる**（= フォーム側から「どの回答が `いまの気分`
だったか」の対応付けが失われる）。**回答の値自体は失われない**（実測: 削除後も
`forms().responses().list()` のレスポンスには旧 questionId をキーに値が
残っている）。控えておいた旧 questionId で生レスポンスを直接見れば読める、
というのが復旧手段。ただし `data/emotion.csv` に既に materialize 済みの
`score` 列の値は、**#105（merge 済み）で入れた `merge_csv_by_columns` の
`preserve_existing_on_nan=True`** により、再 fetch で NaN 上書きされず保持
される。逆に **CSV に未取り込みの回答があると、削除と同時にその回答の
questionId 対応付けが失われ、値を読む手段が無くなる**（旧 questionId を
控えていない限り）。そのため削除の前に必ず fetch を済ませ、フォーム側の
最新回答をすべて CSV に materialize しておくこと（コードのガードは
`src/lib/forms/responses.py` の `has_unfetched_responses()` で、
`scripts/emotion.py` が削除の直前に呼ぶ。CSV の最新 timestamp
より新しい回答があれば `setup-form --update --allow-kind-replace` は削除を
実行せず中止する）。

1. `data/emotion.csv` をバックアップする（例: `cp data/emotion.csv /tmp/emotion.csv.bak`）
2. `uv run scripts/emotion.py fetch` を実行し、未取得の回答を先に
   materialize する。**ここを飛ばすと `has_unfetched_responses()` の
   ガードに掛かって次のステップが中止される**
3. `uv run scripts/emotion.py setup-form --update --allow-kind-replace` を
   実行し、画面の質問構成を `config/emotion_def.yaml`（グリッド3行）に合わせる。
   実行前に削除される質問のタイトル・種類が標準出力に列挙される
   （`gforms_client.preview_kind_mismatch()`）ので、`いまの気分（scaleQuestion）`
   だけが対象になっていることを確認してから進める
4. `uv run scripts/emotion.py fetch` を実行し、最新の回答を取得する
5. 既存14件の `score` が保持されていることを差分確認する
   （例: `diff <(cut -d, -f1,3 /tmp/emotion.csv.bak) <(cut -d, -f1,3 data/emotion.csv)` で
   `timestamp,score` の対応がそのまま残っているか見る。列位置が変わっている
   場合は列名で見る）。`body` / `head` は移行前の回答では空欄のままでよい
   （まだ聞いていなかったので NA が正しい）

失敗時（`score` が別の値に化けている等、行順の付け替えを疑う場合、あるいは
`preview_kind_mismatch` の出力に `いまの気分` 以外の質問が含まれていた場合は
即座に中断する）は、バックアップした `data/emotion.csv` を戻す。フォーム側は
`gforms_client.sync_questions()` 自体を変更せず、`grid_rows` の並びを元に戻して
`setup-form --update`（グリッド化前の構成に戻す場合は `--allow-kind-replace`
も付けて再度型を戻す）を再実行するのが基本の復旧手順。フォーム側の
questionId は一度削除すると復元できないため、`--allow-kind-replace` を
付けた実行は必ず1で取ったバックアップの確認後に行うこと。

## 排便記録（Bristol Stool Scale）

気分記録とは**別フォーム**（Issue #109）。理由は2つ:

- 気分グリッド（`questionGroupItem`）は列が 1〜5・向き「高=良好」で全行共通
  に固定される（列見出しが行共通のため構造的な制約）。Bristol は 1〜7 で
  4 が最良の U 字なので、列見出しを共有できない
- 気分グリッドの `score`（いまの気分）が必須行のため、行を足すと排便の
  たびに気分も答えることになり、1回あたりの記録コストが上がる

ラジオ1問（`便の形（ブリストル）`）・7択・必須＋記述式1問（`メモ（任意）`）。
色・量・時刻は入れていない（色は交絡と再現性の低さ、量は見送り、時刻は回答
timestamp で代用）。メモは任意なので、未入力なら1タップで送信完了する記録
コストは変わらない。

- **選択肢の表示文字列は `"{code} {label}"` で組み立てる**
  （例: `"3 ひび割れのあるソーセージ状"`）。回答のパースは表示文字列全体
  ではなく**先頭の数値**で行う（`scripts/bowel.py` の
  `parse_bristol_value()`）。未回答・パース不能は `0` でなく `pd.NA` になる
  （欠測を捏造しない）
- **語彙バージョン履歴（`data/emotion_vocab_history.csv` 相当）を持たない。**
  Bristol Stool Scale は 1〜7 の7段が標準側で固定された尺度で、`code` の
  意味は変わらない。`label`（日本語の言い換え）を後から直しても過去の
  `bristol` 値の読み方は変わらないため、気分記録と違って版を残しても
  読み違える対象が無い
- `config/bowel_def.yaml` は PHQ-9 と違い著作権上の制約が無い
  （Bristol スケールの段階名は一般的な記述）ため `.gitignore` しない
- `--allow-kind-replace` は実装していない。質問が1問しかなく、
  型を作り変える移行そのものが存在しない（気分記録の scaleQuestion →
  questionGroupItem 化のような経路がない）
- マージ・欠測の扱いは気分記録と同じ（`merge_csv_by_columns(...,
  preserve_existing_on_nan=True)` で実質追記のみ、`bristol` は nullable
  `Int64`）
- **`comment` の未入力は `pd.NA` ではなく空文字にする。** マージが
  `preserve_existing_on_nan=True` なので、NA にするとフォーム側で消した
  メモが CSV 側に残り続ける（日次記録がセル単位マージを切っているのと
  同じ理由）。`bristol` の欠測とは扱いが逆になるが、`bristol` は測った値の
  不在で、`comment` は書かなかったこと自体が値なので矛盾しない
- comment はフォームに後から足した項目なので、`build_dataframe()` は
  questionId が引けないフォーム、`store.load_entries()` は列の無い CSV でも
  落ちずに空文字で埋める。`sync_questions` は kind（`textQuestion`）で
  突き合わせるため、追加は createItem になり **既存 `bristol` の
  questionId は再採番されない**

## PHQ-9（週次）

うつの重症度を測る自己記入式の質問紙（0〜27点）。`mind_score`（毎日・1〜5）とは
別に、検証済みの尺度で施策の前後を判定するために足した（Issue #100）。
`mind_score` は廃止しない。気分記録（#87）とは別フォームにしてある（頻度が
毎日 vs 週次で違うため）。

**週次で運用し、`/reviewing-health weekly` の手順に組み込んである。** 想起期間が2週間なので
連続する2点は1週分の期間を共有するが、害は「平滑化」であって偏りではなく、
2週窓を週1でサンプリングした移動平均として読めばよい。**主要判定（ベースライン
と8週後）の2つの窓は重ならないので、MCID 5点の判定は隔週でも週次でも同一。**
週次にする理由は、8週間で取れる点数が4点→8点になること（4点では傾きも引けない）と、
既存の週末の儀式（`/reviewing-health weekly`）に相乗りできること。隔週は「今週はやる週か」を覚えておく必要があり、
手動記録が続かない要因になる。

**週ごとの差を「変化」と読まない。** 窓が半分重なるので1週で5点動くことは
構造的に起きにくい。MCID 5点を当てるのは窓が重ならない比較（0週 vs 4週、0週 vs 8週）。

**日本語版の設問文を追跡対象のファイルに書いてはいけない。** 出典・著作権:

> ©kumiko.muramatsu「PHQ-9 日本語版 2018版」
> Muramatsu K, Miyaoka H, Kamijima K et al. *General Hospital Psychiatry*
> 52: 64-69, 2018. https://www.cocoro.chiba-u.jp/recruit/tubuanDB/files/PHQ-9.pdf

日本語版は村松公美子氏が別途著作権を持ち、配布物に「無断複写・転載・改変を
禁じます」と明記されている（英語原版は複製・翻訳・配布に許可不要だが、日本語版は
別物）。設問文の実体は `config/phq9_def.yaml`（`.gitignore` 済み、手元にのみ置く）
が持ち、`config/phq9_def.yaml.sample` は構造・選択肢の配点・出典URLのみで設問文は
空。setup-form を回す前に `cp config/phq9_def.yaml.sample config/phq9_def.yaml` して
出典から書き写すこと。**agent による英語版からの翻訳で代替しない。** 規準値・MCID
（意味のある変化=5点）はその文言・その順序で検証された数字で、訳し直した時点で
自作スコアに戻る。

- **設問文・選択肢・並び順は凍結する。yaml の q1〜q9 の並び順を変えないこと。**
  PHQ-9 は9問すべて同型（ラジオボタン）で、`gforms_client.sync_questions()` は
  item 単位ではタイトルを見ず「種類ごとの出現順（FIFO）」で既存質問と対応付ける。
  同型が9問並ぶ PHQ-9 で質問順を変えて `setup-form --update` を回すと
  questionId が別の設問に引き継がれ、過去の回答が別の質問の回答として
  読めてしまう。**気分記録もグリッド化（Issue #104）以降は同じ制約を持つ**
  （グリッドの行 = questions[] の中身が出現順対応になったため。「気分記録の
  節」参照）。対応は運用規約とテスト（`tests/test_phq9.py` /
  `tests/test_emotion.py` が出現順対応を固定）で行い、`sync_questions()`
  自体（item 単位の kind マッチング）は変更しない
- 合計（`total`）は9問すべてに回答があるときだけ算出する。**未回答を0点として
  足さない。** 1つでも未回答なら NaN（成分表の「-」＝未測定と同じ原則）
- **機能障害の設問（10問目）は合計に含めない。** `impairment` 列に採点対象外の
  生ラベルで残す。yaml のフラグ（`impairment.enabled`）で有無を切り替えられる
  （既定は含める）
- **末尾に自由記述「点数の背景（任意）」を置き、`comment` 列に残す。** PHQ-9 の設問では
  ないので設問名は `scripts/phq9.py` の `COMMENT_TITLE` に置く（yaml は機械ごとに別なので
  ずれる）。採点しない。9問より前に動かさない（書いた内容が点数を引っ張る）。語や件数を
  集計せず、点数の脚注として読むだけにする。欄の名前を「今週の不安」のように変えない
  （点数の理由を添える欄が、毎週悩みを吐き出す場所に変わる）。設問名を変えるとフォーム上の
  タイトルとずれて fetch が落ちるので、変えたら `setup-form --update` を回す
- 9項目目は死や自傷についての設問を含むが、データとして特別扱いはしない
- マージキーは気分記録と同じく `timestamp`
- **回答0件をエラーにしない。** 週1回なので大半の日は0件が正常（カフェインと
  同じ扱い）
- レポート・可視化への反映、`mind_score` との統合はスコープ外（Issue #100）。
  データが数点しか無いうちは意味がない

## 日次記録（朝・夜）

`data/manual.csv`（Google Sheets 手動入力）の一次入力5列（`mind_score` /
`body_score` / `sleep_score` / `comment`、`head_score` は新規）を Google Form
「日次記録」へ移した（Issue #33 / #135 / #136 / #137）。転記型4列
（`hrv_morning` / `fitbit_*` / `rise_sleep_dept` / `muse_paf`）は移行せず、
`manual.csv` にアーカイブとして凍結してある。主キーは `date`（回答日）で、
気分記録の `timestamp` とは構成概念が違うため統合していない（背景は #33）。

Issue #157 で朝・夜の2フォームに分割し、旧スクリプト名（一日のまとめの意）を
`daily_morning` へ改名した（実体が朝の記録だったため）。1ファイルにマージ
しない・`scripts/daily.py` を朝夜で2本に割らない理由は Issue 本文を参照。

- **朝は暦日のまま、夜は 5:00 境界。** 朝の date を暦日にするのは
  `data/wearable/sleep.csv` の `dateOfSleep`（起床日）と向きを揃えるため
  （2026年の主睡眠266件中、05:00 より前の起床が22日/8.3%あり、境界を当てると
  そこがずれる）。夜は逆に 5:00 境界（00:00-04:59 の回答は前日）で、夜更かしの
  チェックアウトが翌日に付かないようにする。実装は
  `src/lib/forms/schema.py` の `response_date(ts, day_start_hour)`（朝は
  `day_start_hour: 0` で補正なし、夜は `5`。値は def yaml にある）
- **満足感・達成感（夜）を BATD-R の楽しさ／重要さと混ぜない。**
  前者は1日1点の粗い常時チャネル（Beck の Mastery/Pleasure）、後者は
  1時間枠ごとの手書きスパースな高解像度チャネルで母集団が違う。後者の
  実装（`data/activity.csv`）は 2026-09-07 に廃止したが、行動活性化を
  再開したときに同じ混同をしないよう残す（docs/batdr.md）
- **グリッド行の中間挿入で questionId の FIFO 付け替えが実際に起きた**
  （2026-09-05、朝フォーム）。気分記録・PHQ-9 と同じ「同型が並ぶ item は
  出現順対応」の制約がグリッドにもそのまま効く。以後 `grid_rows` の並びは
  変えず、行を足すなら必ず**末尾に追加**する
- **グリッド行構成（版）は fetch が記録する。** 気分記録も日次記録も、fetch の
  中で `grid_row_titles(form)` を取り `record_history()`（`src/lib/forms/responses.py`）
  で版履歴（`data/daily_morning_grid_history.csv` / `data/daily_evening_grid_history.csv`）
  へ追記する。setup-form の直後に fetch するまで版は残らない
- **訂正は同じ日に再送信する。** 同一 `date` の複数回答は `updated_at`
  （API の `lastSubmittedTime`）の大小で最後を採る。**API の返却順は
  時刻順とは限らない**（実測で逆順が返ったことがある）ため、
  `list_responses()` の返却順をそのまま採用せず必ず `updated_at` でソートする
  （`build_dataframe()` が `sort_values('updated_at')` してから
  `drop_duplicates(keep='last')` している）
- **`fetch` のマージは行ごと置換。** セル単位マージ
  （`preserve_existing_on_nan=True`）にすると、`comment` を空で送った回答が
  来たときに旧行の `comment` が残り、朝なら `source=form` の行なのに
  `comment` だけ `sheet` 由来という壊れた行ができる。気分記録・排便記録・
  PHQ-9 とは逆に、ここは既定の行ごと置換（`preserve_existing_on_nan=False`）
  のまま使う
- 朝は `source` 列で `sheet`（移行分）/ `form`（Form 回答分）を明示的に持つ。
  移行分は `updated_at` が空、`head_score` が全欠測（`manual.csv` に頭の記録
  が無かったため）になる。**夜に `source` 列は無い**（sheet 由来の履歴が
  存在しないため）
- 夜フォームの `form_id` は merge 後に対話で `evening setup-form` を実行して
  埋める。空のうちは `scripts/daily.py evening fetch` は「未作成のため
  スキップ」と stderr に出して正常終了する（`daily-fetch.sh` を毎日
  赤くしないため）
- **Drive フォルダへの移動は `setup-form` の新規作成時のみ。** `forms.create`
  は親を指定できずマイドライブ直下に作るため、作成後に
  `src/lib/clients/gdrive_client.py` で `config/personal.yaml` の
  `gdrive.folder_id` 配下へ移動する。`gforms_client.SCOPES` に drive
  スコープは足さない（`config/gforms_token.json` は emotion/bowel/phq9 の
  非対話 fetch と共用しており、スコープを増やすと再認可が要って壊れる）ため、
  `gdrive_client.py` は独自トークン（`config/gdrive_token.json`、スコープ
  `drive.file` のみ）を持つ。
  **Drive API は OAuth クライアントの GCP プロジェクトで別途有効化が要る**
  （Forms API が有効でも足りず、無効なら 403 `accessNotConfigured`）。
  夜フォームの実作成でこれを踏み、2026-09-06 に有効化した。以後は自動で
  移動する。移動に失敗してもフォーム自体は作成済みで `form_id` は保存
  されるので、警告を出して続行する
- **`form_title` の変更は画面タイトルだけ。** `setup-form --update` は
  `updateFormInfo` で `info.title` を差し替えるが、`documentTitle`（Drive 上の
  ファイル名）は create のときしか設定できず、後から送ると 400
  `document_title is read-only in subsequent requests` になる。日次記録を
  「朝の記録」へ改名したときも Drive 上の名前は「日次記録」のまま残っている
- **kind-FIFO から `question_id` 明示へ移した（Issue #176）。**
  `comment` / `hrv_rmssd` / `eda_responses` は Forms API 上すべて同じ
  `textQuestion` kind で、`sync_questions()` の突き合わせは既定では
  kind ごとの出現順（FIFO）だった。中間の設問（`hrv_rmssd`）を退役
  させると、後続の `eda_responses` の questionId が繰り上がって
  `hrv_rmssd` だったものに付け替わり、過去の回答が別の列に着地する。
  値そのものは入るので欠測にもならず、目視でも検出できない。
  `config/daily_{morning,evening}_def.yaml` の各設問が `question_id` を
  持てるようにし、`sync_questions()` はこれを最優先で突き合わせる
  ようにした（並び順・退役位置に依存しなくなる）
- **`question_id` は手で書かない。** `setup-form --update` が既存フォームから
  backfill して yaml へ書き戻す（`src/lib/forms/defs.py` の
  `save_question_ids()`）。backfill 後はタイトル変更も並び替えも
  questionId に影響しない
- **`question_id` が空の設問は従来どおり kind-FIFO。** 新しい設問を足す
  ときは末尾に追加し、追加したら `setup-form --update` を走らせて
  backfill を済ませてから次の変更に進むこと
- **退役手順**: (1) `daily.py <slot> fetch` で最新回答を CSV に落とす →
  (2) yaml で対象設問を `active: false` にし `description` に退役理由・
  最終日を書く → (3) `setup-form --update`（フラグ無し）で削除対象の
  プレビューを確認 → (4) `setup-form --update --allow-kind-replace` で
  実行 → (5) `daily.py <slot> fetch` で CSV の列が残っていることを確認。
  気分記録の移行手順（バックアップ → fetch → プレビュー確認 → 実行 →
  差分確認）と同じ流儀
- **退役した設問の `question_id` は yaml に残す（消さない）。** フォーム
  item を削除しても旧 questionId で生レスポンスから値を引けるので、
  気分記録の移行で「旧 questionId を控えておけ」と手順書に書いていた
  部分が構造で担保される
- **退役した列の値は既存 CSV から引き継ぐ**（`carry_retired_values()`）。
  fetch は全回答を取り直して date ごとに行を置換するが、`build_dataframe`
  は active な設問しか読まない。引き継がないと、退役前の値が次の fetch で
  すべて欠測に置き換わる（2026-09-27 に朝夜の HRV/EDA を退役させたときに
  発見）
- **夜はグリッドが2つ**（2026-09-27〜。yaml の `grids`）。行の questionId は
  グリッドごとに出現順で対応付くので、足すのはそのグリッドの末尾だけ。
  **行を別グリッドへ移すと questionId が変わる**（移動先で新規採番）。
  削除された行への過去回答は旧 id のまま API に残ることを実機で確認したので、
  移す前の id を `legacy_question_ids` に残して `build_dataframe` がそこから
  引く。書かないと再 fetch の行置換で過去値が欠測になる（満足感・達成感を
  「虚無との戦い」へ移したときに対処）
- **グリッド行（`grid_rows` の並び替え）は #176 のスコープ外**で FIFO の
  まま。既存の「行を足すなら必ず末尾に追加する」制約は生きている
