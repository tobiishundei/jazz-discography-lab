# アルバム書き出し形式（jdl-album-export 1.0）

登録したアルバムを、ほかのアプリで読み込むためのUTF-8のJSON（BOMなし）。1ファイルは1つのアルバム資料の分で、アルバムはページの掲載順に並ぶ。実装は `jdl/album_research/export.py`、出る値の一覧は同ファイルの `VALUES`。

## 1. 読み方の原則

- `_raw` で終わる項目と `notes_raw`、`unattached_raw`、`unresolved_notes` は資料の記述である。空白の連続は1つにまとめ、複数の段落は改行でつなぐ。
- 決められない値は `null` にし、理由を `review_reasons` に入れる。推測で埋めない。`null` は「存在しない」ではなく「記載がない、または決められない」。
- 項目は値がなくても省略しない。一覧の項目は空の配列になる。
- `session_check`、`number_check` は同じサイトのセッションのページとの一致で、ページの記述を補完・変更した結果ではない。
- `album_id` は「資料のURL＋`#`＋ページ内の目印」。同じ資料なら書き出し直しても変わらない。URLを変えて登録し直した場合は変わる。
- `label_catalog_raw` はレーベルと番号の原文、`label` と `catalog_number` は分けた結果である。

## 2. 決まった値を取る項目

「null」の列は、その項目が `null` になる場合を示す。

### 2.1 日付（`sessions[].date`）

`date` 全体が `null` なら、日付の記載がないか、読み取れなかった。原文は `date_place_raw` にある。

| 項目 | 値 | 意味 | null |
| --- | --- | --- | --- |
| kind | `single` | 1つの日付 | ならない |
| | `multiple` | 列挙されたすべての日付（January 5 and 6 など） | |
| | `alternatives` | いずれか1つ（or） | |
| | `range` | 期間。`values` は始まりと終わりの2つで、途中の日付は含まない | |
| qualifier | `unqualified` | 不確かさの記載なし | ならない |
| | `probable` | probably | |
| | `possible` | possibly | |
| | `approximate` | circa、approximately など | |
| | `unclear` | 末尾の「?」。何が不確かかは不明 | |

`date.qualifier` は記述全体、`values[].qualifier` はその日付だけにかかる。両方を見る。

| `date.values[]` の項目 | 値 | 意味 | null |
| --- | --- | --- | --- |
| precision | `day` / `month` / `year` | `value` は `YYYY-MM-DD` / `YYYY-MM` / `YYYY` | ならない |
| | `season` | 年と季節。`value` は `YYYY` で、季節は `season` | |
| season | `spring` / `summer` / `autumn` / `winter` | 春・夏・秋（fallを含む）・冬。冬がどの年にまたがるかは決めない | 季節の記載がない |
| period | `early` / `middle` / `late` | その年・月・季節の初め・中頃・終わり | 記載がない |
| qualifier | `unqualified` / `probable` / `possible` / `approximate` | 上の表と同じ。`unclear` は出ない | ならない |

### 2.2 参加者（`tracks[].participants[]`）

| 項目 | 値 | 意味 |
| --- | --- | --- |
| participation | `all` | 曲の指定がなく、そのセッションの全曲に参加 |
| | `listed` | 「#3-6」のような指定に、この曲の番号が含まれる |
| | `unresolved` | 指定はあるが、この曲に参加したか決められない |
| certainty | `stated` | 断定した記述 |
| | `probable` / `possible` | probably / possibly |
| | `unknown` | 人名が不明、または人名が候補か集団だけ |

`null` にはならない。番号の指定があり、この曲が含まれない人は `participants` に出ない。人の `participation` は楽器ごとの値のうち `all`、`listed`、`unresolved` の順で最初にあるもので、楽器の一部だけが不明なこともある。楽器ごとの値は `instruments[].participation` を見る。

`name` が `null` のときは、`alternative_names`（いずれか1人）、`group_raw`（楽団など）、どちらもなければ人名不明である。

`participants_complete` が `true` なのは、参加者の記載があり、解釈できなかった記述も `unresolved` の人もいない場合だけ。`probable` などの不確かさは影響しない。

### 2.3 レーベルと曲順

| 項目 | 値 | 意味 |
| --- | --- | --- |
| label_basis | `dictionary` | JDLのレーベル辞書と一致 |
| | `country_boundary` | 辞書にはないが、「(D)」のような国の表記の前をレーベルとして分けた |
| | `carried_from_previous` | 番号だけの記述に、直前の盤のレーベルを当てた。`related_releases` だけに出る |
| track_order | `session_tables` | セッションごとの表の順。アルバムの曲順ではない |

`label_basis` は、レーベルを決められないとき `null`。レーベルは分かるが番号がないとき（`number_missing`）は、`label` に値があっても `null` になる。

### 2.4 参加者の引き継ぎ（`sessions[].personnel_reference`）

「same personnel.」などの記述がなければ全体が `null`。

| 項目 | 値 | 意味 |
| --- | --- | --- |
| kind | `same_personnel` / `same_session` | same personnel / same session |
| | `other_reference` | それ以外の same で始まる記述。引き継がない |
| status | `resolved` | 引き継ぎ先が決まり、確認事項なし |
| | `review_required` | 候補を引き継いだが、確認が必要。理由は `review_reasons` |
| | `unresolved` | 引き継ぎ先を決められない。参加者は空 |
| scope | `same_album` | 同じアルバムの直前のセッションを指す |
| | `previous_album` | 直前のアルバムを指す |

`scope` は指す先を決められないとき `null`。引き継ぎが続く場合、`scope` は直前の1段を表し、`target_…` は参加者が実際に書かれている場所を表す。`target_album_id` のアルバムは、選ばれていなければ同じファイルに含まれない。

### 2.5 再発盤・関連盤（`related_releases[]`）

| 項目 | 値 | 意味 |
| --- | --- | --- |
| relation | `also_released` | also released on |
| | `originally_released` | originally released on |
| | `also_scheduled` | also scheduled on（発売予定。発売されたとは限らない） |
| | `same_as` | same as |
| | `part_of` | part of |
| kind | `release` | 盤 |
| | `bonus_tracks` | 「2 bonus tracks」のような追加曲の記述。盤ではなく、レーベル・番号・年は `null` |

`null` にはならない。これらの形に当てはまらない注記は `unresolved_notes` に入る。

### 2.6 セッションのページとの照合

照合していないファイルでは `checked_against`、`number_check`、すべての `session_check` が `null`。

| 項目 | 値 | 意味 |
| --- | --- | --- |
| checked_against.state | `current` | 今の登録内容との照合 |
| | `old` | 照合後に、相手の資料の解析結果が替わった |
| | `missing` | 照合した相手の資料が今は登録されていない（`url` は `null`） |
| albums[].number_check | `found` / `not_found` | 一致したセッションに、このアルバムの番号の記載がある / ない |
| | `unavailable` | 一致したセッションがない、または番号の記載がない |
| sessions[].session_check.status | `matched` | 日付・場所と全曲が、1つの表に一致 |
| | `several` | 全曲が一致する表が複数 |
| | `partial` | 日付・場所は一致するが、一部の曲だけ一致 |
| | `none` | 一致なし |
| sessions[].session_check.basis | `tracks` | 曲の一致だけで1つに決まった |
| | `tracks_and_number` | 複数の候補から、アルバムの番号で1つに決まった |
| sessions[].session_check.personnel.status | `same_text` | 参加者の記述が同じ |
| | `same_people` | 記述は違うが、人・楽器・確実さが同じ |
| | `different` | 違いがある。`only_album` と `only_sessions` に示す |
| | `not_comparable` | 解釈できない記述があり、比べられない |
| | `unavailable` | どちらかに参加者の記載がない |
| tracks[].session_check | `one` | 1曲と一致 |
| | `several` | 候補が複数 |
| | `matrix_differs` | 曲名は一致するが、マトリックス番号が違う |
| | `none` | 一致なし |

`basis` と `personnel` は、`status` が `matched` でないとき `null`。`not_found` と `none` は記載が見つからないことを示し、誤りとは限らない。

### 2.7 確認事項（`review_reasons`）

空なら、JDLが挙げた確認事項はない。人による確認が済んだという意味ではない。`albums[].review_reasons` には、そのアルバムのすべてのセッションの理由も含む。

| 場所 | 値 | 意味 |
| --- | --- | --- |
| albums | `identifier_missing` | レーベル・番号の記載がない |
| albums、related_releases | `number_missing` | レーベルだけで番号がない |
| | `label_unknown` | レーベルと番号の境目を決められない |
| | `number_unusual` | 番号の形が、そのレーベルで想定する形と違う |
| related_releases | `label_not_stated` | レーベルの記載がなく、直前の盤のものを当てた |
| albums | `identifier_layout` | 見出しの番号と年の区切りが通常と違う |
| | `year_unparsed` | 年を読み取れない |
| | `sessions_missing` | 録音の表がない |
| | `text_unattached` | どの録音の表にも属さない記述がある（`unattached_raw`） |
| | `note_unresolved` | 注記か関連盤に確認が必要 |
| | `number_not_in_sessions` | `number_check` が `not_found` |
| sessions | `several_personnel_statements` | 1つの表に参加者の記述が複数ある |
| | `personnel_missing` | 参加者の記載がない |
| | `date_missing` | 日付・場所の記載がない |
| | `date_place_unseparated` | 日付を読み取れない、または場所と分けられない |
| | `reference_unresolved` | 引き継ぎ先を決められない |
| | `reference_unsupported_by_sessions` | 確認が必要な引き継ぎを、照合で確かめられていない。照合していない場合も含む |
| | `personnel_unresolved` | 解釈できない参加者の記述がある（`unresolved_personnel`） |
| | `participation_unresolved` | この曲に参加したか決められない人がいる |
| | `participant_review` | 参加者に `context_review` か `number_not_in_table` がある |
| | `personnel_differs` | 照合した参加者と違いがある |
| | `session_not_matched` | 照合で1つの表に決まらない |
| personnel_reference | `reference_unsupported` | 対応していない形の記述 |
| | `reference_without_target` | 引き継ぐ相手がない |
| | `reference_crosses_section` | 直前のアルバムが別の見出し（年など）にある |
| | `reference_previous_album` | 直前のアルバムを指す |
| | `reference_several_sessions` | 直前のアルバムにセッションが複数ある |
| | `reference_date_differs` | same session なのに日付・場所が一致しない |
| | `reference_numbered_conditions` | 引き継いだ記述に曲番号の指定がある |
| participants | `context_review` | 記述の解釈に確認が必要 |
| | `numbers_inherited` | 番号の指定が別のセッションのもの。番号はセッションごとに振り直される |
| | `track_number_unusable` | 曲に番号がない、または同じ番号が複数ある |
| | `number_not_in_table` | 指定に、この表にない番号が含まれる |
| | `condition_scope` | 一部の楽器だけに番号の指定があり、残りの範囲が不明 |

### 2.8 解釈できなかった参加者（`unresolved_personnel[]`）

| 項目 | 値 | 意味 |
| --- | --- | --- |
| reason | `notation_unresolved` | 記述全体を解釈できない。この記述の人は `participants` に出ない |
| | `notation_partial` | 一部だけ解釈した。分かった人は `participants` にも出る |

`detail` は解析の内部的な説明（英語）か `null` で、決まった値ではない。表示や判定に使わない。

## 3. その他の項目

- `source.analyzed_at` は、書き出した解析結果をJDLに登録した日時。
- `source.license` は、ページ末尾の著作権表示（`copyright_raw`）と利用条件（`notice_raw`）の原文。この読み取りに対応する前に登録した解析結果と、記載のないページでは `null`。
- `checked_against` はファイル全体で1つ。複数の資料と照合している場合は、選んだアルバムに最も多く一致した照合を使う。
- 日時はUTCからの差を付けたISO 8601。
- `year` は年が1つに決まるときだけ数値になる。「1960?」や「1960s」では `null` で、原文は `year_raw` にある。

## 4. format_version の変え方

形は「大.小」。

| 変更 | 版 |
| --- | --- |
| 任意の項目を増やす | 小を上げる（1.0 → 1.1） |
| 2節の項目に値を増やす | 小を上げる |
| 項目の削除・改名、型の変更、`null` にならなかった項目を `null` にする、値の意味を変える、`album_id` の作り方を変える | 大を上げる（1.x → 2.0） |
| 解析の改善で、同じアルバムの結果が変わる | 変えない（`generator.version` で区別する） |

読み込む側は次のようにする。

- `format` が違うファイルと、大の版が対応外のファイルは読み込まない。
- 知らない項目は無視する。
- 知らない値はエラーにせず、「不明・要確認」として元の値を残す。`all` や `resolved` のような確定した値に置き換えない。
