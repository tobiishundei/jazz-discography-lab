# 解析仕様

JDLの解析対象は対応する形式の取得済みローカルHTMLである。資料に記載された内容を構造化するが、人物・作品・録音・物理リリースの外部同定は行わない。原文、出典、順序、曖昧性を保持する。[共通JSON仕様](common-json.md) の変換・参照規則と [アーキテクチャ](../design/architecture.md) の設計原則を併せて参照する。以下の説明用入力は合成例である。

## 1. 抽出の入口と資料構造

`common_json/adapters/jazzdisco.py` の `build_datasets(raw, ...)` は空でないbytesをUTF-8復号し、Beautiful Soupのlxmlパーサーで処理する。対応するHTMLからセッション・メタデータ・録音行を抽出し、演奏者・条件・参照、カタログ・リリース、関連付けへ渡す。資料の設定・辞書は明示された入力を使用し、特定の固定資料や中間ファイルに依存しない。

`jdl/extraction/extract_sessions.py` は最初の `#discography-data` の直下要素を順に処理する。h2でセクションを更新し、h3で新規セッションを開始する。最初のa要素のname属性を `source_id` とし、存在しない識別子を推測で補わない。見出し後の各ブロックにtag、classes、text、htmlを保持する。抽出自体と後続のID・参照整合性検証は別である。

`extract_metadata.py` は次の順で最初の一致を分類する。

| 条件 | block_type |
| --- | --- |
| table | recordings |
| p以外 | unknown |
| pのclassにdate | date |
| 先頭が `*` または `=` | releases |
| 小文字化して same personnel で始まる | personnel_reference |
| 同じく same session で始まる | session_reference |
| 同じく same と空白で始まる | other_reference |
| 空文字列 | empty |
| その他 | unclassified_text |

`extract_personnel.py` はunclassified_textをセミコロンで分割し、前後空白を除去した非空断片を1始まりで採番する。括弧内セミコロンの特殊処理は行わない。`extract_recordings.py` は各tableのtrを出現順に走査し、直下のtd/thが3列の行を `matrix_raw`、`title_raw`、`releases_raw` として保持する。表・行・ブロック番号は1始まり、元の出現順を保つ。表なし・異常列数の警告を正式アダプターは生成エラーとして扱う。セッション0件も生成しない。

`recording_link_analysis.py` はmatrix先頭の明示番号（数字＋ピリオド）と表の行番号、セッション内通算行番号を区別する。各表に直前までの演奏者候補と日付候補の出典を付け、セッション開始時にリセットする。明示番号がないとき行番号を参加条件の代わりに使わない。候補は確定した日付・人物を意味しない。

`jdl/release/release_field_extraction.py` はreleasesのpを直下のbrで分け、コメント・空行を除外し、text_raw、html_raw、tags、italic_texts、marker、body_raw、出典座標を保持する。先頭の `*` / `=` は本文と分ける。

```html
<div id="discography-data">
  <h2>Example section</h2>
  <h3><a name="example-01"></a>Example session</h3>
  <p>Person A, piano; Person B, bass</p>
  <p class="date">Example City, January 1, 1960</p>
  <table><tr><td>1. M-01</td><td>Example tune</td><td>-</td></tr>
  <tr><td>M-02</td><td>Another tune</td><td></td></tr></table>
</div>
```

この例では原資料見出し1件、演奏者記述2断片、録音行2件（先頭のみ明示番号1）を抽出する。空欄と `-` の元表記を区別する。`text_raw` 等は抽出文字列、`html_raw` 等はパーサーによる再シリアライズまたは断片であり、HTMLの空白・元バイト列の完全再現ではない。

## 2. 演奏者・役割・付加情報

`jdl/personnel/personnel_quality_analysis.py` の `build_personnel_results()` が基本解析、参加条件、不確実性、代替、混合、グループ、所属を処理し、`refine_personnel()` で複合表記を精緻化する。先行解析を無条件に上書きしない。

- `parse_personnel.py`、`role_recognition.py`、`personnel_syntax.py` は役割辞書を手掛かりに名前と役割列を分離する。カンマだけで人物境界を決めない。大文字小文字を区別せず既知役割を照合し、完全一致を優先する。
- 複数楽器（例：`Example Person, piano, organ`）を人物増加と混同しない。`tenor, baritone sax` のような共通語の補完、役割局所のandによる補完は一意な範囲に限る。複合語を無条件に分解しない。
- 明示的な別名は `person_aliases` に保持し、役割辞書の別表記、人物の付加情報と区別する。役割用付加情報（例：right/left）と人物用付加情報のscopeを区別する。単一人物への適用が明確な登録済み前置語は `person_modifiers` に保持し、未登録・曖昧な語を無理に分離しない。
- 未認識楽器等の検出は可能な範囲で要確認とする。明確な単一人物・既知役割・未解決断片を `parsed_partial` に保持する場合も、原文・理由を残す。条件の適用範囲や人物境界が曖昧な場合は確定せず、記述全体を保留することもある。

標準辞書は `dictionaries/roles.json` と `modifiers.json`、統合は `role_dictionary.py`、`modifier_dictionary.py`、`RoleVocabulary`。利用者辞書は別管理し、衝突する登録を拒否する。付加情報辞書version 2はrole/personを明示し、旧version 1はroleとして読み込む（読込みのみで上書きしない）。解析時の統合語彙と由来は共通JSONに記録し、後日編集された辞書で既存結果を自動変更しない。標準辞書だけを用いる生成はCLIの `--standard-only` を指定する。

## 3. 参加条件と不確実性

`parse_personnel_conditions.py` の `parse_number_spec()` は1〜10000の明示番号、カンマ列、昇順の閉区間を受理し、重複なしの昇順整数列にする。0・逆順・範囲外・不正値を受理しない。役割ごとの条件（例：`Example Person, piano #1-3, organ #4`）は相互に混同しない。条件の範囲が曖昧ならレビュー対象とする。

| 入力例・状態 | 保持する意味 |
| --- | --- |
| probably / possibly Example Person, piano | probable / possible、修飾の原表記 |
| unknown, trumpet | 不明の人物。名前を補わない |
| Person One or Person Two, trumpet | one_ofの代替候補。両方の参加にしない |
| 2 or 3 unknown, trumpet | 人数の範囲。架空の名前を作らない |
| unidentified musicians / and others | グループ・その他の記述。個人へ展開しない |
| グループ名＋including＋人物 | 所属・参加の記述と確実性を保つ。所属を外部検証済みにしない |
| グループと個人の複合表記 | componentsに分離。個人の役割をグループ全体へ適用しない |

処理は `parse_personnel_uncertainty.py`、`parse_personnel_alternatives.py`、`parse_personnel_mixed.py`、`parse_personnel_groups.py`、`parse_personnel_membership.py`、`refine_personnel.py` を参照。人数の範囲や所属、修飾範囲が不明なときは推測を加えない。所属の `membership_verified`、`membership_exhaustive` は資料内の記述だけから真にしない。明示クレジットや短時間の参加を示す注記を普通の確定参加へ変換しない。

## 4. 演奏者参照と関連付け

`jdl/linking/resolve_references.py` は掲載順に `same personnel` / `same session` の単独表記（末尾ピリオド、大小文字・空白の差を許容）を解決する。修飾付き参照・その他の参照は確定に使わない。

- 同一セッションでは直前の明示ブロックまたは参照の解決状態を使用する。先行状態がなく先頭ブロックである場合に限り、同一セクションの直前セッションが候補となる。セクション境界を越えない。連続参照は最初の明示ブロックを指す。未解決の状態を飛び越えて古い候補を採用しない。
- セッション間の `same personnel.` では見出しをNFC・casefold・空白正規化し先頭の `the ` を除いて比較する。原見出しは変更しない。見出し差、直前セッションの複数対象、セッション間の `same session.`、番号条件、引き継いだ要確認理由は、候補があれば `review_required`。候補なしは `unresolved`。`candidate` は資料に基づく参照候補である。
- `link_recording_personnel.py` はdirect、reference_candidate、review_required、unresolvedを区別する。明示ブロック・参照に従って範囲を切り替え、既存の演奏者セグメントを参照する。暗黙に次セッションへ持ち越さない。
- `link_personnel_conditions.py` は明示番号と直接関連付けされた表の範囲を利用する。重複番号はambiguous、部分一致はpartial_match、候補なしはunmatched、全一致はmatched。参照による番号条件の継承は自動確定しない。親座標の不一致・不存在を拒否する。

## 5. カタログ番号

番号は文字列であり、先頭ゼロ・英字・内部空白を維持する。レーベルの認識は `dictionaries/labels.json` と `parse_labels.py` に従う。`catalog_number_analysis.py` と `parse_catalog_numbers.py` は単一番号、`parse_catalog_qualifiers.py` は地域・注記を扱う。既知地域・注記と番号本体を分離し、未知表記を推測で既知扱いしない。

`parse_catalog_commas.py` は括弧内カンマと区切りカンマを区別し、全構成要素が妥当な場合のみ番号列を採用する。地域・注記を他の成分へ無条件に継承しない。`parse_catalog_slashes.py` は `catalog_slash_rules.json` のレーベル・地域・原識別子・スラッシュ種別に基づく規則を用いる。未登録規則を数字の形だけで展開せず、部分的根拠では番号を採用しない。根拠・候補・採用可否と媒体の外部確認を区別する。番号採用時も共通妥当性検証に失敗すれば採用しない。

`parse_catalog_numberless.py` は明示的番号なし（`identifier_kind=numberless`、`catalog_number_presence=explicitly_absent`）、`parse_catalog_title_references.py` は登録済みタイトル参照（`identifier_kind=title_reference`、`catalog_number_presence=unknown`）を区別する。いずれも架空の番号を生成しない。未知タイトル・疑問符付き・番号と特殊表記の混在は無条件に採用しない。

`validate_catalog_number.py` は登録済み正規レーベル名と番号の形を検査し、番号を黙って修正しない。

| 規則 | 判定対象 | 重大度 |
| --- | --- | --- |
| V01 | 欠落・不正な番号 | invalid |
| V02 | 数字なし | invalid |
| V03 | 未対応文字 | invalid |
| V04 | 不確実性表記 | review_required |
| V05 | 番号なし表記の混在 | review_required |
| V06 | 発売状態の混在 | review_required |
| V07 | 既知タイトル参照の混在 | review_required |
| V08 | 想定外レーベル | review_required |
| V09 | 記号の連続 | review_required |
| V10 | 末尾記号 | review_required |

invalidはreview_requiredより優先し、複数の所見を保持する。所見なしはaccepted。原表記・順序・重複を保持し、parsed_single、parsed_qualified、parsed_multiple、parsed_slashなどの解析状態を外部実在性の証明とみなさない。

## 6. リリース記述、録音側参照、文脈

`jdl/release/parse_release_lines.py` は抽出済みリリース記述を解析し、発売年（録音日とは別）をexact、qualified、decade、missing、not_applicable、unparsed等の状態として保持する。`early 2000s` は2000〜2009の年代範囲とearlyの修飾を保存し、具体年を捏造しない。`1955?` 等の修飾を保ち、不正な年・範囲・修飾の矛盾は検証する。

`parse_recording_releases.py` は空欄・ダッシュから架空の参照を作らず、セミコロン区切り（括弧内を除く）の順序を維持する。未知ラベル、未知スラッシュ、不均衡な括弧は推測で補完しない。番号なし・タイトル参照は特殊参照、unissuedは発売状態、rejectedは録音状態として区別する。

`resolve_release_context.py` は同一セッションの根拠を索引化し、すべての成分のラベル根拠が整合する場合に限って文脈を解決する。他セッション、部分的な根拠、競合ラベル、不適切な地域・注記付き根拠を採用しない。根拠の座標・原表記を保持し、入力を変更しない。

## 7. 収録先の候補・関連付け・統合

`jdl/linking/release_link_candidates.py` はラベル・番号、セッション、地域・注記の一致を区別する。候補状態はexact_unique、exact_multiple、session_unique、session_multiple、cross_session_only、unmatched。`link_recording_releases.py` は次のように採用と候補保持を分ける。

| 条件 | link_status |
| --- | --- |
| 同一セッションの完全一致が一意 | linked_exact |
| 同一セッションで候補一意、地域のみ片側欠落、注記一致 | linked_region_missing |
| 同一セッションのタイトル参照が一意 | linked_title_reference |
| 完全一致が複数 | review_multiple_exact |
| 番号なし候補が存在（1件でも） | review_multiple_numberless |
| タイトル参照が複数 | review_multiple_title_reference |
| その他の同一セッション候補 | review_session_candidates |
| 他セッション候補のみ | review_cross_session |
| 候補なし・解析保留等 | unmatched |
| 明示未発売 / 録音拒否 | release_status_only / recording_status_only |

採用する場合は候補1件のみ、要確認では候補を残し採用配列を空にする。状態だけの記述から架空の候補を作らない。未関連付けの特殊リリースも維持する。`integrate_recording_releases.py` は録音・参照・番号の原資料座標でリンクを統合し、重複・欠落・親座標・原記述の不一致を拒否する。逆引きは採用候補だけでなく要確認候補も保持する。`restore_original_recording()` と共通JSONの再構築は統合前の構造化データの復元を目的とする。

## 8. 検証と変更時の注意

解析の仕様変更では、原文・座標・順序・件数・入力の非変更性・同一条件での再現性、候補の採用根拠、既存成果物の復元可能性を確認する。`tests/test_personnel.py`、`test_role_dictionary.py`、`test_catalog_parsing.py`、`test_catalog_validation.py`、`test_release_parsing.py`、`test_release_linking.py`、`test_common_json_*.py` と `test_search.py` が関連する公開検証を担当する。実行方法は [開発者ガイド](../README.md) を参照する。

合成例・恒久テストはすべての資料の認識を保証しない。未解析や要確認は研究情報として残し、検証のために不確実な解釈を確定しない。未知の形式への対応、原資料の歴史的正確性、第三者資料の権利は別途判断する。
