# Codex を Main にする

対話型の `codex` セッションに `subagents` と `tasks` を提供する `graphtraj` MCP サーバーを設定すると、そのセッションが GraphTraj Main になります。すべてのホストに共通するルールについては、[Main ホスト](README.md#continuing-main-from-any-runtime)を参照してください。

<a id="configure"></a>
## 設定

プロジェクト初期化と同時に Codex を自動接続するには、次を実行します。

```bash
graphtraj setup --yes --host codex
```

これにより、`.codex/config.toml` に `[mcp_servers.graphtraj]`（有効な `graphtraj-mcp` の絶対パス）を冪等にマージし、`.codex/hooks.json` に `python -m graphtraj.runtimes.codex.stop_hook` 向けの `SessionStart`・`Stop`・`SessionEnd` フックをマージして、`.agents/skills/graphtraj/SKILL.md` をコピーし、これらのローカルファイルをルート `.gitignore` に追記します（既存の Codex 設定やユーザー定義フックは保持されます）。`graphtraj uninstall --project <dir>`（適用時は `--yes`）はプロジェクト内の `.codex/config.toml`・`.codex/hooks.json` から GraphTraj のエントリのみを除去し（空になった場合のみファイルを削除）、`.agents/skills/graphtraj/` を削除します（`~/.codex/` には一切触れません）。

手動で設定する場合は、ユーザーの `config.toml` または信頼済みプロジェクトの `.codex/config.toml` に、`cwd` をプロジェクトルートへ設定した stdio サーバーとして `graphtraj-mcp` を登録します。

```toml
[mcp_servers.graphtraj]
command = "graphtraj-mcp"
args = []
cwd = "/absolute/path/to/your-project"
```

`graphtraj-mcp` は GraphTraj インストール環境の `bin` ディレクトリにあります。Codex の `PATH` にそのディレクトリが含まれていない場合は、フルパスを指定してください。Codex 側の通常の設定と信頼（trust）管理を適用したうえで、セッションを開くか再読み込みします。

<a id="start-it"></a>
## 起動方法

プロジェクトディレクトリから対話型の `codex` セッションを起動します。`SessionStart`（起動、再開、またはクリア時）のタイミングで Main としての制御権を取得します。

Codex Main 向けのホストイベントは、`codex app-server proxy` を経由してその `CODEX_HOME` の共有バックグラウンドサーバーへ送られるため、その共有サーバー上で動作している Session にのみイベントが届きます。共有バックグラウンドサーバーをバイパスするオプション（`-c`、`--enable`、`--disable`、`--search`、`--oss`、`--no-daemon`）は避けてください。バイパスされた状態で起動すると、Codex は起動時に "Running without the shared background server" と表示します。

`codex exec` は 1 ターンだけ実行して終了するため、Main として使う場合は無人テスト用途にのみ適しています。ルートエージェントの終了やメンバーからのリクエストといったプッシュ通知は一切届かないため、`subagents` の `status` や `requests` でポーリングする必要があります。

<a id="notices"></a>
## 通知

メンバーが終了したり、リクエストを送ったり、成果物を返したりすると、Codex Main はターン中にそれらをホストイベントとして受信します。プッシュに失敗した場合、該当エージェントの `status` には `last_result.notification`（例：`unavailable`）と `last_result.notification_error`（`code` と `message`）が報告されます。`thread not found` エラーが出ている場合は、その Session が共有バックグラウンドサーバー上で動作していません。上記のバイパス系オプションを外して Main を再起動してください。

<a id="completion-checking"></a>
## 完了チェック

アクティブな Main に対して `graphtraj bind-finalize --summary-issue <reference>` を実行すると、`python -m graphtraj.runtimes.codex.stop_hook` を指す `SessionStart`・`Stop`・`SessionEnd` フック定義が出力されます。出力内容を確認し、Codex 自身のフック設定と信頼設定を通じて取り込んでください（GraphTraj が自動的にフックをインストールしたり信頼したりすることはありません）。すでに実行中の Codex Main であっても、信頼済みの `Stop` フックが発火すれば再起動なしで不足していた関連付けを確立できます。詳しくは[Main の完了チェック](../../../manuals/task-delivery/guide.md#main-completion-checking)を参照してください。

既定では、Main のターン終了後に 600 秒静かな状態が続いてからチェックを実行し、`actionable` の結論は同じスレッドで新しいターンを開始します。[完了チェックの静粛待機](README.md#完了チェックの静粛待機)を参照してください。

<a id="troubleshooting"></a>
## トラブルシューティング

- **`graphtraj` のツールが見えない。** ユーザー設定または信頼済みプロジェクト設定に MCP エントリが存在し、`graphtraj-mcp` が実行可能であることを確認してください。
- **通知が一向に届かない。** `subagents` の `status` で `last_result.notification_error` を確認してください。`thread not found` は Main が共有バックグラウンドサーバー上で動いていないことを意味します。
- **`main-continued`。** 別のホストが Main を引き継ぎました。制御権を取り戻すには、`codex` を再開または再起動してください。
