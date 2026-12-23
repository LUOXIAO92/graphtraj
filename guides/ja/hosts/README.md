# Main ホスト

GraphTraj Main は、あなたが直接対話するメインエージェントであり、プロジェクト全体の単一の中央ディスパッチャーです。あなた自身が起動するホスト内部で動作し、GraphTraj が Main ホストのプロセスを勝手に起動したり再開したりすることはありません。

| ホスト | ガイド |
| --- | --- |
| Codex | [codex.md](codex.md) |
| Claude Code | [claude-code.md](claude-code.md) |
| Google Antigravity | [antigravity.md](antigravity.md) |
| Pi | [pi.md](pi.md) |
| DSH | [dsh.md](dsh.md) |

各ページの例にある `python` は、GraphTraj インストール環境内の Python を指します（uv ツールとしてインストールした場合は `"$(uv tool dir)/graphtraj/bin/python"`）。子エージェントが Main ホストと同じランタイムを使う必要はありません。詳しくは[子ランタイム](../runtimes.md)を参照してください。

CLI や単なる MCP 接続だけでは、バックグラウンドイベントや完了フックをアクティブな会話へ繋ぎ込むことはできません。それには各ページで説明するホスト統合が必要です。あわせて[完了チェック](../../../manuals/task-delivery/guide.md#main-completion-checking)および[リカバリー](../../../manuals/task-delivery/references/recovery.md)も参照してください。

<a id="one-command-host-setup"></a>
## ワンコマンドでのホスト初期設定

`graphtraj setup --yes --host <host>`（複数指定可、`--host auto` は現在のホスト環境を自動検出）を使うと、1 コマンドでプロジェクトの初期化と任意の対応 Main ホスト接続をまとめて完了できます。`--host` を省略した場合でも、`setup` は `.agents/manuals/` 配下の運用マニュアル一式と単一の `.agents/skills/graphtraj/SKILL.md` エントリ Skill を配置し、これらとローカルホスト設定をルート `.gitignore` へ冪等に追記したうえで、未編集の管理下ファイルは `setup` 再実行時や Main MCP ホスト起動時に自動更新します（ユーザー編集済みファイルは保護されます）。さらに必要に応じて Git 初期化（`--init-git`）、ロール作成（`--role`）、初期 `AGENTS.md` 作成、GitHub バックアップ設定（`--backup-repo`）、`dev` の自動早送り（`--sync-dev`）、および `graphtraj doctor` 検証まで一括実行します。未編集の管理下マニュアル・エントリ Skill・ホストファイルをきれいに削除するには `graphtraj uninstall --project <dir>`（適用時は `--yes`）を使用します。

<a id="probe-installed-runtimes-and-host-integration"></a>
## インストール済みランタイムとホスト統合の診断

このマシンにどのランタイムがインストールされているかを確認し、プロジェクト内の既存のホスト／フック／MCP ファイル（古くなったインタープリタパスを含む）を検査し、現在の GraphTraj 環境に合わせた正確な初期化コマンドを表示するには、以下を実行します。

```bash
graphtraj runtimes --project /path/to/project
```

カレントディレクトリを診断する場合は `--project` を省略できます。このコマンドは `graphtraj setup` の実行前でも動作します。接続済みのホスト内からは、読み取り専用の `tasks` MCP 機能 `project_runtimes` でも同じ構造化結果を取得できます（任意の `project` 引数はサーバーの作業ディレクトリ配下に制限されます）。この診断は完全に読み取り専用であり、ファイルの書き込み、ランタイムセッションの起動、ネットワーク通信、認証情報の中身の読み取りはいずれも一切行いません。

<a id="continuing-main-from-any-runtime"></a>
## 任意のランタイムから Main を引き継ぐ

1 つのプロジェクトは単一の Main 作業状態——Main が所有するルートエージェントとその階層、未処理の通知と成果物、および現在のサマリースコープ——を保持します。検証済みの外部 Main Session であれば、Codex、Claude Code、Pi、DSH、Google Antigravity のどれであってもその共有状態をそのまま引き継ぐため、デフォルトの `subagents` ステータスや `tasks` ビューは空の状態からやり直すのではなく既存のメンバーを表示します。引き継ぎ時には、元の Session やメンバーの識別子、親子リンクには一切手を加えず、`.graphtraj/runner/main-sessions/continuity.jsonl` に新しい関連付けレコードを追記します。ネイティブサブエージェント、GraphTraj のタスクメンバー、および完了チェッカーが Main になることは決してありません。

Main が制御権を取得するタイミングは、各ホストのネイティブエントリによって決まります。

| ホスト | 制御権を取得するタイミング |
| --- | --- |
| Codex | `SessionStart`（起動、再開、またはクリア時） |
| Pi | `session_start`（起動、新規作成、または再開時） |
| DSH | `agent/created` |
| Claude Code | 各ホストプロセスにおける最初の制御呼び出し時 |
| Google Antigravity | 各ホストプロセスにおける最初の制御呼び出し時 |

コンテキスト圧縮、Pi の `reload`、および `fork` はエントリとはみなされず、読み取り操作が制御権を奪うこともありません。別の Main がプロジェクトを引き継いだ後も、以前の Session からステータスの読み取りは引き続き行えますが、制御系の呼び出しは現在アクティブな Main を示したうえで `main-continued` エラーを返します。元のホストで Main の制御権を取り戻すには、ネイティブエントリを通じてセッションを起動または再開してください（Claude Code と Antigravity では、新しいホストプロセスの起動が必要です）。

メンバーのイベントや成果物は、ホストの方式に応じてアクティブな Main へルーティングされます。

- **Codex**：ホストイベントとして直接受信します。
- **Claude Code、Pi、DSH**：プロジェクトの永続的な通知キューから読み取ります。ホストプロセスの実行中にホスト統合が各通知を Main Session へ配信し、配信完了後にのみ確認応答（acknowledge）を行います。
- **Google Antigravity**：同じ永続キューから読み取ります。管理対象の Sidecar または会話内の初回ハンドシェイクによって `agentapi` がホストへ渡されていれば、対象の会話がアイドル状態のときに `agentapi send-message` でプッシュ配信します。そうでない場合は、次のツール実行結果に添付されて届きます。

詳細は各ホストのページを参照してください。

## 完了チェックの静粛待機

すべての Main ホスト（Codex、Claude Code、Google Antigravity、DSH、Pi）では、ターン終了後に Main が一定時間静かな状態を保ってから完了チェックを実行します。会話を続けている間に有料のチェックが起動しては中断される事態を避けるためです。待機時間はプロジェクトの `.graphtraj/config.yml` で設定します。

```yaml
main_finalize:
  quiet_seconds: 600   # 省略時の既定値。0 はターン終了時点で即座にチェック
```

`quiet_seconds` は 0 以上の秒数です。負数、真偽値、数値以外はプロジェクト読み込み時に設定エラーになります。待機時間が正の場合:

- `Stop` フックは待機しません。Main が一時停止中、プロジェクトにローカル Task がない、またはそのターン終了が有効な `completed` / `waiting` の結論で既にカバーされている場合は、その場で処理します。それ以外のターン終了では、その Main Session に保留中のチェックを 1 件記録して（後のターン終了がこれを置き換えます）すぐに戻ります。
- 新しい Main ターンの開始（あなたの入力、配信された通知、ツール実行）、Main の一時停止、別の Main Session によるプロジェクトの引き継ぎ、Main のホストプロセスの終了、Codex または Claude Code の `SessionEnd` のいずれかが起きると、保留中のチェックは破棄され、checker もモデルリクエストも発生しません。Antigravity にはセッション終了フックがないため、ホストプロセスの終了だけがこれを終わらせます。
- 静粛期間が満了すると、独立したバックグラウンドプロセスが同じ条件を再確認してからチェックを 1 回実行します（直下の子 Agent の保留リクエストと未判定の結果を先に確認）。記録は通常どおり `checks/*/execution.yml` に残り、各保留チェックの結末は `.graphtraj/runner/main-sessions/` 配下の Main バインディングの隣にある `quiet.jsonl` に 1 行ずつ記録されます。
- Main を起こすのは `actionable` だけです。これは `completion-check` 通知としてホストのアイドル経路で届けられます（Codex では Main 自身のスレッドへのホストイベント、Claude Code プラグインや Antigravity ホストでは通知キューからアイドル中の会話へのプッシュ）。`completed`、`waiting`、エラーは記録のみです。
- 実行中のホストがプラグインの通知プッシュを登録していない Claude Code Main と、実行中のホストがまだ `agentapi` を保持していない Antigravity Main は後から起こせないため、その `Stop` フックは `quiet_seconds: 0` と同じくその場でチェックします。登録済みのプッシュは、最後のポーリングからどれだけ経っていても、そのホストプロセスが動いている間は有効です。

DSH と Pi の Main は、保留チェックのファイルや別の待機プロセスを使わず、それぞれのプロセス内で同じ待機に従います。

- DSH の `agent/turn-stopping` と Pi の `agent_before_settle` は待機しません。Main が一時停止中、またはプロジェクトにローカル Task がない場合はその場で処理し、それ以外のターン終了ではその Main の静粛タイマーを 1 つ開始して（後のターン終了で再始動）ターンを終えます。
- Main が再び動いたとき（あなたの入力、届いた通知、ツール実行）、DSH が Session を破棄したりプラグインをアンロードしたとき、Pi が終了したり別の Session を開始したときは、checker を起動せずにタイマーを破棄します。
- タイマー満了時に Main がまだアイドルならチェックを 1 回実行します。Main が一時停止中、または別の Main Session がプロジェクトを引き継いでいればスキップし、直下の子 Agent の保留リクエストと未判定の結果を先に確認し、それ以外はターン終了時と同じくネイティブ checker を起動します。`completed`、`waiting`、エラーは DSH のログまたは Pi の通知に表示されるだけです。`actionable` はアイドルの Main を起こします。DSH には次のターンへの `completion-check` リレーとして、Pi にはターンを開始する `graphtraj:remaining-work` メッセージとして届きます。
- DSH と Pi は再利用できる完了境界を記録しないため、タイマーが満了するたびに改めてチェックします。

静粛待機はこれまで自動テストの代替ホストでのみ検証されています。
