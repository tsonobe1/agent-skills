# Skills

Codex、Claude、Grok Build に同期する skills 一覧です。

## Upstream: cursor/plugins pstack 0.15.49

通常の作業はpstackの`poteto-mode`から始めます。公式ソースとライセンスは
`../vendor/pstack/`、実行環境の対応は`../runtime-templates/`で管理します。
59個のスキルを、原則・補助スクリプト・agent定義と一緒に配布します。
Codexで`pstack:`が表示される場合は、その名前で呼び出します。

Matt版は引き続き利用できます。同名だった2つは`matt-tdd`・`matt-teach`です。
Matt版の内部参照もこの名前へ更新し、pstackの`tdd`・`teach`とは区別します。

Matt版と重複するローカルの進行手順は明示指定時だけ使います。
Codexは`allow_implicit_invocation: false`、各ホストのfrontmatterは
`disable-model-invocation: true`で自動選択から外します。

## Upstream: mattpocock/skills v1.2.3

### User-invoked

明示的に呼び出す skills です。この repo では `disable-model-invocation: true` を設定しています。

- **[ask-matt](./ask-matt/SKILL.md)** - Matt Pocock skill set の router。
- **[grill-with-docs](./grill-with-docs/SKILL.md)** - codebase 前提の grilling と docs 更新。
- **[implement](./implement/SKILL.md)** - spec / ticket を実装する flow。
- **[improve-codebase-architecture](./improve-codebase-architecture/SKILL.md)** - codebase の設計改善候補を探す。
- **[setup-matt-pocock-skills](./setup-matt-pocock-skills/SKILL.md)** - repo ごとの issue tracker / docs 設定。
- **[to-spec](./to-spec/SKILL.md)** - 会話内容を spec にまとめる。
- **[to-tickets](./to-tickets/SKILL.md)** - spec / plan を tickets に分割する。
- **[triage](./triage/SKILL.md)** - issue / external PR を triage する。
- **[wayfinder](./wayfinder/SKILL.md)** - 大きすぎる作業を探索 ticket map に分解する。
- **[grill-me](./grill-me/SKILL.md)** - codebase なしで計画を詰める grilling。
- **[handoff](./handoff/SKILL.md)** - 会話を handoff document にまとめる。
- **[matt-teach](./matt-teach/SKILL.md)** - 複数 session で概念を教える。
- **[to-questionnaire](./to-questionnaire/SKILL.md)** - 判断に必要な回答を得るための questionnaire を作る。
- **[wait-what](./wait-what/SKILL.md)** - 伝わらなかった説明を平易な言葉で言い直す。
- **[code-review](./code-review/SKILL.md)** - 抽象化、巨大ファイル、spaghetti growth を厳しく検査する保守性 review。

- **[prototype](./prototype/SKILL.md)** - throwaway prototype で設計上の疑問を検証する。
- **[diagnosing-bugs](./diagnosing-bugs/SKILL.md)** - bug / performance regression の診断 loop。
- **[research](./research/SKILL.md)** - primary source 調査をまとめる。
- **[matt-tdd](./matt-tdd/SKILL.md)** - TDD の参照 skill。
- **[domain-modeling](./domain-modeling/SKILL.md)** - domain language と ADR / CONTEXT を育てる。
- **[codebase-design](./codebase-design/SKILL.md)** - deep modules や seam の設計語彙。
- **[resolving-merge-conflicts](./resolving-merge-conflicts/SKILL.md)** - merge / rebase conflict を解く。
- **[grilling](./grilling/SKILL.md)** - reusable grilling loop。
- **[wizard](./wizard/SKILL.md)** - 人間だけが実行できる手順を対話型 shell wizard にする。
- **[writing-for-agents](./writing-for-agents/SKILL.md)** - skill や agent 向け文書を書くための参照。

## Upstream: cloudflare/security-audit-skill

- **[security-audit](./security-audit/SKILL.md)** - セキュリティに関する相談・個別レビューと、独立した検証を伴うコードベース監査。モデルから自動で利用でき、明示的にも呼び出せます。
- 取得元: [cloudflare/security-audit-skill](https://github.com/cloudflare/security-audit-skill/tree/c1c8a8c1471069fb0e188eeaff69b8e8db6564a8/skills/security-audit)（commit `c1c8a8c1471069fb0e188eeaff69b8e8db6564a8`）。
- `skills/security-audit/` の全ファイルを変更せず取り込み、リポジトリ直下の [MIT License](./security-audit/LICENSE) を同梱しています。
- 完全な監査には並列サブエージェント機能と Node.js が必要です。対象コードの実行検証には、スキルが定める OS sandbox が必要です。

## Upstream: nanaism/yomiyasu v3.1.0

- **[yomiyasu](./yomiyasu/SKILL.md)** - AI生成の日本語を、意味を保ちながら推敲します。スキル名を明示して頼まれたときに使います。
- 取得元: [nanaism/yomiyasu](https://github.com/nanaism/yomiyasu/tree/db78b9bc5e868549b517a037df7a4d1c93edac23/skills/yomiyasu)（commit `db78b9bc5e868549b517a037df7a4d1c93edac23`）。
- `skills/yomiyasu/` を変更せず取り込み、MIT License と Unicode data license を同梱しています。

## Upstream Skills のローカル変更

Matt Pocock の v1.2.3 を元に、以下に本文のローカル変更があります。
これとは別に、Matt版の呼び出し設定は明示指定に揃えています。
upstream を更新するときは、これらを上書きせず差分マージします。

`grilling`・`implement`・`to-spec`・`to-tickets`には、共通手順 `hypothesis-and-evidence` の参照と、担当段階で仮説・事前の検証条件・証拠を引き継ぐ指示も追加しています。

- **[ask-matt](./ask-matt/SKILL.md)** - main flow の `code-review` 案内を、ローカルの厳格な保守性 review に合わせています。
- **[grill-with-docs](./grill-with-docs/SKILL.md)** - UI仕様の共通ルールを適用し、合意したデザインを文書へ引き継ぎます。
- **[grilling](./grilling/SKILL.md)** - 既存の質問・分岐を維持し、`hypothesis-and-evidence` の仮説・反論・盲点・プレモーテムの観点を追加します。
- **[implement](./implement/SKILL.md)** - 実装前にUI仕様の共通ルールを適用します。テストを追加・変更・削除した場合、`tdd-review` を実行して `test-case-principles` に照らします。local tracker ticket は着手時に `claimed`、検証後に `done` へ更新し、implementation と同じ commit に含めます。実装中の受け入れ条件の差分を current scope / follow-up に分類し、短い返答からcommit、PR操作、scope拡張、worktree cleanupまで推測しません。
- **[code-review](./code-review/SKILL.md)** - Standards / Spec の二軸 review を、保守性と構造的単純化に集中する user-invoked review へ置き換えています。
- **[matt-tdd](./matt-tdd/SKILL.md)** - テスト作成時に `test-case-principles` の core と、変更リスクに対応する reference だけを選んで適用します。
- **[to-tickets](./to-tickets/SKILL.md)** - UI仕様の共通ルールを満たしてから実装ticketsを公開します。real issue tracker では必要に応じて `group-feature` で親 feature Issue と human verification checklist を作ります。local files では各 ticket path を依存順に1件ずつ `implement` へ渡し、完了状態を永続化して、`group-feature` は実行しません。
- **[to-spec](./to-spec/SKILL.md)** - 未確定のUI仕様は公開前に合意し、Issueへ記録します。`to-tickets`と`implement`も同じUI仕様ルールを参照します。
- **[setup-matt-pocock-skills](./setup-matt-pocock-skills/SKILL.md)** - local tracker の implementation ticket に `ready-for-agent` → `claimed` → `done` の状態遷移を定義します。

## Local Skills

この repo 独自または別 upstream 由来の skills です。

### User-invoked

明示的に呼び出す skills です。`disable-model-invocation: true` を設定しています。

- **[group-feature](./group-feature/SKILL.md)** - 既存 tickets を子に持つ親 feature Issue と動作確認 checklist を作る。
- **[zoom-out](./zoom-out/SKILL.md)** - codebase を一段上の視点から捉え直し、関連範囲の全体像を示す。

- [hypothesis-and-evidence](./hypothesis-and-evidence/SKILL.md) - ユーザーの仮説、反論・盲点・プレモーテム、事前の検証条件、証拠と未確認事項、見落としの再点検、AIが決めたことを各段階へ引き継ぐ。
- [review-standards](./review-standards/SKILL.md) - repo の規約を補う個人用 code review 基準を適用する。
- [session-resume-check](./session-resume-check/SKILL.md) - 再接続後に作業状況と次の安全な手順を復元する。
- [tdd-review](./tdd-review/SKILL.md) - 追加・変更・削除された tests の品質をレビューする。
- [test-case-principles](./test-case-principles/SKILL.md) - 振る舞いに焦点を当てた test case 設計原則を提供する。
- [ui-specification](./ui-specification/SKILL.md) - UI仕様をIssue化・実装前に合意し、対象画面ごとの表示・操作と合意記録を引き継ぐ。
- [workflow](./workflow/SKILL.md) - 合意済みTODOを1ケースずつ進める従来の対話型フロー。

### Model-invoked

モデルが状況に応じて自動で使える skills です。ユーザーが明示的に呼んでも構いません。

- [conversation-to-readable-html](./conversation-to-readable-html/SKILL.md) - 会話や調査結果を読みやすい単一 HTML にまとめる。
- [issue-writing](./issue-writing/SKILL.md) - Issueの必要性・完了条件・検証計画を、リポジトリのテンプレートに沿って記述する。
- [personal-work-report](./personal-work-report/SKILL.md) - 本人への進捗・完了報告や採用相談を、普段の用語と確認済みの事実で伝える。
- [playwright](./playwright/SKILL.md) - 実ブラウザを操作して画面確認やデータ取得を行う。
- [pr-writing](./pr-writing/SKILL.md) - PRの課題・変更・検証結果を、実際の差分と証拠に基づいて記述する。
- [structured-writing](./structured-writing/SKILL.md) - PR・Issue・ユーザーへの説明や報告で、情報の役割を分け、構造・形式・粒度をそろえて読みやすくする。
