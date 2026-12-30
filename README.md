# agent-dev-workflow

AI コーディングエージェントによる開発のための、再利用可能なタスクワークフロー。現在は Claude Code を対象とする。

要件確認・プラン作成・ユーザー承認・実装・専門レビュー・作業記録を、メインエージェントとサブエージェントの役割分担で進める。各プロジェクトに共通の仕組みをインストールして利用する。

## できること

- タスクの要件定義・プラン・作業記録・STATUS.md によるセッションをまたいだ進捗管理
- 13 種類のサブエージェントを用いた設計・調査・実装・レビュー
- Claude Code Hooks によるタスク別の監査ログ
- タスク作成、完了タスクのアーカイブ
- 人間向け文書の作成スキル

### タスクワークフロー

1. ユーザーが要件定義を記載する。
2. requirements-clarifier が不明点を整理し、メインエージェントがユーザーに確認する。
3. planner が作業プランを提案し、ユーザーが承認する。
4. メインエージェントがプランに従って調査・設計・実装を依頼する。
5. 実装担当と分離されたレビュアーが品質を確認する。
6. メインエージェントが工程ごとに作業記録と STATUS.md を更新する。
7. 必要なら task-reviewer が全体をレビューし、完了を報告する。

ユーザーへの確認は、要件・公開仕様・互換性・セキュリティ・大きな構成変更などに限り、内部の実装方式などはエージェントが決めて記録する。軽微なタスクは工程を簡略化する。ローカルの検証は変更の影響範囲に絞り、全件の回帰テストは CI に任せる。

詳細な規約: [.claude/rules/task-workflow.md](.claude/rules/task-workflow.md)

### エージェント

| 役割 | エージェント |
| --- | --- |
| 要件確認・計画 | requirements-clarifier, planner |
| 設計 | system-designer, web-ui-designer |
| 実装・文書 | code-implementer, document-writer |
| 調査・技術選定 | web-researcher, tech-advisor |
| レビュー | code-reviewer, test-reviewer, document-reviewer, web-ui-reviewer, task-reviewer |

## 導入

前提: macOS/Linux、Bash、Python 3.10 以上、サブエージェント・Hooks・Skills を利用できる Claude Code。利用プロジェクトのルートディレクトリで実行する。Windows ネイティブは対象外。

### インストール

```sh
git clone https://github.com/yfujita/agent-dev-workflow.git
cd /path/to/my-project
/path/to/agent-dev-workflow/install.sh --dry-run
/path/to/agent-dev-workflow/install.sh
```

事前に配布元のファイルを確認すること。リリースタグが公開されたらバージョンを選んで checkout し、同じコマンドで導入できる。インストーラー自体はネットワークアクセスを行わない。対象ディレクトリを引数に指定することもできる。

```sh
/path/to/agent-dev-workflow/install.sh /path/to/my-project
```

インストール後は次を行う。

1. プロジェクトの `CLAUDE_PROJECT.md` に概要、技術スタック、設計書の参照先、テスト・ビルド・CI コマンドを記載する。未作成の場合のみ雛形を自動作成する。既に存在する場合は内容を保持する。
2. 必要に応じてプロジェクト固有の `.claude/rules/` を追加する。
3. Git 差分を確認し、配布された設定、`.agent-dev-workflow.lock.json`、追加された ignore 設定をコミットする。
4. Claude Code を新しいセッションで起動し、エージェントと Hooks が認識されることを確認する。Claude Code のモデル名・effort 設定は元の構成を踏襲しているため、利用環境が対応しているか確認する。

### プロジェクト固有情報の分離

```text
my-project/
├── CLAUDE.md           # 共通の入口・ワークフロー運用
├── CLAUDE_PROJECT.md   # プロジェクト概要・技術スタック・設計書・開発ルール
└── .claude/rules/      # 共通ルールと必要に応じたプロジェクト固有ルール
```

`CLAUDE.md` には Claude Code のファイル参照構文 `@CLAUDE_PROJECT.md` をコードブロック外に置く。これによって同じディレクトリのプロジェクト固有情報がコンテキストに読み込まれる。詳細は [Claude Code の memory ドキュメント](https://code.claude.com/docs/en/memory#import-additional-files) を参照。

新規導入・更新ともに、既存の `CLAUDE.md` の内容は保持し、参照が未設定の場合にのみ参照行を追記する。既存の `CLAUDE_PROJECT.md` は空ファイルを含めて上書きしない。両ファイルはロックの管理対象外。固有の記述が既存の `CLAUDE.md` にある場合、自動移動はせず利用者が必要に応じて `CLAUDE_PROJECT.md` へ移す。両方に矛盾した規約を記載しない。

### 更新

配布元の checkout を更新する（リリースタグを使う場合は、選んだタグへ切り替える）。利用プロジェクトで次を実行する。

```sh
/path/to/agent-dev-workflow/update.sh --dry-run
/path/to/agent-dev-workflow/update.sh
```

- `.agent-dev-workflow.lock.json` に導入バージョン、配布ファイルの SHA-256、管理している Hook エントリを記録する。
- 管理対象ファイルをローカルで編集・削除していた場合、競合を報告し、書き込み前に停止する。配布元から削除されたファイルはローカル未変更の場合だけ削除する。
- 既存の `CLAUDE.md` には必要な参照行だけを追記する。`CLAUDE_PROJECT.md`、プロジェクト固有ルール、タスク記録は上書きしない。
- `.claude/settings.json` は監査 Hook のエントリだけを統合する。他の設定や Hooks は残す。同じ Hook の重複登録は避け、管理済み Hook に手編集があれば停止する。
- `.gitignore` に不足するログ・成果物の除外設定を追記する。すでに生成したログが Git に追跡されている場合、別途確認し追跡を外す。
- 競合解消後、再び dry run する。上書き用の force オプションは提供しない。
- 更新は PR を経由し、問題があれば Git のコミット単位で戻す。処理中の I/O エラー等に対する複数ファイルの一括ロールバックはないため、作業前に Git の状態を確認する。

### 既に Loreley のような設定があるプロジェクト

初回であっても、配布ファイルと内容が完全に一致する既存ファイルはそのまま管理対象にできる。異なる場合は停止する。新しいブランチで dry run し、報告された競合を元の設定と比較する。固有の指示を `CLAUDE_PROJECT.md` または独自ルールへ移し、共通部分を採用することを確認したうえで該当する既存ファイルを管理外の場所に退避してインストールする。移行元の `agent_tasks/`、既存のプロジェクト独自ルール・Skills は残す。

### 外部 Skills

Web UI エージェント定義は同梱するが、外部依存である frontend-design、web-design-guidelines、playwright-cli の Skills/CLI は自動導入・再配布しない。Web UI を扱う場合に利用側で必要なものを導入する。

- frontend-design: https://github.com/anthropics/skills
- web-design-guidelines: https://github.com/vercel-labs/agent-skills
- playwright-cli: Playwright CLI の公式配布元（既にプロジェクトで導入済みの場合はそのまま使う）

外部 Skills が使えない場合、エージェントはプロジェクトの規約・代替ツールを使い、未検証事項を報告する。ユーザーの同意なしに依存ツールをインストールしない。

## タスク作成と開始

利用側プロジェクトで次を実行する。

```sh
scripts/new-task.sh create_login_api
```

```text
agent_tasks/
└── YYYYMMDD_create_login_api/
    ├── 0000-requirements-definition.md
    └── STATUS.md
```

ユーザーが要件定義を記載し、Claude Code に「create_login_api のタスクを実施して」と指示する。プランが提示されたら内容を確認して承認する。工程ごとの作業記録は新規ファイルとして追加される。

完了したタスクは次のように確認・アーカイブできる。

```sh
scripts/archive_task.sh -n
scripts/archive_task.sh
```

## 監査ログ

- タスク特定前: `.claude/audit/events.jsonl`
- タスク特定後: `agent_tasks/{タスク名}/audit/events.jsonl`
- セッションごとのタスク特定状態: `.claude/audit/state/`

プロンプト本文、Bash コマンド本文、ツールの応答は既定でログに保存しない。プロンプト本文を記録する必要があり、機密情報の管理を許容できる場合に限り、環境変数 `AGENT_DEV_WORKFLOW_LOG_PROMPTS=1` を設定して Claude Code を起動する。イベント名、ファイルパス、エージェント情報等にも秘密情報が含まれる場合がある。ログは Git に登録せず、アクセス制御・削除・保管期間は利用プロジェクトの運用に従う。

監査ログはベストエフォートであり、強制的な権限制御や完全な監査証跡を提供するものではない。

## このワークフローを改善する

1. 利用プロジェクトで見つかった汎用的な課題を、このリポジトリの Issue として登録する。
2. `scripts/new-task.sh` でこのリポジトリ自身のタスクを作成し、安定版のワークフローで要件・プラン・改善・レビューを進める。
3. `python3 -m unittest discover -s tests -v` を実行する。エージェントの指示を変えた場合は、安定版と開発版を別の検証プロジェクトで比較する。
4. PR をレビューしてマージする。リリース時は VERSION を更新し、それに対応する Git タグを付ける。
5. 利用プロジェクトを更新し、実タスクで品質を確認する。

配布ファイルの追加・削除時は `managed-files.json` を更新する。このリポジトリの `CLAUDE.md`、テスト、CI、外部依存や任意のローカルファイルは配布しない。

## 由来

[yfujita/loreley](https://github.com/yfujita/loreley) の Claude Code 設定・タスク管理の規約を基に汎用化した。特定製品の設計・E2E 実行ルールは対象外とする。
