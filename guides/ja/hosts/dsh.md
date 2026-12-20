# DSH を Main にする

GraphTraj の DSH プラグインを読み込む単発パッチを指定して起動すると、DSH セッションが GraphTraj Main になります。DSH 本体へのインストールやプロファイルの書き換えは一切行われません。すべてのホストに共通するルールについては、[Main ホスト](README.md#continuing-main-from-any-runtime)を参照してください。

<a id="configure"></a>
## 設定

プロジェクト初期化と同時に DSH を接続するには、次を実行します（既定で `finishCheck: true` 付きの `.graphtraj/dsh-main.patch.yml` を生成し、`--no-dsh-finish-check` で無効化可、エントリ Skill コピー・ルート `.gitignore` 更新・起動コマンド表示まで一括実行します）。

```bash
graphtraj setup --yes --host dsh
```

あるいは GraphTraj インストール環境からパッチを直接生成し、プロジェクトディレクトリからそのパッチを指定して DSH を起動します。

```bash
/path/to/graphtraj-venv/bin/python -m graphtraj.runtimes.dsh.main_entry patch \
  --finish-check \
  --write /path/to/project/.graphtraj/dsh-main.patch.yml
cd /path/to/project
dsh --profile headless --patch .graphtraj/dsh-main.patch.yml "<task>"
```

このパッチは、インストール環境の `graphtraj/runtimes/dsh/tool.mjs` とその `python` を読み込む単一行 `graphtraj-main` を挿入します。GraphTraj を移動または再インストールした後は、パッチを再生成してください。プラグインはその Python を直接呼び出すため GraphTraj の venv を `PATH` に通す必要はありませんが、メンバーが使うランタイムコマンド（`claude`、`codex`、`pi`、`dsh`）は DSH 起動時の `PATH` に含まれている必要があります。

`dsh --profile headless --patch .graphtraj/dsh-main.patch.yml --dump-config` を実行すると、この行が合成されたプロファイルを表示してセッションを起動せずに終了します。`headless` プロファイルは実機ホストで動作確認済みです。他のプロファイル（`tui`、`web`、`acp`、`sdk`）も同じパッチを同一の仕組みで読み込みますが、実機ホストでの実行はまだ行われていません。

<a id="completion-checking"></a>
### 完了チェック

`graphtraj setup --yes --host dsh` では生成されるパッチに既定で `finishCheck: true` が設定されます（省く場合は `--no-dsh-finish-check`）。`dsh.main_entry` モジュール CLI を直接実行する場合は既定で無効なので、`--finish-check` を指定して `graphtraj-main` 行の `config` に含めます。

```yaml
- insert:
  - id: graphtraj-main
    name: /path/to/graphtraj-venv/lib/python3.X/site-packages/graphtraj/runtimes/dsh/tool.mjs
    config:
      python: /path/to/graphtraj-venv/bin/python
      finishCheck: true
```

有効にすると、チェックはターン終了後にプロジェクトの静粛待機を待ってから行われます。詳しくは[Main の完了チェック](../../../manuals/task-delivery/guide.md#main-completion-checking)と[完了チェックの静粛待機](README.md#完了チェックの静粛待機)を参照してください。

<a id="start-it"></a>
## 起動方法

`agent/created` のタイミングで、プラグインは以下の処理を行います。

- プロジェクトの Main を引き継ぎます（`dsh:agent/created:startup`、または `--session-id` 指定時は `resume` を使用。ネイティブサブエージェントが引き継ぐことはありません）。
- `graphtraj` MCP サーバー（`python -I -m graphtraj.interfaces.mcp`）をアタッチし、その Main ID のもとで `mcp__graphtraj__subagents` と `mcp__graphtraj__tasks` を公開します。あわせて DSH ホストの `DSH_*` 以外の環境変数と現在セッションの `DSH_SESSION_ID`・`DSH_AGENT_SOURCE` を渡し、各ワーカーが自身に宣言された変数のみを受け取る分離を保ったまま `api_key_env` や `pass_env` を解決できるようにします。
- メンバーのネイティブ承認リクエストを含むプロジェクトのキュー内通知を配信し、他の Main フックと同様に Session をアーカイブします。

**有効化の確認**は、モデルの発言ではなくプロジェクト記録で行ってください。セッション開始後、`.graphtraj/runner/main-sessions/continuity.jsonl`（core レイアウトでは `.graphtraj/core/runner/...`）の末尾行に `"runtime": "dsh"`、DSH のセッション ID、および `"entry": "dsh:agent/created:startup"` が記録されます。`--json` を付けた場合はストリーム内にも `mcp__graphtraj__tasks` の呼び出しが現れます。この引き継ぎ行（claim line）がない Session はパッチを読み込めていません。引き継ぎ行はあるのに `graphtraj` ツールがない場合は、たいてい MCP サーバーの起動に失敗しており、DSH の標準エラー出力（stderr）にエラーが出力されています。

<a id="notices"></a>
## 通知

プラグインは約 5 秒ごとに DSH ネイティブの受信箱を通じてキュー内の通知を配信し、配信成功後にのみ各通知を確認応答（acknowledge）します。常駐型のプロファイル（TUI、web、ACP、SDK）では、Main がアイドル状態のときに届いた通知がプラグインのネイティブ送信を通じて新しいターンを開始します。一方、ヘッドレスの DSH Main（`dsh --profile headless`）は 1 つのタスクを処理すると終了するため、終了後に届いた通知は `--session-id` でその Session が再開されるか、Claude Code・Pi・DSH のいずれかの Main がプロジェクトを引き継いでキューを引き取るまでキュー内に保持されます。GraphTraj が自律的に DSH プロセスを起動・再開することはありません。

DSH Main が作成したすべてのルートエージェントは、その Main の GraphTraj ツールサーバー内で動作し、DSH Main の終了時に停止します。DSH がサーバーをシャットダウンする際（標準入力を閉じた後 SIGTERM を送信）、サーバーは実行中のエージェントを中断して `interrupted` 終了を記録し、再開後の DSH Session 向けに 1 度だけキューへ積みます。サーバーがクラッシュしたり強制終了（SIGKILL）されたりした場合は、終了記録は残りません。

<a id="keep-graftling-dsh-out-of-a-graphtraj-main-profile"></a>
## GraphTraj Main のプロファイルに graftling-dsh を混ぜない

`graftling-dsh` バンドル（Graftling 単体用の DSH ホスト。Graftling の [DSH ガイド](https://github.com/LUOXIAO92/graftling/blob/main/docs/ja/install/dsh.md)を参照）は、`tasks` ツールや GraphTraj Main 統合を持たないタスク非連動の `subagents` ツールと独自の子エージェント群を DSH セッションに追加します。GraphTraj Main はすでに `subagents` を備えているため、GraphTraj Main として起動するプロファイルに `graftling-dsh` は不要です。`graftling-dsh` を使いたい場面では、Graftling の DSH ガイドにあるとおり単一の Graftling インストール環境から（その `graftling/dsh` ディレクトリに対して `dsh plugin add` で）追加してください。追加されたプロファイルでは、すべてのメイン Session で `<project>/.agents-control`（または `GRAFTLING_DATA_ROOT`）上に独自ホストを起動します。

もし GraphTraj Main パッチと同じプロファイル内に `graftling-dsh` が混在していると（`headless` で実機確認済み）、次の事象が起きます。

- **エラーも警告も出ない。** 2 つ目のホストが並走していることを知らせないまま、Session が GraphTraj Main として起動・実行されてしまいます。
- **2 つの `subagents` ホストが並立する。** Graftling のホスト（`graftling.dsh.host`）と GraphTraj の MCP サーバー（`graphtraj.interfaces.mcp`）が同じ Session 内で両方動き、`mcp__graphtraj__subagents` のすぐ隣に `mcp__graftling__subagents` が並んで公開されます。
- **子エージェントが共有されない。** `mcp__graftling__subagents` 経由で作られた子エージェントは `<project>/.agents-control` 配下にしか保存されず、GraphTraj の `subagents` や `tasks` には一切表示されず、どのタスクにも属しません。その結果、モデルが誤ったツールを選んで GraphTraj から見えない子エージェントを起動しやすくなります。
- **`GRAFTLING_DSH_CONFIG` が設定されていると GraphTraj 側が脱落する。** この環境変数が設定されていると GraphTraj のプラグインは読み込みを拒否し、DSH は `dsh: warning: 1 entry did not activate` と `Error: GraphTraj DSH Main: unset GRAFTLING_DSH_CONFIG; graftling-dsh must not host this Session too.` を出力したうえで、GraphTraj Main ではなく `graftling-dsh` のみで続行します。自動ガードはこの変数チェックだけであり、変数が未設定の場合は防げません。

セッションを起動せずにプロジェクトディレクトリからプロファイルを検査するには、合成後の設定をダンプして `graftling-dsh` の `agents-host` 行がないか確認します。

```bash
dsh --profile headless --patch .graphtraj/dsh-main.patch.yml --dump-config \
  | grep -n -A1 -E 'id: (agents-host|graphtraj-main)'
```

クリーンな GraphTraj Main プロファイルであれば `- id: graphtraj-main` のみが表示されます。`- id: agents-host`（`name: graftling-dsh`）も表示された場合は、そのプロファイルからバンドルを削除するか（`dsh plugin` はプロファイルディレクトリ内の `pnpm` にサブコマンドを転送します）、別のプロファイルで GraphTraj Main を起動し、再度チェックを実行してください。

```bash
dsh plugin --profile headless remove graftling-dsh
```

`GRAFTLING_DSH_CONFIG` をエクスポートしているシェルでは、それを外して DSH を起動します。

```bash
env -u GRAFTLING_DSH_CONFIG dsh --profile headless --patch .graphtraj/dsh-main.patch.yml "<task>"
```

<a id="troubleshooting"></a>
## トラブルシューティング

- **`continuity.jsonl` に引き継ぎ行がない。** DSH がパッチを読み込んでいません。`--patch` のパスを確認し、プロジェクトディレクトリから DSH を起動しているか確かめてください。
- **引き継ぎ行はあるが `graphtraj` ツールがない。** MCP サーバーの起動に失敗しています。DSH の stderr を確認してください。
- **`dsh: warning: 1 entry did not activate`。** `GRAFTLING_DSH_CONFIG` が設定されています。上記のとおり変数を外して DSH を起動してください。
- **`main-continued`。** 別のホストが Main を引き継ぎました。制御権を取り戻すには DSH を再起動するか、`--session-id` で再開してください。
