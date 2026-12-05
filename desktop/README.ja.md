# GraphTraj デスクトップ

[English](README.md) · [简体中文](README.zh-CN.md) · **日本語**

デスクトップアプリは、プロジェクトグラフ、記録されたエージェントの活動、使用量ダッシュボード、共有モデル接続、およびプロジェクトのチーム設定を表示します。あくまで任意導入のモニタリング・設定ツールであり、タスク実行を操作する機能は持たず、GraphTraj CLI 自体は Node や Electron なしで動作します。[GraphTraj README](../README.ja.md) に戻るにはこちらを参照してください。

<a id="install"></a>
## インストール

**macOS (Apple Silicon)。** アーカイブを展開し、展開先フォルダから `GraphTraj.app` を開きます（`/Applications` へのコピーは任意です）。Electron は同梱されていますが、Python は同梱されていません。対応するバージョンの GraphTraj と `graftling` の wheel を Python 環境にインストールしたうえで、アプリの起動時 `PATH` から `graphtraj-tool` を参照できるようにするか、`GRAPHTRAJ_TOOL` にその実行ファイルのパスを設定してください。古いグローバル環境ではなく、バージョンが一致する CLI パッケージを使用してください。macOS ビルドはコード署名されていません。

**Windows x64。** Git をインストールし、アーカイブを展開して、PowerShell で展開先フォルダから `.\Install-GraphTraj.ps1` を実行します。その後、スタートメニューから GraphTraj を開き、既存のプロジェクトを追加してください。インストーラーは Python と Electron を同梱した状態で `%LOCALAPPDATA%\Programs\GraphTraj` にアプリをコピーするため、完了後に展開済みアーカイブを削除しても構いません。なお、デスクトップアプリが Windows に対応していても、Windows 実行に非対応のエージェントランタイムに Windows 実行機能が追加されるわけではありません。

**Ubuntu 24.04 amd64。** `sudo apt install ./graphtraj-desktop_0.14.0_amd64.deb` でパッケージをインストールし、`graphtraj-desktop` を実行します。アプリ本体と対応する Python 環境の両方が `/opt/graphtraj-desktop` 配下にインストールされます。

<a id="run-from-source"></a>
## ソースから起動する

対応するバージョンの Python 版 GraphTraj パッケージをインストールし、`graphtraj-tool` を `PATH` に通すか、`GRAPHTRAJ_TOOL` にその実行ファイルを設定します。Node 22.18 以上とグラフィカルなデスクトップセッションがある環境で、以下を実行してください。

```sh
cd desktop
npm ci
npm exec -- install-electron
npm start
```

起動時に特定のプロジェクトを検証して開くには `npm start -- --project=/absolute/project/path` を実行します。指定しない場合は、前回保存された選択状態が使用されます。

<a id="projects-and-activity"></a>
## プロジェクトとアクティビティ

**Add project** を選び、既存の GraphTraj プロジェクトルートを選択します。プロジェクト一覧は `~/.graphtraj/projects.json` に保存され、エントリを削除してもアプリの一覧から外れるだけで、プロジェクト自体のファイルはそのまま残ります。取得できない記録は明示的に「不明（unknown）」として表示されます。デスクトップのインデックスエントリやキャッシュされた使用量ファイルを CLI から整理するには、`graphtraj uninstall` を実行します（デフォルトはプレビュー、`--yes` で適用）。

- `graphtraj uninstall --project <dir> --yes`：`~/.graphtraj/projects.json` から該当エントリを削除し（`selected` も更新）、`<dir>` がすでに削除済みであっても `~/.graphtraj/usage-history/` 内のキャッシュファイルを削除します。
- `graphtraj uninstall --orphans --yes`：ディレクトリが存在しなくなったプロジェクトについて、インデックスエントリ、使用量キャッシュ、および Antigravity Sidecar をまとめて削除します。
- `graphtraj uninstall --global --yes`：どのプロジェクトディレクトリも変更せずに、`~/.graphtraj/`（`projects.json`、`usage-history/`、`connections.yml` を含む）とすべての GraphTraj Sidecar を削除します。`~/.graphtraj/projects.json` が破損している場合は実行が拒否されるため、先にユーザー自身で修正または削除してください。

タスクを選択してチャットビューを展開すると、所属する各エージェントのやり取りを並列カラムで横並びに閲覧できます。各カラムは独立してスクロールでき、下部の横スクロールバーで画面外のエージェントを表示できます。サイドバーを隠して表示領域を広げたり、ツール結果の展開、テキストのコピー、新規アクティビティへの自動追従の一時停止を行ったりでき、別ページへ移動して戻っても閲覧位置は保持されます。

<a id="usage-dashboard"></a>
## 使用量ダッシュボード

プロジェクト間を比較するには **Global usage** を開き、選択中プロジェクトの記録をタスク・エージェント・モデル別に絞り込むには **Project usage** を開きます。開始日と終了日を選択でき、デフォルトではローカル暦での当日と直近 6 日間が集計対象になります。正規化された使用量データは再起動をまたいで `~/.graphtraj/usage-history` 配下にキャッシュされ、会話本文のコピーが含まれることは一切ありません。

キャッシュヒット率は入力トークン数で重み付けされます。未記録の Main 呼び出しを含む欠損データや、単価が不明な数量も隠さずそのまま表示されます。タイムスタンプ不明の記録は日別合計から除外され、合計値は利用可能な記録のみを対象とします。

コスト概算はプロバイダーの実際の請求額（特にサードパーティ経由のルート）ではなく、同梱されたベンダー公表の 100 万トークンあたり米ドル定価を使用します。過去の時点の単価を特定できない場合、アプリはその概算値を現在レートによる近似値としてラベル付けします。未対応のモデルや価格条件が未解決の項目は価格未算出のまま残されます。同梱の価格スナップショットは、[OpenAI の料金表](https://developers.openai.com/api/docs/pricing)、[Astra のコンテキスト料金](https://developers.openai.com/api/docs/models/gpt-6-astra)、[OpenAI のキャッシュ計算仕様](https://developers.openai.com/api/docs/guides/prompt-caching)、および [DeepSeek の料金表](https://api-docs.deepseek.com/quick_start/pricing/)に基づいています。

<a id="settings"></a>
## 設定

**Settings → Agents & models**（Connections）では、[`graphtraj connections`](../manuals/setup-project/guide.md#share-runtime-connections-across-projects) と共有されるユーザーカタログ内の Runtime Home、プロバイダー、モデルを管理します。各ランタイムの公開インターフェースを通じてモデル一覧を更新するか、手動で接続を追加できます。API キーは環境変数名でのみ参照されます。ログイン状態は元のランタイム側に留まり、モデルが検出されたことはアカウントの利用権限を保証するものではありません。モデルの自動検出が利用できない場合は、GraphTraj に認証情報を直接入力するのではなく、画面に表示されるクライアント側のセットアップ案内に従ってください。

**Teams & roles** では、選択中のプロジェクトに対するチームの追加・名前変更、エージェントノードの接続、共有モデルの選択、指示文の編集を行えます。ノードを削除する際は、そのブランチごと削除するか子ノードを繋ぎ直すかを選択でき、空になったチームは新しいルートノードから再構築できます。推論強度（Effort）の選択肢は、保存済みのモデル機能情報がある場合はそこから取得され、ない場合はネイティブランタイムの設定値を表示しつつモデル側の対応状況を未報告（unreported）として示します。同じモデルを再選択しても設定済みの推論強度は維持されます。

どちらの設定画面でも、**Save** で変更を保存し、**Cancel** で未保存の編集を破棄します。不正な入力、書き込みエラー、または外部でのファイル変更があった場合、保存済みの設定は損なわれずに理由が通知されます。外部変更を取り込むには再読み込みしてください。エージェント主導の設定変更には、引き続き既存のネイティブ承認が必要です。保存した変更は以降のディスパッチにのみ適用され、実行中のエージェントを停止することはありません。
