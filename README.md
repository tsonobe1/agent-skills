# Agent Skills

スキルを一元管理し、Codex・Claude・Grok Buildへ配布するリポジトリです。
既存スキルは`skills/`、公式pstackは`vendor/pstack/`で管理します。
pstackは実行環境ごとの呼び出し方を付けたコピーを生成し、各ツールからリンクで読みます。

Macを買い替えた方は、[新しいMacでCodex環境を復元する](#新しいmacでcodex環境を復元する)をご覧ください。

```text
Codex: ~/.codex/skills/<name>   -> このリポジトリの skills/<name>
Claude: ~/.claude/skills/<name> -> このリポジトリの skills/<name>
Grok: ~/.grok/skills/<name>     -> このリポジトリの skills/<name>
```

pstackのリンク先は`.generated/pstack/<host>/skills/<name>`です。
同じ名前のMatt版は`matt-tdd`・`matt-teach`へ改名し、ほかのMatt版も残しています。
通常はpstackの`poteto-mode`を使い、Matt版と重複するローカルの進行手順は明示的に選びます。
既存スキルは保持し、自動選択とpstackの追加必須工程から外しています。
Codexがプラグインの名前空間を付ける場合は`$pstack:poteto-mode`、
フラットな名前を表示する環境では`poteto-mode`を選びます。

## Codexで指摘を次の作業に引き継ぐ

[feedback-ledger の導入と更新](codex/feedback/README.md)は任意です。
`./scripts/sync-live.sh --feedback` でCodex専用スキルと実行ファイルだけを配布します。
判断の履歴、フックの有効化と信頼設定は各端末で管理します。

## pstackの管理

公式`cursor/plugins/pstack`の0.15.49、commit
`4d5593ed7f5d978ab643800443aad3d8c131d289`を取り込んでいます。
取得元・各ファイルのhashは`pstack-source.json`、MITライセンスは
`vendor/pstack/LICENSE`に保存しています。公式ソースは直接編集せず、
実行環境の違いは`runtime-templates/`で管理します。

pstackが計画・設計・実装・テスト設計・レビュー・PRの進行を決めます。
Ugenなどの対象repoは、仕様・実行コマンド・検証と統合の合否条件・安全な終了処理の正本です。
生成した各スキルとworkerは、この実行契約を先に読みます。
文章は本人の指定と対象repoのテンプレートに合わせます。
モデルはその環境で使えるものを選び、利用できないvendorや未確認の実操作を
実施済みと扱いません。model設定・権限・自動運転hookは自動変更しません。

配布前の確認と反映:

```sh
./scripts/sync-live.sh --check
./scripts/sync-live.sh
python3 scripts/check-codex-discovery.py
```

`--check`は生成計画と全配布先を確認し、利用中の生成物とリンクを変更しません。
管理記録とリンク先からこのrepoが所有すると確認できない衝突は、上書きせず停止します。
生成した`.generated/`はGit対象外です。モデルを使う実作業と、スキルの検出確認は別です。

変更の確認:

```sh
python3 -m unittest discover -s tests -v
```

## 普段の使い方

### 既存のスキルを編集する

`skills/<name>/SKILL.md` や、そのスキルの参考資料・補助スクリプトを編集します。
リンク済みなら、各ツールが次にファイルを読んだときに変更後の内容が読まれます。
編集のたびに同期スクリプトを実行する必要はありません。

変更を GitHub に保存するときは、差分を確認して commit / push します。

```sh
git status --short
git diff
git add -- skills
git diff --cached
git commit -m "Keep shared guidance consistent across agents"
git push
```

この clone では git hook を設定しているため、`git commit` 後に自動で
`./scripts/sync-live.sh` が走り、追加・削除などに合わせて各ツール側のリンクを整えます。

`git merge` と、merge を伴う `git pull` の後にも同期されます。
rebase ではこの hook は動かないため、追加・削除を取り込んだ場合は手動で同期します。

### スキルを追加・削除・改名する

`skills/` の追加・削除・改名後、次を実行して各ツール側のリンクを整えます。
新しいスキルを commit 前に使いたいときも、この操作です。

```sh
./scripts/sync-live.sh
```

すでに会話内に読み込まれた内容の更新や、新しいスキルの検出は、各ツールの読み込み動作に従います。

## 仮説と証拠を引き継ぐ

[hypothesis-and-evidence](./skills/hypothesis-and-evidence/SKILL.md) は、作るものの相談からIssue化・実装・検証までの共通手順です。
ユーザーの仮説とAIの仮定を区別し、反論・盲点・プレモーテム、事前の検証条件、実際の証拠・未確認事項、見落としの再点検、AIが決めたことを引き継ぎます。
合意した配置と役割は [設計文書](./docs/design/2026-11-05-hypothesis-and-evidence.md) に記録しています。

## セキュリティ監査

[Cloudflare の security-audit](./skills/security-audit/SKILL.md) を利用できます。
上記の同期後は Codex・Claude・Grok Build から同じスキルを読みます。
監査対象のリポジトリで、例えば次のように依頼します。

```text
security-audit を使って、このコードベースをセキュリティ監査してください。
```

個別のセキュリティ相談にも使えます。完全な監査は明示的に依頼したときに実行し、
既定の出力先は対象リポジトリ外の `~/security-audit-skill/<repo-name>/run-<N>` です。
完全な監査には並列サブエージェント機能と Node.js、対象コードの実行検証には
スキルが定める OS sandbox が必要です。実行条件を満たせない検証は未確認として残します。
取得元のコミットとライセンスは [スキル一覧](./skills/README.md#upstream-cloudflaresecurity-audit-skill) に記録しています。

## 同期スクリプトが扱う範囲

このscriptは以下を行います。

- 既存スキルと、環境ごとに生成したpstackを各スキル置き場へsymlinkする
- `skills/` 直下の README やライセンスファイルは Codex 側に symlink する
- 以前この repo で管理していたが、今は `skills/` から消えた skill を runtime 側から削除する
- `.system` や plugin のキャッシュなど、この repo のスキル名と管理記録に含まれない配置先は変更しない

配置先に管理外の同名ファイルやフォルダがあれば保持して停止します。

## 新しいMacでCodex環境を復元する

旧MacでCodex環境の自動バックアップを設定していた方が対象です。
このリポジトリを取得するだけでは、個人のバックアップは作成されません。

復元にはAppleシリコン搭載のMacが必要です。
GitHubの非公開リポジトリにある暗号化済みのバックアップと、iCloud Driveにある復元鍵を使います。
復元鍵やパスワードは会話に貼り付けないでください。

旧Macが使える場合は、Codexでの作業を終えて、最後のバックアップとiCloud Driveの同期が完了するまで待ちます。
移行中は旧MacでCodexを使わないでください。

### 新しいMacでの操作

1. 以前と同じApple Accountでサインインし、iCloud Driveを有効にします。Codexをインストールしてログインします。
2. CodexでiCloud Driveの `Codex Restore` フォルダを開きます。ここにCodexが読む復元手順があります。
3. そのフォルダで新しい会話を始め、次の一文を送ります。

   ```text
   以前のCodex環境を復元して
   ```

4. 案内が出たら、AppleのコマンドラインツールやHomebrewをインストールします。
   バックアップを保存したアカウントでGitHub CLIにログインします。ブラウザでログイン済みでも、ターミナルでの認証が必要です。
5. 復元が完了したら、Codexを開き直します。新しい会話で「以前のスキルと指摘の記録が読み込めるか確認して」と伝えます。

### 引き継がれるもの

個人用の `AGENTS.md`、モデルや表示の設定、キー割り当て、スキル、指摘の記録が戻ります。
新しいMacにすでにある設定を優先し、以後の自動バックアップは新しいMacで行います。

ログイン情報、以前の実行許可、過去の会話、プロジェクトのファイルは移りません。
外部ツールは必要に応じて再認証してください。

### 復元が進まないとき

- `Codex Restore` が見つからない場合は、iCloud Driveのアカウントと同期状態を確認してください。
- 既存のデータと競合した場合は、ファイルを削除せずにCodexに原因の確認を依頼してください。
- プロジェクト固有の指摘が見つからない場合は、以前と同じGitリポジトリから取得したフォルダをCodexで開き、もう一度確認してください。

## 初期設定

以前のCodex環境を引き継ぐ場合は、この節のコマンドを実行せずに[復元手順](#新しいmacでcodex環境を復元する)に進んでください。

スキルを新規に導入する場合や新しく clone した場合は、一度だけ hook を設定し、最初のリンクを作成します。

```sh
./scripts/install-hooks.sh
./scripts/sync-live.sh
```

これで `post-commit` / `post-merge` hook が有効になります。

hook が行うのはリンクの整備です。既存リンク先の編集内容は、commit 前から読み取り可能です。

## upstream skills を更新する

`mattpocock/skills` など外部の skills を更新するときは、上書きではなく差分マージとして扱います。

基本の流れ:

```sh
tmpdir=$(mktemp -d /tmp/mattpocock-skills.XXXXXX)
git clone --depth 1 --branch v1.2.3 https://github.com/mattpocock/skills.git "$tmpdir"
```

そのあと、必要な skill を `skills/` にコピーまたは手作業でマージします。

注意点:

- rename された skill は、必要なら旧名を互換 alias として残す
- ローカルで独自に作った skill は消さない
- upstream 由来の skill にローカル変更を加えたら、`skills/README.md` の「Upstream Skills のローカル変更」も更新する
- 削除した skill は `./scripts/sync-live.sh` が runtime 側から prune する

最後に確認して commit / push します。

```sh
./scripts/sync-live.sh
git diff
git add -- skills
git commit -m "Update upstream skills"
git push
```

## chezmoi との関係

シェル・Git などの PC 設定は [chezmoi-dotfiles](https://github.com/tsonobe1/chezmoi-dotfiles) が管理します。
chezmoi は初回などの環境準備で、このリポジトリを取得して同期スクリプトを呼びます。
Git hook の有効化は、上記の「初期設定」で別途行います。
普段のスキル編集・同期・commit / push は、このリポジトリで行います。
