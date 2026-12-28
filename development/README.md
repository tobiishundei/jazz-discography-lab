# 開発者ガイド

jazz-discography-lab（JDL）は取得済みのディスコグラフィーHTMLから、由来と不確実性を維持した研究データを生成するLinux向けローカルソフトウェアです。製品概要と利用者の導入手順は [README](../README.md) と [インストールガイド](../docs/installation.md) を参照してください。

## 1. 開発環境の準備

公開ソースのルートで作業します。Git、uv、Pythonが必要です。`pyproject.toml` のPython要求は3.14以上、`.python-version` の固定版は3.14.11です。実行時依存は `uv.lock` に従います。利用者向け管理ランタイムの固定構成（uv 0.13.15、Python 3.14.11、SQLite 3.55.0、OpenSSL 3.5.10）と、開発環境で使うシステムのライブラリは区別してください。別環境の適合性は実行結果で確認し、未検証環境を対応済みとはみなしません。

```bash
uv sync --locked --no-install-project --no-build
uv run --locked --no-sync python --version
uv run --locked --no-sync python -c 'import sqlite3, ssl; print(sqlite3.sqlite_version); print(ssl.OPENSSL_VERSION)'
uv run --locked --no-sync -m common_json --help
```

初回の環境構築には依存パッケージの取得が必要になる場合があります。`--no-sync` は準備済み環境を使用する指定です。依存変更を目的としない作業でロックを更新しないでください。研究資料のダウンロード、既存研究DB、利用者用インストールは開発の必須条件ではありません。

## 2. コードと仕様を調べる

| 対象 | 実装・参照先 |
| --- | --- |
| 全体の責務、保存・検索・Web UI・終了 | [アーキテクチャ](design/architecture.md) |
| データ構造、識別子、変換・検証・再構築 | [共通JSON仕様](specifications/common-json.md)、`common_json/` |
| HTML抽出、演奏者・参加条件、辞書、カタログ・収録先 | [解析仕様](specifications/parsing.md)、`jdl/extraction/`、`jdl/personnel/`、`jdl/catalog/`、`jdl/release/`、`jdl/linking/` |
| アルバムのページの解析、照合、アルバム用DB | `jdl/album_research/`、`tests/test_album_*.py` |
| アルバムのJSON書き出し | [アルバム書き出し形式](specifications/album-export.md)、`jdl/album_research/export.py` |
| 音源研究DB、画像・バックアップ・外部起動 | `jdl/media_research/`、`tests/test_media_*.py`、`tests/test_artwork_research.py` |
| ローカル研究ライブラリ、SQLite | `jdl/paths.py`、`jdl/storage/`、`jdl/source_archive.py` |
| 検索・集計・詳細 | `jdl/search/` |
| Web UI、日英翻訳、操作状態 | `jdl/web/` |
| 導入・世代管理・起動・更新・削除 | `installer/`、`launcher/`、`install.sh`、`uninstall.sh` |
| 配布定義と構築 | `development/distribution/user-manifest.json`、`development/tools/build_user_distribution.py`、`installer/allowed.py` |
| 自動テスト | `tests/` |

`dictionaries/` は標準解析資源です。実験のための利用者辞書、HTML、DB、作業ログ、生成結果をソースやGitへ混入させないでください。`.work/`、`library/` 等はローカルの作業・研究領域として区別します。テストデータは権利上公開可能な合成データを優先します。

## 3. 共通JSONの生成・検証・再構築

対応する形式のローカルHTML（構造は[解析仕様](specifications/parsing.md)）を自分で用意してください。以下は架空の資料メタデータによる例です。`html` の値は実際の入力ファイルに変更します。URLは出典の記録であり取得先ではありません。

```bash
html=/path/to/discography.html
mkdir -p .work/exports &&
out=$(mktemp -d .work/exports/common-json.XXXXXX) &&
uv run --locked --no-sync -m common_json generate \
    --html "$html" \
    --document-key sample-discography \
    --name "Sample Discography" \
    --subject-key sample-artist \
    --subject-name "Sample Artist" \
    --subject-type artist \
    --source-url https://example.invalid/discography/ \
    --standard-only \
    "$out/common.json" &&
uv run --locked --no-sync -m common_json validate "$out/common.json" &&
uv run --locked --no-sync -m common_json reconstruct "$out/common.json" "$out/restored.json"
```

- `generate` は明示されたHTMLとメタデータを使用し、取得済みファイルの内容を変更しません。固定資料名を指定する旧式の入口はありません。キーは小文字ASCII英数字と単一の区切りハイフンで最大100文字、名称は前後空白を除いて1〜300文字、主体種別は `artist` または `label`、URLは認証情報のないHTTP/HTTPSを指定します。
- `--standard-only` は利用者辞書を使わず標準辞書だけで生成します。指定しない場合は実行環境の利用者辞書も適用されます。
- `validate` と `reconstruct` は原資料を読み直しません。再構築は24の構造化データセットの復元であって、元HTMLの再生成ではありません。出力先は新規ファイルのみです。親ディレクトリは事前に作成し、書込み失敗時の不完全なファイルは確認してから扱います。

## 4. 独立した開発用ライブラリでWeb UIを確認する

次は前節の生成に成功した場合の例です。同じシェルで実行し、新規の作業領域だけを使用します。通常利用者の研究ライブラリを指定しないでください。

```bash
mkdir -p .work &&
sandbox=$(mktemp -d "$PWD/.work/dev-library.XXXXXX") &&
mkdir -p "$sandbox/library" &&
export JDL_MODE=development &&
export JDL_LIBRARY_ROOT="$sandbox/library" &&
export JDL_CONFIG_ROOT="$sandbox/config" &&
export JDL_CACHE_ROOT="$sandbox/cache" &&
export JDL_STATE_ROOT="$sandbox/state" &&
db="$JDL_LIBRARY_ROOT/jazz-discography-lab.sqlite3" &&
uv run --locked --no-sync -m jdl.storage --db "$db" init &&
uv run --locked --no-sync -m jdl.storage --db "$db" import "$out/common.json" &&
uv run --locked --no-sync -m jdl.storage --db "$db" status &&
uv run --locked --no-sync -m jdl.web --mode development --library-root "$JDL_LIBRARY_ROOT" --port 17565
```

ブラウザーで `http://127.0.0.1:17565/` を開きます。ポートが使用中なら別の空きポートを指定します。Web UIの終了操作、または起動したターミナルでのSIGINTで終了します。ブラウザーを閉じるだけでは終了しません。上記の環境変数は開発用シェルだけに適用してください。

SQLiteのCLIは `init`、`status`、`sources`、`import`、`snapshots`、`documents`、`activate` を提供します。引数は `uv run --locked --no-sync -m jdl.storage --help` および各サブコマンドの `--help` で確認してください。`activate` は明示した登録資料の使用中解析結果を切り替える操作です。移行・バックアップ・復旧は [メンテナンスガイド](../docs/maintenance.md) の制約も確認してください。

## 5. テストと変更時の確認

プロジェクトルートで実行します。公開テストは非公開資料や既存の研究環境に依存しない構成です。

```bash
uv run --locked --no-sync python -B -m unittest discover -s tests -v
```

変更範囲が限定される場合は、例えば次のように関連ファイルを選択できます。

```bash
uv run --locked --no-sync python -B -m unittest discover -s tests -p 'test_common_json_*.py' -v
uv run --locked --no-sync python -B -m unittest discover -s tests -p 'test_personnel.py' -v
```

| テストファイル（`tests/` 配下） | 確認対象 |
| --- | --- |
| `test_common_json_cli.py`、`test_common_json_foundation.py` | 明示入力、CLI境界、決定的表現、識別子・構造 |
| `test_common_json_conversion.py`、`test_common_json_reconstruction.py`、`test_common_json_relationships.py`、`test_common_json_validation.py` | 変換、復元、参照、独立整合性検証 |
| `test_personnel.py`、`test_role_dictionary.py` | 人物・条件・参照、辞書と互換性 |
| `test_catalog_parsing.py`、`test_catalog_validation.py` | カタログの解釈・妥当性 |
| `test_release_parsing.py`、`test_release_linking.py` | 収録先の解釈、候補、関連付け、復元 |
| `test_search.py` | 検索・Web UI・表示・操作・進捗・終了の関連検証 |
| `test_storage.py`、`test_storage_cli.py`、`test_storage_import.py`、`test_storage_management.py` | DB、登録、管理、CLI、保全 |
| `test_full_backup.py` | 一括バックアップの内容・検証・失敗時の保全・既存コマンドでの復元 |
| `test_installer.py` | 導入・管理操作の安全性 |

`tests/common_json_fixtures.py` は共通JSON試験用データを提供します。試験を通すために原記述や期待値を安易に変更しないでください。変更時は正常系、異常系、影響のある境界条件、回帰を確認し、実行対象・環境・結果を記録します。合成テストの成功、実資料での検証、実機画面操作、実際の導入成功を区別してください。

Web UI変更では日英翻訳のキーと書式変数、共通テンプレート、原資料の表示、狭い画面、キーボード操作、管理操作の確認・保護条件を検査します。研究資産の書込みを伴う試験は独立環境で行います。

## 6. 利用者用配布物の構築

配布ツールはGitの `HEAD` と管理対象を必要とします。Git履歴のない展開コピーや利用者用ZIPでは使用しないでください。

```bash
uv run --locked --no-sync -m development.tools.build_user_distribution --check
uv run --locked --no-sync -m development.tools.build_user_distribution
```

`--check` は収録定義・許可リスト・対象ファイルの整合性検査で、正式ビルドの成功を意味しません。通常のビルドはCLEANなGit作業ツリーと確定コミットの内容一致を要求します。`--development-build` は開発中の候補を扱う明示オプションであり、正式配布には使用しません。出力は既定で `.work/distribution/` 内の新規作業領域に作成されます。

マニフェストは利用者用配布の収録範囲を定義します。インストーラーの許可リストと実ファイルの集合を一致させ、配布対象外の開発文書・テスト・研究資産・作業記録を含めません。ZIP内の `distribution-info.json` はソースコミット、構成、ファイルサイズとSHA-256等を記録します。配布物の構築、導入・動作確認、外部公開は別の確認です。

## 7. 変更・貢献の方針

公開リポジトリでの不具合報告・変更提案はIssues・Pull Requestsを基本とします。再現手順、環境、期待結果と実結果、変更理由、影響範囲、検証結果を添えてください。第三者の原資料、研究DB、個人設定、秘密情報や私的ログを投稿しないでください。再現例は可能な限り合成します。

設計の意味やデータ互換性を変更する場合は、先に理由と影響を明確にし、仕様・実装・既存の検証を整合させてください。ソフトウェアはApache-2.0です。第三者資料や辞書等の取り扱いは [データ管理方針](../DATA_POLICY.md) と [第三者権利表示](../THIRD_PARTY_NOTICES.md) を参照してください。
