# 共通JSON仕様

## 1. 適用範囲とバージョン

共通JSONは原資料の記述とその解析結果を、資料・版・原資料内の出現位置・参照関係とともに保持する。原資料の史実の外部検証や、HTML元バイト列の再生成を行う形式ではない。[アーキテクチャ](../design/architecture.md) の設計原則と [解析仕様](parsing.md) を併せて参照する。

構造の正本は `common_json/schema.py` が選択する次の実行時JSON Schema（Draft 2020-12）。ソフトウェアのバージョン、識別子符号化、SQLite物理スキーマは別管理である。

| schema_version | 実行時スキーマ | 互換性・拡張 |
| --- | --- | --- |
| 0.1.0 | [common-json.schema.json](../../common_json/schemas/common-json.schema.json) | 基礎形式。辞書スナップショットを必須としない |
| 0.2.0 | [common-json-0.2.0.schema.json](../../common_json/schemas/common-json-0.2.0.schema.json) | 役割辞書スナップショット必須、付加情報辞書snapshot_version 1は任意 |
| 0.3.0 | [common-json-0.3.0.schema.json](../../common_json/schemas/common-json-0.3.0.schema.json) | 現行の通常生成。役割辞書とscope付き付加情報辞書snapshot_version 2、人物付加情報・部分解析 |

`generate_document()` は現行辞書のスナップショットを渡して通常0.3.0を生成する。`transform_review()` は辞書スナップショットの有無・版に応じてバージョンを決める。旧形式の構造・検証・完全スコープの再構築経路を維持し、DB登録は対応形式を明示確認する。旧成果物に新仕様の人物付加情報などが備わっているとは限らない。既存の成果物・スナップショットを自動変換・再書込みしない。

## 2. 資料、スナップショット、コレクション

`SourceConfig` で資料キー・名称・主体・原資料パス・URLを指定する。原資料のバイト列のSHA-256とサイズを版情報に保持する。現行CLIは任意の対応形式のローカルHTMLと明示メタデータを入力にする。主体はartistまたはlabelの資料上の情報であり、人物の外部同定を意味しない。部分変換APIでは主体情報が空の場合もある。

共通JSONのルートには17コレクションと5補助項目が必須となる。

| コレクション | 意味・責務 |
| --- | --- |
| `sources` | 資料文書の識別・名称 |
| `source_snapshots` | 元バイト列のハッシュ・サイズ・出典・親資料 |
| `subjects` | 資料が扱う主体 |
| `sessions` | 原資料の見出し単位 |
| `metadata_blocks` | セッション内の原資料ブロック |
| `recording_tables` | 録音表と文脈候補 |
| `recordings` | 原資料の録音行 |
| `personnel_segments` | 演奏者記述の解析単位 |
| `personnel_references` | 演奏者・セッション参照記述 |
| `personnel_links` | 録音表と演奏者情報・文脈の関連 |
| `personnel_conditions` | 演奏者の明示番号条件 |
| `personnel_condition_links` | 条件に基づく録音への関連 |
| `reference_impacts` | 参照による条件・関連への影響 |
| `release_statements` | リリース記述 |
| `release_identifiers` | カタログ番号等の識別情報 |
| `recording_release_references` | 録音側の収録先参照 |
| `recording_release_links` | 候補・関連付け・派生情報の出現記録 |

補助項目：`schema_version`、`identifier_encoding_version`、`manifest`、`quality`、`extensions`。`manifest.dataset_scope` は入力データセットの範囲を記録し、`quality.collection_counts` は配列の実件数と照合する。現行の完全変換・独立検証・再構築は単一資料・単一スナップショットを対象とする。

## 3. 24データセットと変換・復元

コレクションはデータセットと1対1ではない。`common_json/adapters/jazzdisco.py` の `build_datasets()` が生成し、`common_json/domains/derived/review.py` の `SCOPE` が完全スコープを構成する。責務のまとまりは次のとおり。

| 領域 | データセット（名称は実装準拠） |
| --- | --- |
| セッション・録音（4） | `sessions`、`metadata`、`recording_tables`、`recordings` |
| 演奏者（6） | `personnel`、`references`、`personnel_links`、`personnel_conditions`、`condition_links`、`reference_impacts` |
| リリース・関連付け（9） | `release_lines`、`parsed_release_lines`、`release_identifiers`、`generated/recording-catalog-entries`、`generated/release-catalog-entries`、`generated/special-references`、`generated/link-candidates`、`generated/numbered-links`、`generated/special-links` |
| 派生情報（5） | `generated/integrated-recordings`、`generated/release-reverse-index`、`generated/review-required-links`、`generated/review-required-recordings`、`generated/unlinked-special-releases` |

元記述・順序・重複・入れ子の構造を維持し、共有フィールドの不一致を上書きで解消しない。変換は既存の解析実装を再利用し、`common_json/domains/` の各領域が共通表現への配置と逆変換を担当する。入力データセットのほか、録音側解析結果をリリース関連の変換に使用する。

`reconstruct()` は完全24データセットのスコープ、単一資料・版、識別子、座標、件数、統合リンクの証拠を確認する。統合リンクは元のリンク出現と一対一に照合し、欠落、重複利用、未使用を拒否する。部分変換の結果を完全データとして再構築しない。逆引き・要確認録音・未関連付け特殊リリースも復元対象である。原資料HTMLの元バイト列は別に保存する。

## 4. 識別子と出現位置

符号化の正本は `common_json/identifiers.py` の `REGISTRY`、`identifier()`、`decode()`。形式は `jdl:v1:<namespace>:<component>...`。UTF-8のパーセント符号化を用い、区切り文字と構成要素を区別する。空成分、非正規の符号化、未知名前空間、誤った型・要素数を拒否する。座標整数は正の整数で先頭ゼロなし。ハッシュは小文字16進64桁。

次表は主要名前空間の成分順（D=資料キー、H=原資料SHA-256、S=資料上のセッションID、B=ブロック、T=表、R=行、G=人物セグメント、C=条件、L=リリース行、P=識別子、F=録音側参照、N=カタログ番号位置）。詳細な座標対応は `references.py` と各領域変換を参照する。

| 名前空間 | 成分順 |
| --- | --- |
| `source_document` | D |
| `source_snapshot` | D H |
| `subject` | D 主体キー |
| `session` | D H S |
| `metadata_block`、`personnel_reference` | D H S B（名前空間で区別） |
| `recording_table`、`personnel_link` | D H S B T |
| `recording` | D H S B T R |
| `personnel_segment` | D H S B G |
| `personnel_condition`、`personnel_condition_link` | D H S B G C |
| `release_statement` | D H S B L |
| `release_identifier` | D H S B L P |
| `release_catalog_number` | D H S B L P N |
| `recording_release_reference` | D H S B T R F |
| `recording_catalog_number` | D H S B T R F N |
| `recording_release_link` | 種別（numbered/special） D H S B T R F（numberedの場合はNも） |
| `reference_impact` | 条件ID、人物リンクID |
| `candidate_association` | 録音側リンクID、種別、収録先側の番号IDまたは識別子ID |

論理IDとデータセット内の出現位置は別である。候補や派生情報は同一論理IDを複数の出現として参照することがある。`origin.dataset` と `origin.positions` は出現の由来を示す（位置は配列の0始まり、資料内座標の1始まりと別）。正当な多重性を単純なIDの重複排除で消さない。親子関係、スナップショット、セッション・表・行の整合を確認し、欠損した参照を別スナップショットの同名・同番号で埋めない。

## 5. 意味上の制約

- 録音行は資料上の記述であり、楽曲作品、テイクの歴史的な同一性とは別。原資料の複数行を自動統合しない。検索時の録音グループは永続コレクションを追加しない。
- 人名・別名・グループ・役割・参加条件・不明・代替を区別する。人物候補を同時参加に変換せず、番号条件を根拠なく継承しない。人名表記だけで人物の実体を同定しない。
- リリース記述・カタログ番号・番号なし・タイトル参照・未発売・録音状態を区別する。番号付きと特殊リンクでは対象・採用規則が異なる。採用、要確認、状態情報のみを混同せず、採用は外部実体の検証ではない。
- `external_identity_verified`、`physical_release_verified`、`recording_assignment_verified` は独立した検証フラグであり、資料内の関連付けや形式検証だけから真にしない。要確認録音は要確認リンク以外の全リンクも保持する。
- 欠落、null、空文字列、空配列、空オブジェクト、false、数値0、原資料の記号は異なる。任意フィールドであることは存在する情報の削除を許すものではない。原資料の抽出文字列・再シリアライズHTMLと元のファイルは別に扱う。

## 6. 辞書スナップショットと部分解析

`extensions.role_dictionary` は標準・利用者の役割辞書、`extensions.modifier_dictionary` は付加情報辞書の由来を記録する。各 `standard`、`user`（存在しない場合は `present: false`）の辞書内容・版・ハッシュと、統合辞書の `effective_sha256` を保持する。`raw_sha256` は元辞書ファイルの由来、`sha256` は正規化した内容のハッシュ、`effective_sha256` は統合語彙のハッシュであり、相互に同じ意味ではない。元ファイルの全バイト列を埋め込む契約ではない。検証は保存された辞書内容を基礎に行い、現在の利用者辞書の変更を過去の成果物へ自動適用しない。

0.3.0では付加情報のrole/person scopeを区別し、人物に適用した `person_modifiers`（name、modifier、text_raw）を明示的な別名と独立に保持する。`parsed_partial` は明確な単一人物・既知役割と未解決断片の原文・理由を維持する。曖昧な複数人物や条件の割当を推測で確定しない。辞書内容の再現と原資料全体の史実の正確性は別である。

## 7. 生成・独立検証・決定性

生成入口 `generate_document()`、完全変換 `transform_review()`、独立検証 `validation.validate()`、再構築 `reconstruct()` は責務を分離する。構造検証は実行時スキーマに従い、独立検証は変換・復元を呼ばず、次の意味的な整合性も確認する。

| 検証 | 主な実装 |
| --- | --- |
| 名前空間、正規形式、IDと座標・一意性 | `validation/identifiers.py` |
| 参照先、所属、親子関係 | `validation/references.py` |
| リンク・候補・派生出現位置 | `validation/link_occurrences.py` |
| 採用・要確認等の集計、逆引き | `validation/link_summaries.py` |
| 単一版、件数、辞書ハッシュ、条件・レビュー位置 | `validation/__init__.py` |

`serialization.canonical()` はキーをソートし配列順序を維持、2空白インデントと末尾改行でUTF-8互換のJSON文字列を生成する。非有限数・循環参照・非文字列キー・非JSON型を拒否する。`check()` はこの表現によって型を区別して照合する。CLIは既存の出力を上書きせず、入力HTMLの生成前後のバイト列を照合する。DB登録は元のJSONテキストのバイト同一性も重視する。

実行時のスキーマ、変換・復元、検証は相互補完であり、一つの成功を全体の正確性の保証とみなさない。今後の仕様変更は既存データの可逆性、参照・順序・意味、旧版との互換性に及ぼす影響を明示し、[開発者ガイド](../README.md) の関連テストで検証する。
