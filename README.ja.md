# GraphTraj

[English](README.md) · [简体中文](README.zh-CN.md) · **日本語**

GraphTraj は、あなた自身のプロジェクトにおけるエージェント（Agent）の作業を調整するツールです。どのタスクがどの成果物を必要としているかを追跡し、設定されたエージェントを実行して、提出されたバージョン・意思決定・実行履歴を一元的に保持します。

数週間にわたる科学研究や複数段階のソフトウェア開発といった長期（ロングホライズン）の作業では、プロジェクトの記憶が単一のチャットセッション内にしか存在しないと破綻してしまいます。コンテキスト圧縮によって「過去のアイデアがなぜ却下されたか」「実験でなぜ失敗したか」が消え去り、1 ターンの終了が検証済みの完了と取り違えられ、モデルのクォータ上限やホストの切り替えによって進捗が 1 つの会話バッファに閉じ込められてしまうためです。

GraphTraj は、プロジェクトの記憶をディスク上の連動する 4 つのローカル記録——**タスクグラフ（Task Graph）× ワールドライン（Worldline）× 統合セッショントレース（Unified Session Trace）× Git**（`.graphtraj/` および `.git/` 配下）——として外部化します。**メインエージェント（Main Agent）**が対話・意思決定・タスク分解・検収を担い、**子エージェント**が分離された Git ワークツリー（Worktree）内でタスクを実行します（1 タスクずつの逐次実行も、実行可能なブランチをまたいだ並列実行も可能です）。状態がチャット文字列ではなくリポジトリ内に保持されるため、別のエージェントや別ホストからでも、過去の経緯を説明し直したり行き止まりを繰り返したりすることなくプロジェクトを継続できます。

![タスクグラフ、ワールドライン、統合セッショントレース、Git にわたるプロジェクト記憶の外部化](guides/assets/06-4d-project-memory-blueprint.svg)

<a id="core-concepts"></a>
## コアコンセプト

<a id="1-externalized-project-memory--rl--opd-ready-unified-session-traces"></a>
### 1. 外部化されたプロジェクト記憶と RL / OPD 対応の統合セッショントレース

要約されたチャット履歴に頼る代わりに、GraphTraj は相互に紐づいた 4 つのプロジェクト記録をディスク上に保持します。

- **タスクグラフ（Task Graph, `.graphtraj/`）**：未完了の作業、依存関係、計算資源を投じる前に却下された `cancelled`（却下済み）の提案、および `integrated`（統合済み）の成果物を追跡します。複数タスクから成る段階はローカルのサマリータスク（Summary Task）配下にまとめられ（`task_register` で単体またはアトミックに一括登録可能）、探索フェーズの並列フロンティアを許容しつつ段階完了・次段階遷移時の収束を保証します。完了した履歴はデフォルト表示では折りたたまれるため、アクティブなコンテキストを小さく保ちつつ、`graphtraj task graph --view full` でいつでも全履歴を照会でき、`graphtraj task backup` により 3 階層のマルチスケール GitHub Issues DAG（マクロ総覧、メゾ・ローカルサマリー DAG、ミクロ 1 ホップ近傍図）へ一方向同期できます。
- **プロジェクト・ワールドライン（Project Worldline）**：グラフの改訂、ディスパッチ、成果物の提出、検収判定、統合を追記専用（append-only）のタイムラインとして記録します。
- **統合セッショントレース（Unified Session Trace）**：対応ランタイム（Claude Code、Codex、Antigravity、Pi、DSH）の会話を単一の `Session v5` イベントログに正規化します（[インターフェース仕様](https://github.com/LUOXIAO92/graftling/blob/main/PUBLIC_API.md)、[ランタイム別の対応状況](https://github.com/LUOXIAO92/graftling/blob/main/docs/ja/status-and-limits.md)）。ネイティブで記録されたメッセージ／ツールの因果順序、`native` の出所情報、明示的な `missing` 理由、フォーク時のプレフィックス切断、コンテキスト圧縮境界、重複のないトークン／キャッシュ使用量、および `encrypted` な推論・署名ブロックをそのまま保持します。さらに、別形式のトラジェクトリを用意することなく、同じイベントログ上に **RL 事後学習（post-training）および On-Policy Distillation (OPD)** 向けの追記専用フィールドを保持できます。
  - `score` — 出所（`native`、`recomputed`、`supplemented`）を明示したイベント単位・試行単位・トークン単位の報酬およびルーブリック評価。
  - `logprobs` — 0 始まりの `position`、`tokenId`、UTF-8 バイト単位の `span` アライメントを備えた `raw` と `sampled`（`temperature`、`topP`、`topK`）分布の区別（RL や OPD におけるロールアウト時 logprob と教師モデルによる `recomputed` logprob の整列を可能にします）。
  - `derived` — 元のイベントや `encrypted` 暗号文を上書きせず、コンテキストイベントに紐づけて教師モデルやローカルモデルの補足内容を記録するフィールド。
- **Git とタスクワークツリー（Task Worktree）**：タスクごとに進行中の作業を分離し、検収を通過した成果物のみを `dev` ブランチへマージすることで、`main` 上のプライマリチェックアウトを常にクリーンに保ちます。

![長期チャットのドリフトと GraphTraj による外部化記憶の比較](guides/assets/02-before-after-blueprint.svg)

<a id="2-one-main-coordinator-one-child-or-parallel-teams"></a>
### 2. 単一の Main コーディネーターと、単一子エージェントまたは並列チーム

**Main Agent** は普段使っている対話型 CLI やエディタ上で動作し、試行錯誤の生ログでコンテキストウィンドウを埋め尽くすことなく、ユーザーとの対話、スコープの決定、タスクグラフの動的な更新、成果物の検収に専念します。

実行側については、すべての作業に複数ロールのコーディング／レビューパイプラインが必要なわけではなく、単一の子ロール（`1-Agent Team`）だけでも数週間にわたる研究やエンジニアリングのプロジェクトを 1 タスクずつ着実に進められます。独立した複数のタスクが同時に `ready` になった場合は、同時実行数や予算の上限内で、分離された `.agent-worktrees/` にまたがって並列にディスパッチできます。

![Main が意思決定を調整し、単一の子エージェントまたは並列チームが実行を担う構成](guides/assets/07-solo-vs-parallel-blueprint.svg)

<a id="3-explicit-acceptance-and-validated-integration"></a>
### 3. 明示的な検収と検証済みの統合

エージェントの 1 ターンが終了しただけでは、タスクは完了になりません。

1. **作業を定義する**：完了条件と、必要とする先行成果物への依存関係を指定してタスクを登録します。
2. **実行可能なタスクを走らせる**：設定されたエージェントが、分離されたタスクワークツリー内で作業します。独立したタスクはプロジェクトの同時実行数・予算の上限内で並列に実行できます。
3. **成果物を評価する**：エージェントはコミット済みのバージョンと証跡を提出し（`submit_result`）、権限を持つ親がそれを受理するか修正を差し戻します（`decide_result`）。
4. **統合する**：受理された成果物は `dev` にマージされ検証されます（`task_integrate`）。統合を通過すると依存関係が満たされ、後続のタスクが解放されます。

![提出から検収、dev への統合までのタスクデリバリー・ライフサイクル](guides/assets/01-delivery-loop-blueprint.svg)

<a id="long-horizon-research-scenarios"></a>
## 長期研究のシナリオ

科学研究は、先行研究調査、数理モデルや報酬設計、探索的コード、診断用ベースライン、スケーリングやアブレーション実験、そして論文執筆へと広がります。その過程では、性質の異なる 2 種類のネガティブな結果をチャット圧縮の彼方に消してしまうのではなく、明示的に残し続ける必要があります。

- **計画段階で却下された提案（`cancelled`）**：計算資源を一切消費せずに計画段階で退けられた案です。除外した理由を記録しておくことで、後続のセッションが同じ案を再提案するのを防ぎます。
- **実験的に反証されたベースライン（`integrated` な診断証跡）**：素朴な手法がなぜ破綻するかを実行によって実証した結果です。ベースラインのレポートや学習曲線を `dev` に残すことで、論文における手法転換（ピボット）の動機付けになると同時に、タスクグラフの動的改訂（`task_register`）を通じて次なるタスクを生み出します。

<a id="computational-physics-2d-u1-gaugehiggs-at-θ--π"></a>
### 計算物理学：θ = π における 2 次元 U(1) ゲージ・ヒッグス模型

トポロジカル角 `θ = π` における 2 次元 `U(1)` ゲージ・ヒッグス模型の臨界終点を調べる研究の例です。

1. **Task 1（`integrated`）**：`θ` 項の場（field）基底と指標（character）基底の定式化を調査し整理します（`notes/u1-higgs.md`）。
2. **Task 2（`cancelled`）**：ジョブを実行する前に虚数 `θ`（`θ² < 0`）からの解析接続案を却下し、滑らかな解析接続では `θ = π` の非解析的な終点特異性を捉えられないことを記録します。
3. **Task 3（`integrated`・診断用ベースライン）**：リウェイティング・モンテカルロ法を実行して `θ = π` での指数関数的な位相減衰 `⟨exp(iθQ)⟩ ~ exp(−cV)` を確認し、符号問題の減衰レポートを `dev` に統合します。
4. **動的な方針転換（`Tasks 4–6`）**：Main がタスクグラフを改訂し、純粋 `U(1)` 厳密極限で検証する符号問題フリーの**指標基底テンソルくりこみ群（TRG）**実装（**Task 4**）、**イジング普遍性クラスの有限サイズスケーリングとボンド次元 `χ` フィッティング**（**Task 5**）、そして Task 3 のベースライン破綻と Task 5 のデータコラプス双方を取り込む**論文図版の作成**（**Task 6**）を登録します。

![θ = π における 2 次元 U(1) ゲージ・ヒッグス模型の長期物理研究 DAG](guides/assets/05-research-dag-blueprint.svg)

<a id="multimodal-llm--rl-grounded-grpo-vs-shortcut-learning"></a>
### マルチモーダル LLM + RL：グラウンディングを保つ GRPO とショートカット学習の回避

視覚的グラウンディングを崩壊させずに Group Relative Policy Optimization (GRPO) で視覚言語モデルを学習させる研究の例です。

1. **Task 1（`integrated`）**：推論の失敗事例を監査し、正解領域のバウンディングボックスを整備します（`data/boxes.parquet`）。
2. **Task 2（`cancelled`）**：ステップ単位ラベルのコストと報酬ハッキングのリスクを理由に、GPU を割り当てる前に 7B のステップレベル PRM を別途学習する案を却下します。
3. **Task 3（`integrated`・診断用ベースライン）**：最終回答のみを報酬とする GRPO を実行し、回答正答率は上がる一方でバウンディングボックス IoU が `0.18` まで低下するショートカット乖離を発見します。学習曲線と設定は本線の学習レシピには混ぜず、Figure 2 の問題提起用データとして `dev` の `baselines/` にマージします。
4. **動的な方針転換（`Tasks 4–6`）**：Main が単一変数を制御したピボットとして、**連続値ソフト BBox-IoU ボーナス**の追加（**Task 4**、回答正答率とグラウンディング IoU の双方を `0.74` へ改善）、**MathVista 上でのハイパーパラメータ統一アブレーション**（**Task 5**）、および**論文統合**（**Task 6**）を展開します。

![ショートカット学習を検知してクリーンに方針転換する MLLM + RL 研究 DAG](guides/assets/08-mllm-rl-research-blueprint.svg)

<a id="graphtraj-or-graftling-alone"></a>
## GraphTraj と Graftling 単体利用の使い分け

- **[Graftling](https://github.com/LUOXIAO92/graftling) 単体**（独立した配布パッケージ）：Claude Code、Codex、Pi、DSH、または Google Antigravity 上のメインエージェントに対し、子エージェントを作成・制御する単一の `subagents` ツールを提供します。GraphTraj のインストール、プロジェクト設定、タスク管理、Git リポジトリのいずれも不要です。
- **GraphTraj**：依存関係を持つローカルのタスクグラフ、タスクワークツリーとチーム編成、成果物の検収と統合、そして永続化されたプロジェクト履歴をそこへ加えます。Main には `subagents` と `tasks` の両方が提供されます。GraphTraj をインストールすると Graftling も一緒に含まれるため、Graftling を別途インストールしないでください。

<a id="get-started"></a>
## はじめに

Python 3.12 以上、Git、および [uv](https://docs.astral.sh/uv/getting-started/installation/) が必要です。`main` ブランチにある既存の Git リポジトリから始められるほか、空ディレクトリに `--init-git` を渡して初期コミット付きで `main` と揃った `dev` 統合ワークツリーを 1 コマンドで構築することもできます。

<a id="let-your-agent-set-it-up-for-you"></a>
### エージェントに初期設定を任せる

ホストごとのフラグや YAML フィールドを人間が暗記する必要はありません。GraphTraj は設定時にログイン情報や API キーを一切読み取らず、コピーも保存もしません（ロール内の `base_url` や `api_key_env` も任意のオーバーライド項目にすぎません）。あらかじめ Claude Code、Codex、Pi、DSH、または Antigravity 側でログインやプロバイダ追加だけ済ませておけば、普段使っているエージェントに次のプロンプトを渡すだけで、インストールから `graphtraj runtimes` による読み取り専用プローブ、`graphtraj setup`、ホスト接続、`.graphtraj/roles.yml` の作成まで一貫して任せられます。

```text
https://github.com/LUOXIAO92/graphtraj（README.md と manuals/setup-project/guide.md）を読み、
uv で GraphTraj + Graftling をインストールし、`graphtraj runtimes` でこのマシンで利用可能なランタイムを確認し、
`graphtraj setup` でこのリポジトリを初期化して現在のホストを接続し、サインイン済みのランタイムを使って
`.graphtraj/roles.yml` を作成し、最後に `graphtraj doctor` で検証して私が手動で行う確認ステップだけ教えてください。
```

人間側で行うのは、各ランタイムへのサインインと、ホスト初回起動時のワークスペース信頼プロンプトの承認だけです。

<a id="manual-cli-steps"></a>
### 手動での CLI 手順

GraphTraj と Graftling を 1 つの uv ツール環境へまとめてインストールします。

```sh
uv tool install --managed-python \
  --with "graftling @ git+https://github.com/LUOXIAO92/graftling.git" \
  "git+https://github.com/LUOXIAO92/graphtraj.git"
cd /path/to/your-project
graphtraj setup --yes --init-git --host auto --backup-repo auto \
  --role researcher=codex:your-selected-model@write
graphtraj task graph
```

デフォルトでは、両リポジトリの最新 `main` ブランチが単一の uv ツール環境にインストールされます（`graftling` のインストールも 1 つにまとまります）。特定のバージョンに固定する場合は、`.git` の後ろに `@<tag>` を付与してください（Graftling のバージョンは GraphTraj の [`pyproject.toml`](pyproject.toml) で宣言されている `graftling` の範囲内に収めます）。Graftling 側のホスト向けドキュメントで `$AGENTS_PYTHON` が参照されている箇所では、この環境の Python（`"$(uv tool dir)/graphtraj/bin/python"`）を使用してください。両リポジトリのローカルチェックアウトからインストールする場合は、`uv tool install --managed-python --with /path/to/graftling /path/to/graphtraj` を実行します。

`--yes` を省くと `graphtraj setup` は実行プランをプレビューし、`dev` ブランチ作成前に確認を求めます。`--host` の指定有無にかかわらず、`setup` はデフォルトで全運用マニュアルを `.agents/manuals/` に、単一の `/graphtraj` エントリ Skill を `.agents/skills/graphtraj/SKILL.md` に配置してルート `.gitignore` に追記し、未編集の管理下ファイルは `setup` 再実行時や Main MCP ホスト起動時に自動更新します（ユーザー編集済みファイルは保護され、`graphtraj uninstall` で対称的に削除されます）。上記フラグを指定すると、必要に応じた Git 初期化（`--init-git`）、`dev` 統合ワークツリーの整列（`--sync-dev`）、`.agents/manuals/` への案内を含む初期 `AGENTS.md` の生成（既存ファイルは上書きしません）、子ロールの雛形生成（`--role` 未指定時は `~/.graphtraj/default-roles.yml` があれば適用）、選択した Main ホスト（`--host auto|claude|antigravity|codex|dsh|pi`）とルート `.gitignore` の設定、任意の GitHub バックアップ設定（`--backup-repo`）、および `graphtraj doctor` の自動診断まで 1 回で完了します。MCP の `tasks` `describe` は実行可能機能について `input_schema`・`examples`・ワークスペース優先の `manual_ref` を 1 回の呼び出しで返します（`schema: true` の場合は `input_schema` のみ）。再実行しても既存の設定や履歴は保持されます。詳細オプションとレイアウトについては[セットアップガイド](manuals/setup-project/guide.md)を参照してください。

<a id="connect-your-main-agent"></a>
## メインエージェントを接続する

メインエージェントは、普段使っているホスト上でそのまま動作します。`graphtraj setup --yes --host <host>`（または `--host auto`）で任意の対応ホストの接続・エントリ Skill コピー・ルート `.gitignore` 更新を 1 コマンドで完了できます。各ホストの直接コマンドや詳細は個別ガイドを参照してください。

| ホスト | ワンコマンド設定／直接ホスト接続 | ガイド |
| --- | --- | --- |
| Codex | `graphtraj setup --yes --host codex` で `.codex/config.toml` に `[mcp_servers.graphtraj]`、`.codex/hooks.json` にフックをマージ。Codex の共有バックグラウンドサーバー上で動く対話型 `codex` がホストイベントとして通知を受信 | [Codex](guides/ja/hosts/codex.md) |
| Claude Code | `graphtraj setup --yes --host claude`（または `graphtraj claude-host --write`）で `.mcp.json`、プロジェクトプラグイン、エントリ Skill を生成 | [Claude Code](guides/ja/hosts/claude-code.md) |
| Google Antigravity | `graphtraj setup --yes --host antigravity`（または `python -m graphtraj.runtimes.antigravity.host configuration --write`）で `.agents/plugins/graphtraj/` 配下のワークスペースプラグインと、`--no-sidecar` を指定しない限り Antigravity の設定ディレクトリ（デフォルト `~/.gemini/config`）内の GraphTraj Sidecar を生成 | [Antigravity](guides/ja/hosts/antigravity.md) |
| Pi | `graphtraj setup --yes --host pi` でエントリ Skill をコピーし、`pi -e <extension.mjs> --graphtraj-finish-check` 起動コマンドを表示 | [Pi](guides/ja/hosts/pi.md) |
| DSH | `graphtraj setup --yes --host dsh`（または `python -m graphtraj.runtimes.dsh.main_entry patch --finish-check --write ...`）で `.graphtraj/dsh-main.patch.yml` を生成後、`dsh --patch` で起動 | [DSH](guides/ja/hosts/dsh.md) |

ここでの `python` は GraphTraj 環境内の Python を指します。1 つのプロジェクトで同時にアクティブになる Main は 1 つであり、対応しているどのホストからでもその状態を[引き継ぐ](guides/ja/hosts/README.md#continuing-main-from-any-runtime)ことができます。任意の [GraphTraj Skill](skills/graphtraj/SKILL.md) はワークフローを案内するためのもので、Skill のインストールだけではツールは登録されません。

![既存の Main ホストを維持したまま、単一ロールまたはマルチランタイムの子チームを構成](guides/assets/03-multi-runtime-blueprint.svg)

ツールが登録されたら、エージェントに次のように話しかけてみてください。

- GraphTraj を使って、実行可能なタスクとブロックされているタスクを表示して。
- GraphTraj を使ってこの目標を依存関係付きのタスクに分解し、ディスパッチする前にグラフを見せて。

<a id="add-a-first-child-role"></a>
## 最初の子ロールを追加する

作業を委任するには、各子エージェントのランタイムを個別にインストールして認証を済ませておきます（GraphTraj がモデルの認証情報を提供したり、ホストのグローバル設定を変更したりすることはありません）。最初の Codex 子エージェントを追加するには、`your-selected-model` を利用可能な Codex モデル名に置き換えて `.graphtraj/roles.yml` に以下を記述します。

```yaml
roles:
  researcher:
    runtime: codex
    model: your-selected-model
    worktree_access: write
role_tree:
  researcher: {}
```

すでに `.graphtraj/roles.yml` に他のロールがある場合はそこへマージし、`graphtraj doctor` を実行します。`role_tree` 直下に `researcher` を追加することでメインエージェントから直接ディスパッチできるようになり、`{}` はこのロールがさらに下位のロールをディスパッチできないことを表します。`instructions` に UTF-8 のロール指示ファイルを指定することも可能です。`base_url` や `api_key_env` は任意のオーバーライド項目であり、Claude Code、Codex、Pi、DSH、または Antigravity 側ですでにログインやプロバイダ設定を済ませていれば、`runtime` と `model` を指定するだけでそのまま呼び出せます（`.graphtraj/roles.yml` の作成や更新自体もエージェントに任せられます）。プロジェクト間でモデル設定を共有するには [`graphtraj connections`](manuals/setup-project/guide.md#share-runtime-connections-across-projects) を使用します。各ランタイムの前提条件については[子ランタイム](guides/ja/runtimes.md)を参照してください。

続いて、合意したタスクから実行を始めてみましょう。

> GraphTraj を使って次の調査タスクを登録・完遂して：［合意したスコープ］。
> researcher ロールを使い、出典をドキュメントと合わせて保持したうえで、結果と残作業を見せて。

タスクは安定したローカル ID のもとでローカルプロジェクトに属します。合意済みのスコープと完了条件を渡してください。GitHub Issue の URL は参照元の情報源としては使えますが、タスク自体の識別子にはなりません。

<a id="inspecting-state-from-the-cli"></a>
## CLI から状態を確認する

GraphTraj は元の入力、レポート、ネイティブセッション記録、プロジェクトイベント履歴を保持しているため、どのターミナルからでも状態の確認や作業の再開が可能です。

```sh
graphtraj task graph          # Open work with folded history (add --json or --export-revision <path>)
graphtraj task extend-budget  # Add minutes incrementally to an active Task after inspecting progress
graphtraj task backup         # One-way sync of Task Graph & Macro Overview to configured GitHub repo
graphtraj sessions clean      # Preview fail-closed cleanup of attributed native Runtime sessions (--apply to run)
graphtraj runtimes --json     # Probe local Runtimes and project host integration as structured JSON
graphtraj worldline read      # Recorded project events (JSONL, or --json for one JSON document)
graphtraj uninstall           # Preview cleanup of GraphTraj host files and user-dir residue (--yes to apply)
```

![ホストでの対話と YAML・JSONL による CLI 状態確認の併用](guides/assets/04-terminal-workflow-blueprint.svg)

エージェントツリーや現在の稼働状況を確認するには、`subagents` ツール（または `subagents` CLI）を使用します。`graphtraj task graph` に `--view full` を渡すと全タスクを一覧表示し、`--task-id <id>` で対象を絞り込み、`--details <id>` で定義と実行事実を表示でき、`--export-revision <path>`（MCP `export_file`）でローカルの `python`/`sed` 編集にそのまま使える `task_revise` 互換 JSON を書き出せます。`task_revise` は既存タスクに対する変更フィールドのみの部分パッチにも対応し、CLI の `--*-file` オプションは `.json` と `.yml`/`.yaml` の双方を統一的に受け付け、主要コマンドは `--json` で構造化 JSON を出力できます（全オプションは `--help` を参照）。`task_extend_budget` は稼働中のワーカーを中断せずに分単位の増分で予算を延長でき（既定では確認ダイアログなしで無人実行を妨げず、`config.yml` で `execution_budget.require_human_approval: true` を設定するとネイティブ承認を有効化できます）、メンバーの状態やレポートを確認したうえでの具体的な進捗理由を必須とします。`graphtraj uninstall` は `--project <dir>`（デフォルトはカレントディレクトリ。すでに削除済みのパスも指定可）、`--orphans`（ディレクトリが消えたプロジェクトの残骸）、および `--global`（すべての GraphTraj Sidecar と `~/.graphtraj/`）に対応しています。`--yes` を渡さない限り書き込みを行わずプレビューのみを表示し、`<project>/.graphtraj/` には手を加えず、ユーザーが管理するホスト設定ファイルは読み取り専用のリマインダーとして一覧表示するにとどめます。`graphtraj sessions clean`（MCP `session_cleanup`。既定はドライランプレビュー、`--apply` で実行）は厳格な正向帰属（fail-closed）に基づき、本プロジェクトの一時チェッカー／プローブや退役済み・Worktree 削除済みタスクの子ネイティブセッションのみを安全に削除し、Main セッション、未完了タスクの稼働中／待機中メンバー、帰属のない一般ユーザー会話、GraphTraj トレースおよび Session v5 アーカイブを無条件に保護します。

1 つの GraphTraj プロジェクトが管理するのは 1 つのソースリポジトリです。ジョブキュー、クラッシュからの自動復旧、`dev` から `main` への自動昇格機能は提供しません。

<a id="optional-desktop"></a>
## デスクトップアプリ（任意）

[desktop/](desktop/README.ja.md) にあるアプリは、モニタリングと設定のための任意導入 GUI です（CLI は Node や Electron なしで動作します）。タスク実行の操作ボタンは持たず、プロジェクトグラフ、各タスクのエージェント活動を並べた並列カラム表示、コスト概算付きの使用量ダッシュボード、共有モデル接続、プロジェクト別のチーム・ロール設定を表示します。Apple Silicon macOS、Windows x64、Ubuntu 24.04 amd64 向けのパッケージが用意されているほか、ソースチェックアウトから直接起動することもできます。詳しくは [デスクトップ README](desktop/README.ja.md) を参照してください。

<a id="documentation"></a>
## ドキュメント

**ホストとランタイム**

- [Main ホスト](guides/ja/hosts/README.md)：ホスト別の設定ガイドと、ホスト間での Main の引き継ぎ方法。
- [子ランタイム](guides/ja/runtimes.md)：各子ランタイムの要件、Worktree とツールの境界、Claude サンドボックスと権限モード。
- [デスクトップ](desktop/README.ja.md)：インストール方法、使用量ダッシュボード、設定画面。

**運用メソッド**

- [プロジェクトセットアップ](manuals/setup-project/guide.md)：パス構成、トラッキング、リソース、共有接続。
- [タスク分解](manuals/task-breakdown/guide.md)：スコープ定義、依存関係、適切な作業粒度への分割。
- [タスクデリバリー](manuals/task-delivery/guide.md)：実行から統合までの流れと、Main の完了チェック。
- [コマンド入力](manuals/task-delivery/references/command-inputs.md)：各操作の入力形式、引数ファイル、入力エラー。
- [リカバリー](manuals/task-delivery/references/recovery.md)：中断・失敗からの復旧と継続手順。
- [リサーチ](manuals/research/guide.md)および[概念整理](manuals/concept-clarification/guide.md)：プロジェクトで任意に活用できる調査・整理手法。
- [コーディング Skill の例](examples/coding-skills/README.md)：ランタイム本体とは独立した任意の開発メソッド集。

**Graftling：** [README](https://github.com/LUOXIAO92/graftling/blob/main/README.ja.md)、[設定](https://github.com/LUOXIAO92/graftling/blob/main/docs/ja/configuration.md)、[対応状況と制限事項](https://github.com/LUOXIAO92/graftling/blob/main/docs/ja/status-and-limits.md)、[`PUBLIC_API.md`](https://github.com/LUOXIAO92/graftling/blob/main/PUBLIC_API.md)。

<a id="license"></a>
## ライセンス

GraphTraj は [Apache License, Version 2.0](LICENSE) のもとで提供されています。
