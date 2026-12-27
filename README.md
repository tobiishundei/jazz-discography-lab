# jazz-discography-lab

Jazz Discography Lab (JDL) is a local research tool for Linux that turns saved jazz discography HTML into searchable session, recording, and personnel data while preserving source references and uncertainty. The web interface supports Japanese and English.

JDLは、保存したジャズのディスコグラフィー資料を解析し、録音セッション・録音・人物を資料横断的に検索できるローカル研究ツールです。原資料の記述・由来・不確実性を保ちながら、自分の研究ライブラリを構築できます。

## 主な機能

- 保存したHTMLの解析、確認後のSQLiteへの登録、原資料コピーの任意保管
- 録音セッション・録音・人物の検索と詳細参照、参加条件・収録先・参照元の確認
- 解析履歴の保存、使用する解析結果の明示的な切替、利用者辞書による解析の改善
- 発売盤・収録トラック・音源参照・ジャケット画像を独立した音源研究ライブラリで管理
- 録音・セッション検索と連動する発売盤ギャラリー、ローカル音源やSpotify等の外部アプリへの明示的な起動
- 日本語・英語UI、ライト・ダークテーマ、デスクトップ起動、DBバックアップ

## はじめる

Linux（x86_64）のUbuntu・Fedora向けです。一般ユーザーとして、システムPython 3.10以上、Bash、curl、対応ブラウザーを用意してください。専用Python 3.14.11とuvはインストーラーが構築します。対応条件と実機検証範囲は[インストールガイド](docs/installation.md)を参照してください。

信頼できる提供元から利用者用ZIPを入手し、SHA-256を照合して新しいディレクトリへ展開します。展開先で、事前確認が成功した場合のみ導入してください（sudo不要）。

```bash
bash install.sh --check --lang ja
bash install.sh --lang ja
```

アプリケーション一覧から「Jazz Discography Lab」を起動し、ホームの案内に従って保存済みHTMLを解析・登録します。ブラウザーのタブを閉じるだけではJDLは終了しません。「JDLを終了」を利用してください。

## ドキュメント

| 利用者向けガイド | 内容 |
| --- | --- |
| [インストール](docs/installation.md) | 導入、起動、停止、保存場所 |
| [使い方](docs/user-guide.md) | 資料登録、検索、辞書、解析履歴、音源研究・発売盤ギャラリー |
| [メンテナンス](docs/maintenance.md) | 更新、削除、バックアップ、復旧、移行 |
| [トラブルシューティング](docs/troubleshooting.md) | 問題の確認と対処 |

開発に参加する場合は、ソース一式に含まれる `development/README.md` が入口です。開発環境の構築、テスト、設計・仕様、貢献方法を案内します。開発者向け文書は利用者用ZIPには含まれません。

## 研究データと制約

JDL 0.2.9は、Jazz Discography Project形式の保存済みHTMLを中心としたローカル研究環境です。未検証資料の解析品質や原資料の歴史的正確性は保証しません。関連人物や録音の候補を確定情報とせず、原資料と照合してください。同一人物・同一録音の自動統合、音源・画像の自動取得、外部資料の自動取得、PC間自動同期、外部ネットワーク公開は提供しません。

音源の同一性は利用者が判断します。原資料の解析結果を改変せず、発売盤や画像、音源への参照を独立して保持します。JDLは音楽プレーヤーではなく、Spotify API・認証やストリーミング再生を内蔵しません。音源ファイルを移動・複製・改変しません。

原資料、研究DB、登録画像・音源は配布物に含みません。資料管理のDBバックアップとは別に、音源研究ライブラリのバックアップを作成できます。HTML、利用者辞書、元画像や音楽ファイルは別途保全してください。[データ管理方針](DATA_POLICY.md)を参照してください。

## ライセンス

ライセンス付与権限のある独自成果物にはApache License 2.0を適用します（[LICENSE](LICENSE)）。外部資料、第三者由来データ、依存ライブラリにはそれぞれの権利条件が適用されます。[第三者資料・ライセンス表示](THIRD_PARTY_NOTICES.md)を参照してください。
