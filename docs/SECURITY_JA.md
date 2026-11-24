# GitHub登録前のデータ保護

## コミット対象

このリポジトリの設計用Markdown、JSONインベントリ、静的バリデータ、最小単体試験、CI定義のみ。

## コミット禁止

- T35原本ZIP、Rxx ZIP、pytest詳細ログ、ユーザー別利用履歴、社内契約情報、証跡スクリーンショット
- Azure/GitHubトークン、パスワード、証明書秘密鍵、接続文字列、`.env`、`.tfvars`、`terraform.tfstate`
- 実運用サブスクリプションID・テナントID・内部FQDN・IPアドレス・個人情報を含む設定

`.gitignore`は保険であり、**ファイル内容のレビューを代替しない**。`git status --short` と `git diff --cached --check` を確認すること。意図しないファイルが含まれる場合はPushしない。

## GitHub権限

- Private repoを既定値。将来の公開は独立承認。
- `main`への変更はできればPR/2人レビューで運用。
- GitHub Actionsの権限は `contents: read` だけにする。
- 本番操作は当初CIに実装しない。GitHub ActionsにAzure秘密鍵を追加しない。

## GitHub連携の制限

ChatGPTのGitHub接続は既存リポジトリへの書込みを支援できるが、今回使用可能な連携に新規リポジトリ作成操作はない。この配布物はWSLの`gh` CLIを使ってPrivateリポジトリを新規作成し初回Pushを行う。
