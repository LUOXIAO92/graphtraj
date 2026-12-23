# 子ランタイム（Child Runtimes）

子エージェントは、メインエージェントのホストを変更することなく異なるランタイム上で実行できます。GraphTraj は Graftling を通じて子エージェントを起動するため、すべての子エージェントに共通する基本ルールは Graftling のドキュメントが一元的な情報源となります。

- [設定（Configuration）](https://github.com/LUOXIAO92/graftling/blob/main/docs/ja/configuration.md)：[接続（connections）](https://github.com/LUOXIAO92/graftling/blob/main/docs/ja/configuration.md#connections)、[DSH 子エージェントのプロバイダー・ホーム・キー](https://github.com/LUOXIAO92/graftling/blob/main/docs/ja/configuration.md#a-dsh-childs-provider-home-and-key)、[子エージェントの環境変数に渡される内容](https://github.com/LUOXIAO92/graftling/blob/main/docs/ja/configuration.md#what-a-childs-environment-holds)、および[モデルと権限モード](https://github.com/LUOXIAO92/graftling/blob/main/docs/ja/configuration.md#models-and-permission-modes)。
- [Pi 子エージェントに必要なツール](https://github.com/LUOXIAO92/graftling/blob/main/docs/ja/install/pi.md#what-a-pi-child-needs)。
- [Windows](https://github.com/LUOXIAO92/graftling/blob/main/docs/ja/windows.md) および[対応状況と制限事項](https://github.com/LUOXIAO92/graftling/blob/main/docs/ja/status-and-limits.md)。
- ランタイムごとに子エージェントが使用できるツールと、ホスト設定を超える呼び出しの承認方法：[`PUBLIC_API.md` セクション 2](https://github.com/LUOXIAO92/graftling/blob/main/PUBLIC_API.md#2-creating-a-child-runtime-preset-model-reasoning-effort)。

このページでは、GraphTraj がそこへ追加する要素——ロール、タスクワークツリー（Task Worktree）、`tasks` ツール、およびランタイム固有の設定——について説明します。共有モデルやプロバイダーの設定には [`graphtraj connections`](../../manuals/setup-project/guide.md#share-runtime-connections-across-projects) を使用してください。

<a id="prepare-each-runtime"></a>
## 各ランタイムの準備

| ランタイム | 準備と制限事項 |
| --- | --- |
| Codex (`codex`) | インストールおよび認証済みの Codex CLI。ネイティブの権限と承認機構がそのまま有効になります。 |
| Claude Code (`claude`) | 別途認証済みの公式 CLI 2.1.299 以降。構造化 CLI 入出力、ネイティブの権限プロンプト、および必須のネイティブサンドボックスを使用します。`PATH` または `~/.local/bin/claude` から `claude` を検出します。 |
| Pi (`pi`) | インストール済みの Pi バックエンド、既存の Pi 設定、`agent_sandbox` を持つ Python、および子の `PATH` 上にある `srt`・`node`・ripgrep が必要です（[Pi 子エージェントに必要なツール](https://github.com/LUOXIAO92/graftling/blob/main/docs/ja/install/pi.md#what-a-pi-child-needs)を参照）。ロールの任意項目 `pi.sandbox_python`、`pi.sandbox_path`、`pi.agent_dir` でそれらのパスを指定できます。 |
| DeepSeek Harness (`dsh`) | ネイティブのサブプロセス・サンドボックスをサポートするホスト上の DSH `0.2.0-rc.2` 以降。プロバイダー、エンドポイント、キーの扱いは Graftling の [DSH 子エージェントのルール](https://github.com/LUOXIAO92/graftling/blob/main/docs/ja/configuration.md#a-dsh-childs-provider-home-and-key)に従います。ネイティブの交代（replacement）およびリカバリー承認ルートは利用できず、ネイティブのファイルツールはタスクワークツリー外のファイルを読み取れます。 |
| Google Antigravity (`antigravity`) | 別途ログイン済みの Antigravity CLI（`agy`）。Graftling はそのログイン状態のまま、改変なしの公式 `agy acp --stdio` を実行します。Runner のタスクメンバーおよび `subagents` の `create` による子エージェントに対応しています。[Antigravity の子エージェント](#antigravity-children)を参照してください。 |

GraphTraj を実行するホストは、選択されたランタイムの実行ファイル、認証情報、プロジェクトファイル、およびサブプロセス・サンドボックスにアクセスできる必要があります。ロールの権限設定がランタイム側のファイルシステム制限をバイパスすることは一切ありません。管理下の子セッションは対話型ランタイム App の受信トレイから隠された状態を保ち（たとえば Codex の `subAgent` スレッドソースや、Antigravity が認証情報に触れず既定の `~/.gemini/antigravity-cli` ストアで動作しつつホストのメモリ内 `ConversationService` で自動アーカイブする仕組み）、退役時には GraphTraj トレースと正規化済み Session v5 アーカイブを保持したままネイティブセッションのベストエフォート削除を実行します。帰属が確認できる過去のネイティブ残留セッションのプレビューや fail-closed 削除（空になった `~/.gemini/graftling-children` ディレクトリの回収を含む）には `graphtraj sessions clean`（または MCP `session_cleanup`）を使用でき、Main・稼働中メンバー・一般ユーザー会話には一切触れません。

<a id="where-a-task-members-child-starts"></a>
## タスクメンバーの子エージェントが起動する場所

タスクメンバーが `workspace` を指定せずに `create` を呼び出すと、どのランタイムであっても子エージェントはそのメンバーの Worktree 内で起動し、実行結果と記録の双方でそのパスが `workspace` として報告されます。さらに下位の子孫エージェントもそのパスを継承し、より狭い範囲へ絞り込むことしかできません（呼び出し元のカレントディレクトリによって上書きされることはありません）。Main の子やタスクに属さないエージェントの子は、ホストのディレクトリに留まります。メンバーの記録が読み取れない場合や Worktree が存在しない場合、`create` はより広いディレクトリへフォールバックせず `workspace-denied` で失敗します。

`codex.unix_sockets` と `local_websocket.worktrees` は作業ディレクトリとの完全一致で判定されるため、タスクメンバーの Codex 子エージェント向けのエントリには、プロジェクトルートではなくそのメンバーの Worktree を指定する必要があります。

プロジェクト内の複数のロールが同じランタイムを共有している場合、`subagents` の `create` では `configuration` 内でロールを明示する必要があります。また、`wait` の呼び出しには `agent` と明示的な有限の `timeout_seconds` が必須です。

<a id="the-tasks-tool-on-a-child"></a>
## 子エージェント上の `tasks` ツール

GraphTraj プロジェクト内で `subagents` を通じて作成されたすべての子エージェントには、どのランタイムでも GraphTraj のサーバー名のもとで `subagents` と並んで `tasks` が提供されます（タスクメンバーと同じ `mcp__graphtraj__subagents` および `mcp__graphtraj__tasks`。`agy` では `mcp_graphtraj_subagents` および `mcp_graphtraj_tasks` という名前になります）。このサーバーはその所有者専用です。Claude の子エージェントは他の MCP 設定を読み込まず、Codex の子エージェントでは同名のキャプチャ済みサーバーがこのエントリで置き換えられます。

これらの子エージェントに対して、`tasks` はタスクメンバーと同じ discover / describe フローを通じて汎用メソッド（`setup-project`、`task-breakdown`、`task-delivery`、`research`、`concept-clarification`）のみを公開します。`describe` はインストール済みマニュアルの `manual_ref` を返し、Claude のメンバーおよび子エージェントはその単一ディレクトリのみを読み取り専用で参照できます。実行系の機能（`submit_result`、`decide_result`、`swarm`、`task_graph` など）は公開されず、`Unknown feature` で失敗します。呼び出しは常にその子エージェント自身の Agent として実行され、Main や親として実行されることはありません。`disallowed_tools` に含まれていない限り、`tasks` の呼び出しに承認は不要です。

それ以外のツールについては、`create`（または `config.yml` のプリセット）でそのランタイムのツール名を使って `tools` や `disallowed_tools` を指定しない限り、各ランタイムのローカル設定に従います。タスクメンバーは固定された Claude ツール一覧を維持します。

<a id="antigravity-children"></a>
## Antigravity の子エージェント

Runner がタスクメンバーとしてディスパッチした場合でも、`subagents` の `create` が起動した場合でも、`antigravity` ロールは Graftling の Antigravity 実行基盤で動作します。公式の `agy acp --stdio` を起動し、`agy` のログイン情報を読み取ったり転送したりすることは一切ありません。プロトコル、承認、中断、再開、およびセッションアーカイブは Graftling の [Antigravity ガイド](https://github.com/LUOXIAO92/graftling/blob/main/docs/ja/install/antigravity.md)に従います。ロールの `model` には `agy` が提供するモデル ID（`-high` のように思考レベルが ID に含まれます）を指定し、`reasoning_effort` で `agy` の思考レベルを設定することもできます。任意の `antigravity` マッピングで、起動ごとの Graftling 設定を渡せます。

```yaml
roles:
  explorer:
    runtime: antigravity
    model: gemini-4-neon-high
    antigravity:
      sandbox: true                 # agy acp --sandbox
      mode: plan                    # an ACP session mode agy offers
      add_dirs: [/absolute/shared]  # each --add-dir
      executable: /opt/agy/bin/agy  # default: agy on PATH; refused in inline roles
```

Graftling はメンバーや子エージェントの準備時にこれらの設定を検証して `agy` を探し、`graphtraj doctor` もプロセスを起動せずに同じ検証を行います。キーや値が不正な場合は `invalid-config`、`agy` が見つからない場合は `runtime-unavailable` で失敗します。ACP にはシステムプロンプトがないため、ロールのテキスト（`instructions`、`system_prompt`、`developer_prompt`、および GraphTraj のロールガイダンス）は新規セッションの最初のプロンプト先頭に付与されます（再開されたセッションにはすでに含まれています）。`agy` が適用できないロールフィールドは無視されず拒否されます。具体的には `worktree_access: read`（`agy` に読み取り専用モードがないため）、`allow_runtime_swarm`、キーやエンドポイント、他ランタイム向けの設定が該当します。また、`antigravity` メンバーではタスクの `skills` が拒否され（`agy` が独自に検出するため）、`antigravity` の子エージェントでは `create` の `tools` および `disallowed_tools` は使用できません。

`runtime: antigravity` を持つ[共有接続](../../manuals/setup-project/guide.md#share-runtime-connections-across-projects)エントリにはモデルのみを記述します。`agy` が自身のログイン状態を保持するため `home`、`base_url`、`api_key_env`、`api` は指定できず、`discover` はこのログインで利用可能なモデルを `agy` に問い合わせます。

タスクメンバーは Pi や DSH のメンバーと同様に Runner のホスト接続経由で `subagents` と `tasks`（`submit_report` や `submit_result` を含む）にアクセスし、`create` で作られた子エージェントは自身の Graftling チャネル経由でアクセスします。`agy` はこれらを含むすべてのシェルコマンドと MCP ツール呼び出しの前に確認を求めるため、直属の親が `requests` と `reply`（`{"optionId": "allow"}` または `"deny"`）で 1 件ずつ応答します。Runner の中断処理は `session/cancel` を送信し、`agy` がターンを終了した時点で返ります。その後の `send` は `session/load` で同じセッションを再開し、予算停止や退役（retire）も他のメンバーと同様に機能します。レポート専用での再開（予算停止後、`reports_only` の送信、または完了済みタスクへのフォローアップ）には Runner のレポート専用制限が付与され、編集やコマンドのたびに `agy` が親へ確認を求める `default` モードで実行されます。`agy` 自体を読み取り専用にはできないため、親の応答によってメンバーをレポート作成のみに留めます。ロールの `mode`、`sandbox`、`add_dirs` はその起動に対してのみ適用されます。

セッションアーカイブには、GraphTraj のプロジェクト・エージェント・タスク各フィールドとともに `native.runtime: antigravity` が記録されます。`agy` はターンの記録を他に書き出さないため、`session_read`、メンバーツリー、およびタスクメンバーに関するデスクトップの Activity / Usage ビューはこのアーカイブを読み取ります。既定では `agy acp` は `agy` 本来の `~/.gemini/antigravity-cli` アプリデータディレクトリ上で動作するため、認証情報を読み取ったりコピーしたりすることなく Linux/WSL2 のファイル保存ログインと macOS のキーチェーンログインの両方で動作します。ネイティブファイルが `~/.gemini/graftling-children` にのみ存在する待機中セッションを再開する場合は、`session/load` が自動的にそのディレクトリへフォールバックします。GraphTraj の Antigravity ホストがメモリ上に有効な `ConversationService` エンドポイントを保持している間（子環境へのエクスポートやディスク書き出しは一切行いません）、管理下の子エージェントと Runner メンバーの会話は Main を除外したうえで自動アーカイブされ、退役時または `graphtraj sessions clean --apply` 実行時に `ConversationService` と CLI／ファイル削除により除去されます（空になった `~/.gemini/graftling-children` も回収されます）。ユーザー自身が使う Antigravity の `/swarm` やネイティブサブエージェントが GraphTraj によって管理・記録されることはありません。

タスクメンバーおよび子エージェントの動作は、スタブ（模擬プロセス）の `agy acp` を用いた自動テストでのみ確認されており、実機の `agy` 上ではまだ一度も実行されていません。

<a id="claude-children-sandbox-and-permission-mode"></a>
## Claude の子エージェント：サンドボックスと権限モード

Claude の子エージェントは、`failIfUnavailable`（サンドボックスなしでの再試行を行わない）を指定したネイティブサンドボックス上の制限モードで動作し、ネイティブの権限応答を Claude の `behavior: allow` または `behavior: deny` 形式で Runner の `requests` / `reply` へルーティングします。ネイティブの権限チェックとファイルシステムチェックは引き続き適用され、`claude.read_paths` には外部の読み取り専用リソースを明示的に列挙できます。割り当てられたレポートは、内部状態への書き込み権限を与えることなく、ファイル名または割り当て済みの `.state/...` パスを指定してホスト提供の `submit_report` ツール経由で提出されます。この制限付きの子起動では管理設定（managed settings）を有効にしたままユーザー設定や他の MCP サーバーが除外され、キャプチャされた Context にそれらの設定元、モデル、推論強度、CLI バージョン、およびパスが記録されます。

手動でのツール承認には `claude: {permission_mode: default}` を、Claude ネイティブのツール分類器（classifier）を使う場合は `claude: {permission_mode: auto}` を設定します。明示的な指定は再開時にも維持されます。省略した場合、Runner は権限モードフラグも `defaultMode` も渡さず、管理設定と制限付きセッションのデフォルト（ネイティブの再開時挙動を含む）に基づく選択を Claude に委ねます。`--restricted` はユーザー・プロジェクト・ローカルの各設定を除外するため、グローバル設定を変更するのではなく、ロール上で希望する選択肢を明示的に指定してください。サンドボックスとファイル制限はどちらのモードでも同一です。

Runner の `reports` は、要求されたモード・その設定元・ネイティブ初期化が報告したモードを区別して記録します。観測できなかった場合は `unknown` となり、フォールバックが起きなかったこと自体は `auto` が有効になった証明にはなりません。ネイティブ `auto` が利用できるかどうかは Claude 側のポリシーとサービス対応状況に依存します。なお、自動ツール承認によって GraphTraj の予算リカバリーが承認されることは決してなく、予算リカバリーには引き続き呼び出し元の親に選択されたレビュアーが必要です。

継続実行時、Runner はネイティブセッションを維持し、最初のプロンプトを解放する前に登録を検証し、中断リクエストと検証済みの終了を明確に区別します。これらの子エージェントでは、ネイティブのヘルパーやバックグラウンドタスクは無効化されます。管理対象の出力とサポート対象のネイティブ Main フック記録は[プロジェクトローカルのセッションアーカイブ](../../examples/sessions/README.md#claude-collection)に収集されます（収集処理がフックをインストールしたり既存履歴を移行したりすることはありません）。Claude ネイティブの交代（replacement）承認ルートは利用できず、未知の承認機能は安全側（fail closed）で拒否されます。

Claude のモデル選択については、[共有接続](../../manuals/setup-project/guide.md#claude-model-versions)を参照してください。

<a id="pi-children-custom-endpoints-and-extension-providers"></a>
## Pi 子エージェント：カスタムエンドポイントと拡張プロバイダー

Pi ワーカー接続でカスタムエンドポイントや Pi 拡張機能が登録するプロバイダーを使用する場合は、`connections.yml` に `base_url` と `api`（`openai-completions`、`openai-responses`、または `anthropic-messages`）の両方を明示する必要があります。認証情報はホスト環境変数を指す `api_key_env`（優先）か、`api_key_env` を省略してホスト Pi に保存済みの同名 `provider` ログインを再利用する方法（実行ごとに単一プロバイダー分のみ `0600` で隔離配置し、終了時に削除）のいずれかを使用します。`base_url` と `api` を宣言しない拡張専用プロバイダーは、サンドボックス付き Pi ワーカーとして直接起動できません。

<a id="pi-children-on-macos"></a>
## macOS 上の Pi 子エージェント

macOS では、サンドボックスランタイムが対応している場合、`pi.allow_mach_lookup` と `pi.allow_mach_register` によってサービスの lookup と登録を個別に許可できます（完全一致の名前、または末尾に `*` を付けた狭いスコープのプレフィックスを受け付けます）。`pi.allow_local_binding` を設定すると、すべてのローカルインターフェースおよびポートでのバインドと着信接続が許可されます。これらの許可は Pi ランタイムとそのサブプロセスに適用され、デフォルトではオフであり、ファイルシステムのルールは変更しません。また、macOS 上の `pi.allow_unix_sockets` は指定パス配下でのソケットのバインドと接続を許可しますが、ファイルアクセス権は付与せず、省略時には一切の権限を追加しません。
