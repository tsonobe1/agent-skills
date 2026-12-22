# Codexで本人の判断を引き継ぐ

macOSのCodexで、設計、コード、性能、検証、作業手順への指摘を次の初案に使う。対象は標準の `~/.codex` と `/usr/bin/python3` が使える環境。ClaudeとGrokには配布しない。

## 初めて使うとき

1. [スキル](../feedback-ledger/SKILL.md)とこのフォルダのPythonファイルを確認する。リポジトリのルートで次を実行する。

   ```sh
   ./scripts/sync-live.sh --feedback --check
   ./scripts/sync-live.sh --feedback
   ```

2. [共通指示の例](AGENTS.fragment.md)から必要な箇所を `~/.codex/AGENTS.md` に加える。製品固有の参照先は対象に合わせる。
3. [設定例](hooks.example.json)の2イベントを `~/.codex/hooks.json` の hooks に追加する。既存イベントがあれば配列に追記し、同じコマンドを二重に登録しない。
4. Codexの `/hooks` で実行内容を確認して信頼する。対象の作業場所で `/usr/bin/python3 -I ~/.codex/hooks/feedback/verify_hooks.py` を実行し、両イベントが有効で trusted か確認する。

既存の同名スキルや異なる実行ファイルがあれば同期を止める。差分と所有者を確認し、必要なファイルをリポジトリ外に退避してからやり直す。自分の設定や信頼情報を公開しない。

## 更新と停止

スキルはリンクなのでチェックアウトの変更が反映される。信頼済みフックはサンドボックス外で動くため、実行ファイルはコピーで配布する。更新差分を確認し、初回と同じ2コマンドで更新する。通常の同期やGitフックは実行コードを更新しない。前回配布したファイルのハッシュは配布先の `.agent-skills-files.json` に置く。ローカルで変更したファイルは上書きしない。

停止するときは `/hooks` で該当2件を無効にし、共通指示に追記した節とスキルのリンクを外す。履歴は手元に残る。

## 記録と確認

- UserPromptSubmit は指摘らしい表現に未処理の番号を付け、関連する過去の判断をCodexに渡す。Stop は未処理なら一度だけ再確認を求める。番号が付かないときも共通指示に従ってCodexが判断する。意味の取り違えや見落としはあり得る。
- 会話全文は複製しない。会話とターンの識別子、判断の要約、確認方法などを `~/.codex/hooks/feedback/ledger.sqlite3` に保存する。共通の判断は他の案件でもモデルに送られる。個人情報や認証情報を含めない。内容の検査で全ての秘密情報を識別することはできない。
- 案件はGit共通ディレクトリの絶対パスで区別する。別のworktreeは共有し、別cloneは分かれる。Git外は作業ディレクトリ単位。移転すると案件の識別値も変わる。
- 対象の作業場所で次を実行すると、現在の判断と未処理の一覧を確認できる。表示結果は公開しない。

```sh
/usr/bin/python3 -I ~/.codex/hooks/feedback/feedback.py list
/usr/bin/python3 -I ~/.codex/hooks/feedback/feedback.py pending
```
