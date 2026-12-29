# agent-dev-workflow

AI コーディングエージェントによる開発ワークフローの再利用を目的とする。現在は Claude Code 向け。

## 構成

- `.claude/agents/`: サブエージェントの定義
- `.claude/rules/task-workflow.md`: タスクの進め方
- `.claude/hooks/audit.py` / `.claude/settings.json`: 監査ログ
- `.claude/skills/human-readable-writing/`: 人間向け文書作成
- `scripts/new-task.sh` / `scripts/archive_task.sh`: タスク管理
- `managed-files.json`: 配布ファイル一覧。プロジェクト固有のルールを追加する場合はここに含めない。
- `scripts/deploy.py`: インストール・更新
- `templates/CLAUDE.md`: 利用側の共通入口 (CLAUDE_PROJECT.md を参照)
- `templates/CLAUDE_PROJECT.md`: 利用側のプロジェクト固有情報用の雛形
- `agent_tasks/`: このリポジトリ自身の開発タスク

## 開発ルール

- `.claude/rules/task-workflow.md` に従う。共通ワークフローの正本はこのリポジトリ。
- 実装中のエージェント設定の変更は実行中セッションに影響する可能性があるため、検証は別の一時プロジェクトまたは安定版とは別の checkout で行う。
- テスト: `python3 -m unittest discover -s tests -v`
- 変更は PR 経由。CI の必須チェックはリポジトリの設定に従う。
- リリース時は VERSION を更新し、ユーザーがタグを付ける。利用側の CLAUDE.md は参照行のみ追記し、既存本文を上書きしない。CLAUDE_PROJECT.md、固有ルール、権限設定、既存のタスク記録は上書きしない。
- 監査ログ・ブラウザ成果物・人間向け派生物はコミットしない。外部の Skills は勝手に転載・導入しない。
