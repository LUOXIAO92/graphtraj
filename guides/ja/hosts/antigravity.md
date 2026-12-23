# Google Antigravity を Main にする

**対応状況。** macOS 上の Antigravity CLI（`agy`）の実機セッションで検収され、本番運用で使用されています。Antigravity 2.0 デスクトップアプリおよび Antigravity IDE も同じワークスペースプラグインのファイル構成を使用しますが、実機ホストでの試行はまだ行われておらず、Windows も未試行です。基盤となるプラグイン仕様については、Graftling の [Antigravity ガイド](https://github.com/LUOXIAO92/graftling/blob/main/docs/ja/install/antigravity.md#plugin-contract)を参照してください。

すべてのホストに共通するルールについては、[Main ホスト](README.md#continuing-main-from-any-runtime)を参照してください。

<a id="what-this-host-launches"></a>
## このホストが起動するもの

Main として動作する際、GraphTraj が新しく Antigravity の会話を立ち上げることはありません。実行する `agentapi` コマンドは、すでに担当している会話に対する `send-message` のみであり（[通知と承認](#notices-and-approvals)を参照）、`agy -p` や Antigravity の SDK を実行することもありません。また、[完了チェック](#completion-checking)用の独立したチェッカーとして、改変なしの公式 `agy acp --stdio` を起動します。さらに Antigravity は子ランタイムとしても利用でき、`antigravity` ロールを持つ Runner のタスクメンバーや `subagents` の `create` による子エージェントは、[Antigravity の子エージェント](../runtimes.md#antigravity-children)に記載のとおり Graftling を通じて公式の `agy acp --stdio` を実行します。ランタイム名は大文字・小文字を含めて厳密に一致する必要があり、`Antigravity` のように大文字・小文字が異なる名前はランタイムとして認識されません。

<a id="configure"></a>
## 設定

プロジェクト初期化と同時に Google Antigravity を接続し、ワークスペースプラグイン生成・エントリ Skill（`.agents/skills/graphtraj/SKILL.md`）コピー・ルート `.gitignore` 更新をまとめて行うには、次を実行します。

```bash
graphtraj setup --yes --host antigravity          # 管理対象 Sidecar を省く場合は --no-sidecar を追加
```

あるいは、GraphTraj インストール環境（インストール済みの `graftling` が `graftling.antigravity` を提供している必要があります）からワークスペースプラグインを直接プレビュー／書き込みできます。

```bash
python -m graphtraj.runtimes.antigravity.host configuration --project /path/to/project
python -m graphtraj.runtimes.antigravity.host configuration --project /path/to/project --write
```

どちらのコマンドも `--gemini-config-dir <dir>`（Antigravity のユーザー設定ディレクトリ、デフォルトは `~/.gemini/config`）および `--no-sidecar`（そのディレクトリを一切変更しない。[ホストが agentapi を受け取る仕組み](#how-the-host-gets-agentapi)を参照）を受け付けます。

`--write` を付けなければ何も書き込まれません。`--write` を付けると、以下のファイルを出力します。

- `.agents/plugins/graphtraj/plugin.json`（`name` は `graphtraj`）。
- `.agents/plugins/graphtraj/mcp_config.json`：`subagents` と `tasks`（どちらも eager）を提供する stdio サーバー `graphtraj`。プロジェクトディレクトリ内で、この環境の Python から `-P -m graphtraj.runtimes.antigravity.host serve --config <host configuration>` として起動されます。POSIX 環境では、既存の `PATH` の順序を保ったまま実在する標準のユーザー／パッケージマネージャー向けバイナリディレクトリ（`~/.local/bin`、`/opt/homebrew/bin`、`/opt/homebrew/sbin`、`/usr/local/bin`）を重複なく追記する冪等な `env.PATH` も書き出され、`--write` を再実行しても `env` 内の他のカスタムキーは保持されます。POSIX 上で `serve` が起動する際にも同じ `PATH` 正規化を自身のプロセス環境に適用し（`task_backup` も `PATH` に `gh` がない場合は同じ標準 POSIX ディレクトリへフォールバックして探索します）、Antigravity が最小限の `PATH` でホストを起動した場合でも `gh` や `agy` などのコマンドを解決できます。**現時点での検証状況。** この POSIX `PATH` 正規化と `gh` フォールバック探索は自動テストでのみ実行されており、実機の Antigravity でのエンドツーエンド検証はまだ行われていません。
- `.agents/plugins/graphtraj/hooks.json`：フックグループ `graphtraj`。`SessionStart`、`PreInvocation`、`PreToolUse`（タイムアウト 60 秒）、`PostToolUse` ではそれぞれ `python -P -m graftling.antigravity.hook --config <host configuration> --plugin graphtraj --server graphtraj --tool subagents --tool tasks <event>` を実行し、`Stop` では[完了チェック](#completion-checking)の `python -P -m graphtraj.runtimes.antigravity.stop_hook --config <host configuration>`（タイムアウト 600 秒）を実行したあと、同じ Graftling のフックコマンドへイベントを引き渡します。
- `.agents/plugins/graphtraj/register_agentapi.py`（Windows 以外）：Python 標準ライブラリのみで動作するスクリプト。`--no-sidecar` 指定時にも書き出されます。
- `.graphtraj/antigravity-host/config.json`：`root`、`cwd`、`channel_file` に加え、任意で追加できる `checker`（[完了チェック](#completion-checking)を参照）を保持するホスト設定ファイル。
- `--no-sidecar` が指定されていない場合（かつ Windows 以外）、Antigravity のユーザー設定ディレクトリ内に管理対象 Sidecar を作成します。具体的には、`command`・`args`（この Python による `-P -m graphtraj.runtimes.antigravity.host sidecar --project <absolute project>`）・`restart_policy`（`on-failure`）・`description` のみを持つ `sidecars/graphtraj-<16 hex digits>/sidecar.json` を作成し、`config.json` に `"sidecars": {"graphtraj-<16 hex digits>": {"enabled": true}}` をマージします。ID はプロジェクトの絶対パスから導出されるため、プロジェクトごとに固有のエントリになります。

`--write` を再実行しても更新されるのはこれらの値のみであり、他のサーバー、他のフックグループ、任意の階層にあるその他のキー、既存の `root` や `channel_file`、および Antigravity の `config.json` 内の他のすべての設定や Sidecar はそのまま保持されます。既存ファイルのパースに失敗するか中身が JSON オブジェクトでない場合、何も書き込まずに該当ファイル名を示して中断します。プロジェクトを移動したり再インストールしたりした後は、`--write` を再実行してください。

Sidecar のみを取り除くには、以下を実行します。

```bash
python -m graphtraj.runtimes.antigravity.host uninstall --project /path/to/project
```

このコマンドは該当プロジェクトの `sidecar.json`（フォルダ内に他のファイルがなければフォルダごと）、`config.json` 内のエントリ、およびプラグイン内の `register_agentapi.py` を削除し、削除または変更したパス（`config.json` は編集）を JSON リストとして出力します。他の設定や Sidecar、残りのプラグインファイル、およびホスト設定はそのまま残ります。同じく `--gemini-config-dir` を指定でき、`--no-sidecar` を付けた場合はスクリプトのみを削除します。

ワークスペースプラグイン（`.agents/plugins/graphtraj/` と空になった親ディレクトリ）、このプロジェクトの管理対象 Sidecar、デスクトップアプリのプロジェクトインデックスエントリ、および使用量キャッシュを一括で削除する場合——あるいは削除済みプロジェクトが残した Sidecar を整理する場合——は、`graphtraj uninstall` を使用します。

```bash
graphtraj uninstall --project /path/to/project        # read-only preview
graphtraj uninstall --project /path/to/project --yes  # apply (keeps .graphtraj/)
graphtraj uninstall --orphans --yes                   # clean Sidecars and index entries for deleted projects
graphtraj uninstall --global --yes                    # remove all graphtraj-* Sidecars and ~/.graphtraj/
```

`--yes` がなければ何も書き込まれません。`--yes` は対象プロジェクト（`--global` の場合はインデックス登録済みのいずれかのプロジェクト）で GraphTraj のホストチャネルまたは Runner ワーカーが稼働中の場合は実行を拒否し、`<project>/.graphtraj/` や Antigravity の他の設定、`graphtraj-*` 以外の Sidecar には手を加えず、`~/.gemini/antigravity-cli/` を変更することも決してありません。`--global` 指定時に `~/.graphtraj/projects.json` が破損している場合は実行が拒否されるため、先にユーザー自身で修正または削除してください。

<a id="start-it"></a>
## 起動方法

自分自身でプロジェクトを Antigravity で開き（CLI の場合はプロジェクトディレクトリ内で `agy` を起動）、ワークスペースを信頼（trust）して、`graphtraj` プラグインが有効になっていることを確認します。そのプラグインを初めて使うフォルダでは、ワークスペースを信頼しただけではフックしか有効になりません。最初のプロンプトを送る前に、`/plugin` と入力して `graphtraj` を有効化し、続けて `/mcp` でツールを読み込んでください。モデルからは `mcp_graphtraj_graphtraj_subagents` および `mcp_graphtraj_graphtraj_tasks` として見えるか、または Antigravity の `call_mcp_tool`（`ServerName` は `graphtraj_graphtraj`）経由で呼び出されます。

各呼び出しは、`PreToolUse` フックがその呼び出し自体を事前登録したトップレベルの会話に対してのみ処理され、フックはサーバーを起動した Antigravity プロセスからのみ受け付けられます（モデルの `run_command` などのツール呼び出しや子エージェントからのフックは一切受け付けません）。`agy` はネイティブサブエージェント（`invoke_subagent`、`/swarm`）に対して親マーカーを付与せず、同じフック入力と同じ `agy` プロセスで実行するため、ホストはその `agy` セッション内でユーザープロンプトを伴う `SessionStart` または `PreToolUse` が最初に到達した 1 つの会話に厳密にバインドします（`agy` はホストの待受完了前に `SessionStart` を走らせることがあるため、`PreToolUse` も対象になります）。同一セッション内のそれ以外の会話はすべて `PreToolUse` で拒否され、Main になることはありません。あなた自身が開いた 2 つ目の会話も同様に拒否されるため、新しいセッションを始める際は一度 `agy` を終了して起動し直してください。

バインドされた会話はランタイム `antigravity` の Main Session として動作します。ホストプロセス内での最初の制御呼び出しで制御権を取得し、別の Main がプロジェクトを引き継いだ後は、Antigravity がホストを再起動するまでここでの制御呼び出しは `main-continued` で失敗します。

<a id="notices-and-approvals"></a>
## 通知と承認

メンバーの終了やリクエストは `subagents` の `wait` および `status` を通じて届きます。どちらでもまだ表示されていない未処理の通知は、次のうち先に成立した経路で担当の会話へ 1 度だけ届けられます。

- **アイドル状態の会話へのプッシュ配信。** 会話のターンが終了し（`Stop` フック）、準備中または実行中の呼び出しが 1 つもない状態になると、ホストは `agentapi send-message <conversationId> <text>` を実行します。メッセージはその会話にのみ送られ、そこで新しいターンを開始します。対象には、この Main 宛てにキューイングされたすべての通知——メンバーの終了・失敗、`notify_parent` 付きの `submit_report`、`submit_result`、権限確認や対話リクエスト、実行予算の通知（別プロセスの Runner ワーカーが積んだものを含む）——が含まれます。同時に到着した通知やターン中に到着した通知は、そのターンの `Stop` 後に 1 通のメッセージにまとめて送られます。ホストが保持する `ANTIGRAVITY_*` 環境変数（後述）はその `agentapi` プロセスにのみ渡され、ログやファイルに書き出されることは一切ありません。これ以外の `agentapi` コマンドが実行されることはありません。またホストがメモリ上に有効な `ConversationService` エンドポイントを保持している間、監視スレッドは新規検出またはターン状態変化のあった管理下 Antigravity 子エージェントおよび Runner メンバーの会話を自動アーカイブし（担当中の会話および `main-sessions/`・`continuity.jsonl` に記録されたすべての Main セッションは厳密に除外）、退役時や `graphtraj sessions clean --apply` 実行時にもそのメモリ内エンドポイントを `DeleteConversation` 削除へ引き渡します。
- **`main_notices`。** ホストが次に実行する `subagents` または `tasks` の結果に添付されます（呼び出しが成功したか業務エラーを返したかを問いません）。

ホストが保持する `agentapi` が見つからない、拒否された（送信のたびに再検証されます）、起動できない、あるいは 30 秒以内に終了しない・非ゼロ終了した場合、ホストは通知を元の順序のままキューへ戻し、`host.log` に `subagents-notice push failed: <reason>` を 1 行だけ記録します。このログ行に変数の値やコマンド出力は一切含まれません。戻された通知は、その後の `wait`、`status`、次の結果の `main_notices`、または次の `Stop` 後のプッシュで届きます（失敗したプッシュが単独で自動再試行されることはありません）。担当する会話が決まる前や、ホストが停止処理に入った後はプッシュを行いません。

<a id="how-the-host-gets-agentapi"></a>
### ホストが agentapi を受け取る仕組み

`agy` CLI は `PATH` に `agentapi` を含めず、`ANTIGRAVITY_*` 環境変数も持たせない状態でプラグインのサーバーを起動するため、起動直後のホストはプッシュ手段を持っていません。それを受け取るまでの間、通知は `wait`、`status`、`main_notices` で読まれるのをキュー内で待ち、ホストが `agentapi` を受け取った時点で即座にプッシュされます。Antigravity がこれらの変数を伴って起動する 2 種類のプロセスから、Graftling のハンドシェイク（ホストのチャネルファイルの横に作られるモード 0600 の空ロックファイル 1 つと名前付きパイプ 2 本）を通じてメモリ上でのみ引き渡すことができます。ソケットは使用せず、ファイルに値が書き込まれることもありません。

- **管理対象 Sidecar（メイン経路）。** `configuration --write` が有効化した Sidecar を Antigravity が起動します。Sidecar はこのプロジェクトのホストを待ち受け、`agentapi` をまだ持たない新しいホストプロセスごとに自動登録するため、会話側でコマンドを実行する必要は一切ありません。
- **会話内での 1 回限りのハンドシェイク（フォールバック）。** `--no-sidecar` 指定時など、ホストが利用可能な `agentapi` を持っていない間、担当するトップレベル会話の `SessionStart` または `PreInvocation` フックがシステムメッセージを 1 件追加し、標準サンドボックス内の `run_command` で `/usr/bin/python3 -I <project>/.agents/plugins/graphtraj/register_agentapi.py --config <host configuration>`（存在しない場合は `python3` またはこの環境の Python）を 1 度だけ実行するよう依頼します。手動で `python -m graphtraj.runtimes.antigravity.host register-agentapi --project <dir>` を実行しても同じ効果が得られます（`uninstall` 後などでプラグインに `register_agentapi.py` がない場合は、案内メッセージもこちらのコマンドを示します）。いずれもホストが `agentapi` を受理したかどうかだけを表示し、変数の値を出力することはありません。依頼は 1 つの会話につき最大 1 回だけであり、ホストが `agentapi` を保持した後はフックは何も追加しません。

ホストを起動した Antigravity プロセス配下以外のプロセスからの登録、担当外の会話を指定した登録、あるいはプロジェクト内・一時ディレクトリ内・第三者が書き込み可能なディレクトリ内にある `agentapi` を指定した登録は拒否されます。Antigravity が最初からこれらの変数を設定してサーバーを起動した場合は、ホストはそれをそのまま使用します。

**現時点での検証状況。** このホストのプッシュ、Sidecar、およびハンドシェイクは、自動テスト内のスタブ（`ANTIGRAVITY_*` 変数なし・`PATH` に `agentapi` なしでサーバーを起動）に対してのみ実行されています。Graftling 単体のホストでは実機の `agy` セッション上でハンドシェイクの構成要素が確認されていますが、GraphTraj 側の結線はまだ実機の Antigravity ホストでは試行されていません。

レビューを要する操作（差分を伴うロール変更、所有者をまたぐ退役や交代、差分を伴うランタイム接続の保存、および `config.yml` で `execution_budget.require_human_approval: true` を明示的に有効化した場合の稼働中 `task_extend_budget` と正の追加時間を伴う `approved_recovery`——既定は `false` で無人運用時の増分延長を妨げません）は、MCP elicitation ではなくワークスペースプラグインのネイティブな `PreToolUse` `force_ask` 確認ダイアログでユーザーに確認を求めるため、`agy` CLI、Remote Control、Antigravity 2.0 デスクトップアプリ、および IDE のいずれでも同じ承認フローで動作します。`PreToolUse` の段階でホストは副作用なしに正確なローカライズ済みレビュー要約を構築し、解決済みリクエストと対象状態の 1 回限りスナップショットをその呼び出し関連付けにバインドします。ユーザーが拒否するとツール呼び出しは実行されず何も書き込まれません。許可された場合、`tools/call` 実行時にホストはその事前承認が未消費であること、`arguments_file` が改変されていないこと、対象状態にドリフトがないことを検証し、一致しなければ fail-closed で書き込みを拒否します。未消費の事前承認は `PostToolUse`、`Stop`、または `SessionStart` で直ちに破棄されます。**現時点での検証状況。** この `PreToolUse` `force_ask` 承認フローは、スタブのホストとフックを用いた自動テストでのみ実行されており、実機の Antigravity でのエンドツーエンド検証はまだ行われていません。

<a id="completion-checking"></a>
## 完了チェック

プラグインの `Stop` フックは毎ターンの終了後に動作し、トップレベルの Main 会話のみをチェックします。完了チェッカー自身、GraphTraj メンバー、Antigravity のサブエージェント（自身と異なる `rootConversationId`、`parentConversationId` の存在、またはユーザー入力なし）、およびユーザーがキャンセルしたターン（`terminationReason` が `USER_CANCELED`）はスキップし、その理由を Runner ディレクトリ内の `main-sessions/antigravity-stop-skips.jsonl` に記録します。最初にチェックされた `Stop` は、Claude Code と同様に会話を関連付けます。チェック完了後、イベントは Graftling 本体の `Stop` 処理へ引き継がれるため、ターン終了時の通知プッシュも通常どおり行われます。

以下の条件に当てはまる場合、チェッカーは起動せずモデルへの問い合わせも行われません。

- プロジェクトにローカルタスクが存在しない場合（簡潔な `completed` 結果となります）。
- この Main が直接作成した子エージェントに未処理のリクエストまたは未判定の提出済み成果物がある場合（対象を示して `actionable` となります）。
- 同じターン終了、アシスタントのテキストのみのターン、またはタスクやメンバーの事実を変化させなかったメンバー通知に対して、すでに有効な判定結果が存在する場合（同じ結果が再利用され、二重に表示されることはありません）。
- ユーザーが作業を一時停止している場合（Main が `tasks` ツールの `bind_main_finalize` で `paused` を `true` または `false` として明示的な一時停止・再開を記録します）。

上記以外の場合、フックは独立したチェッカーとして `PATH` 上の公式 `agy acp --stdio` を空の一時ディレクトリ内で起動します。このとき `--add-dir` でプロジェクトのタスク状態ディレクトリのみを渡し、`ANTIGRAVITY_*`・`GRAFTLING_*`・`GRAPHTRAJ_*` 環境変数は一切渡しません。チェッカーは `session/new` で新規セッションを開き、Main 自身の会話を読み込んだり継続したりすることはありません。`agy` がチェッカー内にプロジェクトのワークスペースプラグインを読み込むことはありますが、`Stop` フックはチェッカーをスキップし、ホストもそこでの MCP サーバー接続を拒否するため、チェッカーはプロジェクトツールを持たず再帰的にチェックを始めることもありません。`agy` が読み取り専用ツール（kind が `read` または `search`。プロジェクトファイルや Main のトランスクリプトの読み取りなど）の権限を求めた場合、チェッカーはそれを都度許可します。それ以外の kind はすべて拒否するため、書き込み・変更・コマンド実行は一切行いません。判定を出さずに終了したチェッカーは、停止理由と拒否した kind を伴うエラーとして扱われます。判定結果の前に前置きがあってもよく、判定自体は ```json フェンス内に記述できます。1 回限りのプロンプトには、`agy` 自身のシステムプロンプトに続いて、まず固定のチェッカー指示とタスク状態へのアクセス案内が入り、その後に最新の `<CONTEXT_SUMMARY>` 以降スナップショット時点までの Main の直近ターン（ユーザー入力、アシスタントテキスト、およびツール呼び出しごとに名前と要約を 1 行ずつ。ツール結果と思考ブロックは省略）が、`transcriptPath` とスナップショットのバイトオフセットとともに渡されます。したがって連続するチェックは同じ先頭テキストから始まります。

チェッカーは、Main のトランスクリプトに記録されたそのターン最後のモデルステップのモデルを使用します（`agy` のモデル ID は末尾に思考レベルを含みます）。別のモデルを使いたい場合は、チェックアウト固有の設定であり `configuration --write` でも保持される `.graphtraj/antigravity-host/config.json` に以下を追加してください。

```json
"checker": {"model": "<a model id your agy offers>", "reasoning_effort": "low"}
```

どちらのキーも任意で、`reasoning_effort` は `agy` の `thought_level` を設定します。

ホストが `agentapi` を保持している間、ここで説明するチェックは既定で Main が 600 秒静かな状態を保った後に、`Stop` フックではなく独立したバックグラウンドプロセスで実行され、`actionable` の結論は下記の `continue` 応答ではなく通知としてアイドル中の会話へプッシュされます。[完了チェックの静粛待機](README.md#完了チェックの静粛待機)を参照してください。`agentapi` がない場合、フックはその場でチェックし、下記のとおり応答します。agy のワークスペースフックにはセッション終了イベントがないため、ホストが動いたまま会話が終了した場合、その保留中のチェックは静粛期間の満了後に実行されます。

判定結果に応じた動作は以下のとおりです。

- **actionable**：フックが `{"decision": "continue", "reason": <message>}` を返し、同じ Main が指摘された残作業を続行します。
- **completed**、**waiting**、**error**：フックが `{}` を返し、ターンが終了します。`agy` の公開仕様における `Stop` 出力には、停止を許可しながらメッセージを表示するフィールドがないため、メッセージは Runner ディレクトリの `main-sessions/antigravity-stop-messages.jsonl` に書き出されます。また、使用量を含むチェッカーの完全な記録は Main バインディング横の `checks/*/execution.yml` に保存されます。
- チェック実行中にユーザーが新しいリクエストを入力した場合、フックはチェッカーへ `session/cancel` を送り、チェックは静かに `cancelled` として終了し、次のターン終了時に改めてチェックが行われます。早期終了したフックが残したチェッカーは、次の `Stop` で停止・記録されます。フックプロセスがメモリ上に有効な `ConversationService` エンドポイントを保持している場合（起動する `agy acp` 子プロセス環境からは引き続きすべての `ANTIGRAVITY_*` 変数を除去します）、`session/new` 直後にチェッカー会話を即座にアーカイブして実行中に App 受信トレイへ現れないようにします。終了時（正常・エラー・タイムアウト・キャンセルのいずれでも）には、`checks/<sha256>/` の証跡と Main の会話を保持したまま一時的なネイティブ `agy` 会話をベストエフォートで削除します（エンドポイントがあれば `DeleteConversation` に加え `agy conversations clean --yes` と `brain/<id>` 削除を実行）。過去の帰属残留は `graphtraj sessions clean` で fail-closed にプレビューまたは削除できます。

使用量（usage）の行はこのチェック分のみを対象とします。input は `agy` の `inputTokens` と `cachedReadTokens` の合計（`agy` は両者を別々に報告します）、cached は `cachedReadTokens`、reasoning は `thoughtTokens`（output の内数）、tools はチェッカーのツール呼び出し回数です。`agy` はモデルリクエスト回数を報告しないため、そこは不明（unknown）のままとなります。

**現時点での検証状況。** 完了チェックは自動テスト内の `agy acp` スタブに対してのみ実行されています。実機の `agy` が 600 秒のフックタイムアウトおよび `{"decision": "continue"}` を仕様どおり尊重するかどうか、またコンテキスト圧縮ステップの正確な形式については、まだ実機で観測されていません。

<a id="stop-and-refusals"></a>
## 停止処理と起動拒否

Antigravity がサーバーの標準入力を閉じるか SIGINT / SIGTERM で停止させると、ホストはまずハンドシェイク用ファイルを削除して通知プッシュを止め、続いて実行中の処理を 10 秒以内にシャットダウンし、`subagents host stopped: Antigravity ended the session (signal).` をログに記録します。起動時に渡された `ANTIGRAVITY_*` 環境変数は `agentapi send-message` プロセス専用に保持したうえでホスト自身の環境からは除去され、Sidecar やハンドシェイクから受け取った変数も同様にメモリ上でのみ保持されます。ホストが起動する他のいかなるプロセスにもそれらは継承されません。

ホストが起動を拒否した場合でも、すべての呼び出しに対して拒否理由を返し、同じ理由を `.graphtraj/antigravity-host/host.log` に記録します。これは、子エージェント配下で起動された場合、生存している親プロセスがない場合、設定された `cwd` 以外で起動された場合、設定ファイルが読み取れない場合、またはすでに別の GraphTraj Antigravity ホストがそのプロジェクトを担当している場合（`host-busy`）に発生します。

<a id="troubleshooting"></a>
## トラブルシューティング

- **すべての呼び出しが `authority-denied` になる。** フックが呼び出しを事前登録していません。まだ一度もフックがホストに届いていない段階では、エラーメッセージにワークスペースの信頼とプラグインに関する案内が表示されます。ワークスペースを信頼し、`graphtraj` を有効化してください。なお、メッセージ内では Graftling のデフォルトログ位置が案内されますが、このホストの実際のログは `.graphtraj/antigravity-host/host.log` です。
- **2 つ目の会話が拒否される。** 1 つの `agy` セッション内で Main として動作できるのは最初の会話のみです。一度 `agy` を終了し、起動し直してください。
- **`main-continued`。** 別のホストが Main を引き継ぎました。制御権を取り戻すには Antigravity を再起動してください。
