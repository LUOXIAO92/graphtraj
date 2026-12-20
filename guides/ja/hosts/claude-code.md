# Claude Code を Main にする

Claude Code ホストは、単一のプロジェクト MCP サーバーから `subagents` と `tasks` の両方を公開し、Codex の Main と同等のエージェント可視性、ランタイム横断の制御、タスクメンバーへのアクセス、および Main 権限を Claude Code に与えます。ネイティブセッションの紐づけは Claude Code プラグインが各呼び出しに付与します。すべてのホストに共通するルールについては、[Main ホスト](README.md#continuing-main-from-any-runtime)を参照してください。

<a id="configure"></a>
## 設定

プロジェクトの初期ドキュメントと設定は、`graphtraj setup` の前にメインブランチへコミットしてください。setup 後にメインブランチへ追加したコミットは、エージェントが作業の起点とする `dev` 統合ワークツリーには含まれないため、`git -C <dev worktree> merge --ff-only main` などで `dev` へ早送りまたはマージします。`dev` に含まれていないコミットがメインブランチにある間、`graphtraj doctor` が警告します。

`graphtraj --version` でインストール済みのバージョンを確認してください。プロジェクト初期化時に `graphtraj setup --yes --host claude` で一括接続（ルート `.gitignore` 更新込み）するか、ホスト設定ファイルを直接プレビュー／書き込みできます。

```bash
graphtraj claude-host --project /path/to/project --write
```

`--claude` を省略すると、このマシンで見つかったすべての Claude Code 実行ファイルを記録します。対象は CLI（`PATH` 上の `claude` と `~/.local/bin/claude`）と、macOS では Claude Desktop App 内蔵の Claude Code バイナリ（`~/Library/Application Support/Claude/claude-code-fixed/` 配下の各スロット）です。1 つも見つからない場合は中断し、`--claude` の指定を求めます。`--claude <path>` を 1 回または複数回指定して実行ファイルを自分で指定することもできます。ホストは記録されたいずれかの実行ファイルを直接の親プロセスとして受け入れ、Desktop App のバイナリについては、アプリの更新で同じ `claude-code-fixed` ディレクトリ内の別スロットへ移った場合も受け入れます。`graphtraj runtimes` はこのような紐づけを有効と報告し、現在使われているスロットを示します。記録された実行ファイルがどれも残っておらず、そのようなスロットもない場合は、紐づけを古いもの（stale）として警告するので、コマンドを再実行してください。モジュールエントリ `python -m graphtraj.runtimes.claude.host configuration` も同じオプションで引き続き利用できます。

以下のファイルが生成されます。

- `.graphtraj/claude-host/config.json`：ホストを直接起動してよい Claude Code 実行ファイルを `claude` に記録するホスト設定（1 つならパス、複数ならリスト）。
- `.mcp.json`：両方のツールを提供する単一の `graphtraj` サーバー（Claude Code 上では `mcp__graphtraj__subagents` および `mcp__graphtraj__tasks` として表示されます）。`--write` 指定時は、このホストを起動する古い `mcpServers.agents` サーバーエントリがあれば削除し、それ以外の `mcpServers.agents` エントリは保持します。
- `.claude/settings.local.json` の `env`：`GRAFTLING_CLAUDE_HOST_PYTHON` および `GRAFTLING_CLAUDE_HOST_CONFIG`。
- セッション開始時に Claude Code が読み込むプラグイン `.claude/skills/graphtraj-claude-host/`：`.claude-plugin/plugin.json`、`hooks/hooks.json`（`{"modules": ["./host_context.mjs"]}`）、および `hooks/host_context.mjs`。
- エントリ Skill `.claude/skills/graphtraj/SKILL.md`：インストール済みの GraphTraj からコピーされ、インストール済みのバージョンと一致します。

これらのファイルにはこのマシンの絶対パスやローカルのホスト紐づけが含まれます。共有リポジトリへはコミットせず、`.gitignore` に追加してください。

```gitignore
.mcp.json
.claude/settings.local.json
.claude/skills/graphtraj-claude-host/
.claude/skills/graphtraj/
.graphtraj/claude-host/
```

設定を書き込んだ後は、Claude Code CLI のプロセスを再起動するか、Claude Desktop App を完全に終了して開き直してください。実行中の Claude Code で新しいセッションタブを開くだけでは、新しい `.mcp.json` やプラグインフックは読み込まれません。

設定済みのプロジェクトでコマンドを再実行すると、このコマンドが管理するフィールド（`graphtraj` サーバーの `command` と `args`、上記 2 つの `env` エントリ、ホスト設定内の `cwd` と `claude`、およびプラグインファイル）のみが更新されます。それ以外——`graphtraj` サーバー上の追加キー（`env` など）、他の MCP サーバー、`config.json` 内の既存の `root` や `channel_file` パス——はすべてそのまま保持されます。プロジェクトディレクトリを移動した場合、旧ディレクトリ配下にあった `root` や `channel_file` は新ディレクトリ配下の同じ相対位置へ付け替えられます。既存の JSON ファイルがパースできないか JSON オブジェクトでない場合、何も書き込まずに該当ファイル名を示して中断します。手動で `config.json` に追加した余分なキーも消されずに残りますが、ホストが受け付けるキーは `root`・`cwd`・`claude`・`channel_file` のみであり、それ以外のキーが存在すると起動を拒否します。プロジェクトを移動したり GraphTraj を再インストールしたりした際は、このコマンドを再実行してください。

プラグインの検証は `claude plugin validate .claude/skills/graphtraj-claude-host` で行え、一時セッションだけ読み込むなら `claude --plugin-dir <dir>` を使えます。実際に有効化されるかどうかは Claude Code 自身のプロジェクト MCP 承認および信頼プロンプトによって決まり、GraphTraj が自動的に信頼設定を変更することはありません。

`graphtraj claude-host --write` がプロジェクトにインストールした Claude Code 統合を削除するには、`graphtraj uninstall` でプレビューしてから適用します。

```bash
graphtraj uninstall --project /path/to/project        # read-only preview
graphtraj uninstall --project /path/to/project --yes  # apply
```

これにより `.claude/skills/graphtraj-claude-host/` と GraphTraj が書き込んだエントリ Skill `.claude/skills/graphtraj/`（および空になった親ディレクトリ）が削除され、`.claude/settings.local.json` から `GRAFTLING_CLAUDE_HOST_PYTHON`・`GRAFTLING_CLAUDE_HOST_CONFIG`・GraphTraj の `Stop` 完了チェックフックが取り除かれ、`.mcp.json` から GraphTraj の `mcpServers.graphtraj`（および `graphtraj.runtimes.claude.host` を指す旧 `mcpServers.agents`）が削除されます（いずれの JSON ファイルも、他のユーザー定義キーやサーバーが残っていない場合にのみファイル自体が削除されます）。`<project>/.graphtraj/` は保持され、プロジェクトのホストチャネルや Runner ワーカーが稼働中の場合は実行を拒否し、`~/.claude/settings.json` を変更することもありません（`graphtraj` への参照がある場合は `reminders` に一覧表示されるのみです）。

<a id="start-it"></a>
## 起動方法

プロジェクトディレクトリから Claude Code を起動または再開します。Claude Code は起動ディレクトリとその親ディレクトリ群から `.mcp.json` を読み込むため、別の場所で起動するとこのプロジェクトの `graphtraj` サーバーではなく起動先ディレクトリのサーバーが読み込まれてしまいます。各 Claude Code ホストプロセスは最初の制御呼び出し時に Main として制御権を取得します。別の Main がプロジェクトを引き継いだ場合は、新しい Claude Code プロセスを起動して制御権を取り戻してください。

セッション内で `/agents-context` を実行すると、現在の Session、`subagents` と `tasks` が登録されているか、および通知プッシュが利用可能かどうかを確認できます。

<a id="notices"></a>
## 通知

この Main 宛てのメンバー通知は、`.graphtraj/runner/main-sessions/inbox/` 配下のセッション別永続キューに追記されます。プラグインは Claude Code のプロンプト送信機構を通じてアクティブなターンまたはアイドル状態の Session へ通知を注入し、配信が成功した後にのみ各通知を確認応答（acknowledge）します。確認応答が完了するまでは、次の `subagents` / `tasks` ツール実行結果にも同じ通知が添付されます。プロンプト送信機構が利用できない環境では、次のツール呼び出し時にのみ通知が届きます。Claude Code Main が作成したすべてのルートエージェントは、ホスト終了時に停止します。

プラグインが通知をプッシュしている間、完了チェックは Main が静かな状態を保つのを待ち（既定 600 秒）、`actionable` の結論を同じプッシュ経路で届けます。[完了チェックの静粛待機](README.md#完了チェックの静粛待機)を参照してください。プラグインの `SessionEnd` フックは、Session の終了時に保留中のチェックを破棄します。既知の制限：プロンプト送信機構のない Claude Code ビルドでもプラグインはプッシュを登録するため、最初に遅延した `actionable` の結論はアイドル中の Main を起こさず、Main の次の `subagents` または `tasks` の結果までキューに残ります。

<a id="troubleshooting"></a>
## トラブルシューティング

サブディレクトリで起動したり、別の場所からこのプロジェクトの `.mcp.json` を明示指定して起動したりした場合、ホストは接続自体はするものの処理の提供を拒否します。制御権・エージェント・Main のいずれもバインドせず、すべての `subagents` および `tasks` 呼び出しに対して `host-unavailable: The subagents host did not start: Claude Code was started in <actual>, but this host is configured for <expected>. Start or resume Claude Code from <expected>.` を返します。

同様に、同じプロジェクトで別のホストがすでに稼働している場合（`host-busy`、`.graphtraj/claude-host/live/channel.json` が示されます）、バインド済みの子エージェント配下で起動された場合、設定されたいずれの Claude Code 実行ファイルからも直接起動されていない場合、または設定ファイルを読み取れない場合にも、それぞれの具体的な理由を返して失敗します。親プロセスが一致しない場合のメッセージには、親プロセスの実行ファイル、許可された実行ファイル、およびその変更方法が示されます。`graphtraj claude-host --write` を再実行し、必要に応じて `--claude <path>` を追加してください。各拒否は `.graphtraj/claude-host/host.log` にタイムスタンプ付きの JSON 行としても記録され（`did not start` で検索できます）、ホスト稼働中はプラグインのコンテキストエラーにも表示されます。Claude Code がセッションを終了した際（SIGINT）には、`subagents host stopped: Claude Code ended the session (SIGINT).` が 1 行記録されます。原因を解消したうえで、プロジェクトディレクトリから Claude Code を再起動してください。

`host.log` に記録されるのはホストに届いた呼び出しだけです。Claude Code は各ツール呼び出しをまずプラグインで確認します（`tool.check`）。この段階で拒否された呼び出しは MCP Host に届かないため、`.graphtraj/claude-host/host.log` には記録が残りません。Claude Code セッションに表示されたツールエラーを確認し、`/plugin` でプラグインの状態を確認してください。`graphtraj` のツールやプラグインがまったく表示されない場合は、設定の書き込み後に Claude Code を再起動したか確認してください。
