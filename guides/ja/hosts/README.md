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
