# Pi を Main にする

GraphTraj インストール環境内の Pi 拡張機能（`graphtraj/runtimes/pi/extension.mjs`）を読み込むことで、Pi セッションが GraphTraj Main になります。すべてのホストに共通するルールについては、[Main ホスト](README.md#continuing-main-from-any-runtime)を参照してください。

<a id="configure"></a>
## 設定

`graphtraj setup --yes --host pi` を実行すると、エントリ Skill が `.agents/skills/graphtraj/SKILL.md` にコピーされ、`.agents/skills/graphtraj/` がルート `.gitignore` に追記されたうえで、現在の環境向けの `pi -e <extension.mjs> --graphtraj-finish-check` 起動コマンドが表示されます。

手動で GraphTraj インストール環境内の拡張機能のパスを取得して `pi` に渡すこともできます。

```sh
GT_PI_EXTENSION="$(python -c 'import graphtraj.runtimes.pi, pathlib; print(pathlib.Path(graphtraj.runtimes.pi.__file__).parent / "extension.mjs")')"
cd /path/to/project
pi -e "$GT_PI_EXTENSION"
```

拡張機能の読み込み自体が Pi のネイティブ信頼ステップにあたるため、GraphTraj が Pi 側へ何かをインストールすることはありません。この拡張機能は GraphTraj と一緒にインストールされた `graftling` パッケージを読み込み、同じ環境内の `graphtraj-mcp` および `graphtraj-session` を起動します（見つからない場合は `PATH` にフォールバックします）。GraphTraj を移動または再インストールした際は、新しいパスから読み込み直してください。

GraphTraj の拡張機能がすでに `subagents` を提供するため、GraphTraj Main には Graftling 単体用の Pi パッケージは不要です。`--agents-config` を付けたり `GRAFTLING_CONNECTION` を設定した状態で Pi を起動したりしないでください。どちらも Session を GraphTraj Main にする代わりに Graftling 単体のホストへルーティングしてしまいます。

<a id="start-it"></a>
## 起動方法

`session_start`（起動、新規作成、または再開時）のタイミングで、拡張機能はプロジェクトの Main を引き継ぎ、`GraphTraj Main Session associated.` と表示します。続いて `graphtraj` MCP サーバー（セッションのディレクトリ内で `graphtraj-mcp`）を登録し、その Main ID のもとで `subagents` と `tasks` を Session に提供するとともに、他の Main フックと同様に Session をアーカイブします。Pi の `reload` および `fork` では制御権を取得しません。

現在のネイティブ Session に対して Main の完了チェックを実行するには、`--graphtraj-finish-check` を渡します。詳しくは[Main の完了チェック](../../../manuals/task-delivery/guide.md#main-completion-checking)を参照してください。チェックは実行の終了後、プロジェクトの静粛待機を待ってから行われます。[完了チェックの静粛待機](README.md#完了チェックの静粛待機)を参照してください。

<a id="notices"></a>
## 通知

拡張機能は約 5 秒ごとにプロジェクトの通知キューをポーリングし、メンバーのネイティブ承認リクエストを含む各キュー内通知を、Pi がアイドル状態のときにターンを開始するカスタムメッセージとして配信します。Pi が受理した後にのみ通知を確認応答（acknowledge）するため、配信には Pi プロセスが実行中である必要があります。

<a id="troubleshooting"></a>
## トラブルシューティング

- **起動時に `graphtraj-mcp` のエラーが出る。** 拡張機能が `graphtraj-mcp` を見つけられなかったため、GraphTraj ツールなしで Session が続行されています。GraphTraj インストール環境から拡張機能を読み込むか、その `bin` ディレクトリを `PATH` に追加してください。
- **`GraphTraj Main Session associated.` が表示されない。** Pi が出力するエラーを確認し、`--agents-config` と `GRAFTLING_CONNECTION` のいずれも設定されていないことを確かめてください。
- **`GraphTraj notice delivery failed: ...`。** Pi の UI に表示されます。通知はキューに残ったまま保持され、次のポーリング時に再試行されます。
- **`main-continued`。** 別のホストが Main を引き継ぎました。制御権を取り戻すには、Pi Session を起動・再開するか新規作成してください。
