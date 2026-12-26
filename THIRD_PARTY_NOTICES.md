# Third-Party Notices — 第三者資料・ライセンス表示

## 1. 適用範囲

jazz-discography-labのライセンス付与権限がある独自成果物にはApache License 2.0を適用します（[LICENSE](LICENSE)）。第三者の資料、コード、データ、ライブラリの権利条件を上書きするものではありません。出典を維持し、原資料と解析・推定・独自判断の由来を区別します。ソフトウェアとデータの公開は別に判断します。

## 2. 外部資料

JDLはJazz Discography Project（https://www.jazzdisco.org/）の資料を参照した研究・開発を行っています。Charlie Parker Discography（https://www.jazzdisco.org/charlie-parker/discography/）を含む資料を検証に利用した実績があります。本プロジェクトは同サイトの公式プロジェクトではありません。カタログ番号、レーベル、リリース等の調査では別の外部資料を参照する場合があります。

参照元の権利条件（各サイトの表示・利用条件に従います）：

- Jazz Discography Project: GNU Free Documentation License 1.3以降（https://www.jazzdisco.org/、https://www.gnu.org/licenses/fdl-1.3.html）。外部文書の保護される表現に適用される条件であり、独立したJDLのコードに一律適用されるものではありません。
- Miles Ahead（Peter Losin）: Creative Commons Attribution-NonCommercial-ShareAlike 4.0（https://www.plosin.com/MilesAhead/BirdDisco.aspx、https://creativecommons.org/licenses/by-nc-sa/4.0/）。同サイトの対象著作物の条件です。
- Discogs: APIのCC0対象データと制限対象データを区別します（https://support.discogs.com/hc/en-us/articles/360009334593-API-Terms-of-Use）。ウェブページ由来の情報にAPIの条件が自動的に適用されるとはみなしません。

原資料・第三者由来の情報の権利は各権利者に帰属します。出典の表示は、取得・利用・保存・再配布の許諾を得たことを意味しません。利用者用配布物に原資料HTMLや研究DBを含めません。

## 3. 辞書・テスト資産

| 資産 | 用途 |
| --- | --- |
| `dictionaries/roles.json` | 楽器・役割の分類 |
| `dictionaries/modifiers.json` | 楽器・役割、人物に付随する表記 |
| `dictionaries/labels.json` | レーベル識別 |
| `dictionaries/catalog_slash_rules.json` | カタログ番号解析と根拠情報 |
| `tests/fixtures/catalog_slash_rules_v1.json` | 旧版ルールの回帰確認（開発者向け） |

標準辞書は解析用の語彙、カタログ番号に関する事実情報、独自の分類・解析規則と出典記録を扱います。テストは合成入力を優先し、実際のカタログ番号等が検証対象である場合はその意味を保ちます。辞書・フィクスチャ・テストコードには独自規則と外部資料由来の情報が混在する場合があります。由来・権利条件・必要な出典と公開可能範囲を個別に確認します。テスト用であることやGit管理されていることは再配布許諾を意味しません。

## 4. Python依存関係

直接依存は `pyproject.toml`、固定版は `uv.lock` で管理します。以下は既存のライセンス確認記録から現行の固定依存関係・ビルド定義に対応する項目を選択したものです。主要ライセンス識別子を示しますが、各配布物の正式なライセンス本文・著作権表示・NOTICEに代わるものではありません。公開前に対象配布物の表示・権利条件を確認します。

| Package | Version | License | Category |
| --- | --- | --- | --- |
| beautifulsoup4 | 4.15.0 | MIT | Runtime direct |
| Flask | 3.1.3 | BSD-3-Clause | Runtime direct |
| jsonschema | 4.26.0 | MIT | Runtime direct |
| lxml | 6.2.1 | BSD-3-Clause | Runtime direct |
| Pillow | 13.0.0 | MIT-CMU | Runtime direct |
| Werkzeug | 3.1.9 | BSD-3-Clause | Runtime direct |
| attrs | 26.1.0 | MIT | Runtime transitive |
| blinker | 1.9.0 | MIT | Runtime transitive |
| click | 8.5.1 | BSD-3-Clause | Runtime transitive |
| itsdangerous | 2.2.0 | BSD-3-Clause | Runtime transitive |
| Jinja2 | 3.1.6 | BSD-3-Clause | Runtime transitive |
| jsonschema-specifications | 2025.9.1 | MIT | Runtime transitive |
| MarkupSafe | 3.0.4 | BSD-3-Clause | Runtime transitive |
| referencing | 0.37.0 | MIT | Runtime transitive |
| rpds-py | 2026.9.1 | MIT | Runtime transitive |
| soupsieve | 4.1.4 | MIT | Runtime transitive |
| typing-extensions | 4.16.0 | PSF-2.0 | Runtime transitive |
| setuptools | 84.2.1 | MIT | Build |

外部実行時依存は17パッケージ（直接6、間接11）、setuptoolsはビルド用です。現行の依存定義に含まれない過去の研究専用依存は本表の対象外です。

### lxmlの構成要素

lxmlの配布形式・ビルド条件により、別の権利条件を持つコード・ライブラリが含まれる場合があります。既存のライセンス関連文書にはlibxml2、libxslt、libexslt（MIT）、zlib（Zlib）、libiconv（LGPL-2.1）、CPython由来コード、ElementTree由来コード等の記載があります。すべてが対象のLinux wheelに含まれるとは断定しません。実際のリンク・組み込み構成と必要な表示は対象配布物に即して確認します。

### Pillowの構成要素

Pillow 13.0.0のインストール済み配布メタデータのライセンス識別子は MIT-CMU です。利用するwheelによって画像コーデックなど別条件の構成要素が含まれます。実際に導入するwheelのLICENSE・NOTICE等を確認し、利用者用ZIPにはライブラリそのものや画像資産を同梱しません。

## 5. 実行基盤

| 構成要素 | 固定版・確認値 | 主な権利条件（参考） |
| --- | --- | --- |
| CPython | 3.14.11 | PSF License、同梱構成要素の個別条件 |
| uv | 0.13.15 | MIT / Apache-2.0（選択式） |
| SQLite | 3.55.0 | Public Domain（本体） |
| OpenSSL | 3.5.10 | Apache-2.0 |

CPythonとuvはインストーラーが使用する固定版、SQLiteとOpenSSLは検証した固定実行環境での確認値です。実行基盤配布物の全ライセンス原文・通知を監査済みという意味ではありません。

## 6. 配布と確認

ソースコードと依存関係定義を配布し、外部依存は利用者環境で取得する構成を基本とします。インストール済み依存ライブラリ、専用ランタイムや仮想環境は利用者用ZIPに同梱しません。バイナリや実行環境を同梱する方式へ変更するときは、その構成に応じた権利条件・通知を確認します。

一般公開・再配布前には、独自成果物と第三者由来の情報、辞書・テスト資産の由来、外部資料・生成データの利用条件、依存関係の表示、公開されるGit履歴を確認します。未確認の権利条件を公開許諾として扱いません。必要なライセンス本文、著作権表示、NOTICE等を維持します。

本書に記載した情報は新たな利用許諾を付与しません。第三者の正式なライセンス条件を参照してください。

[データ管理方針](DATA_POLICY.md) / [README](README.md) / [LICENSE](LICENSE)
