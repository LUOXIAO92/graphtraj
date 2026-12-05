# GraphTraj 桌面端

[English](README.md) · **简体中文** · [日本語](README.ja.md)

桌面端用于查看项目任务图、已记录的 Agent 活动、用量仪表盘、共享模型连接以及项目团队配置。它严格定位于可选的监控与配置工具：不提供任何任务执行控制入口，GraphTraj CLI 也无需安装 Node 或 Electron 即可独立运行。返回 [GraphTraj README](../README.zh-CN.md)。

<a id="install"></a>
## 安装

**macOS（Apple Silicon）**：解压归档包后直接从解压目录打开 `GraphTraj.app`（是否拖入 `/Applications` 均可）。应用已内置 Electron，但不内置 Python：请先在 Python 环境中安装版本匹配的 GraphTraj 与 `graftling` wheel 包，再确保应用启动时的 `PATH` 中包含 `graphtraj-tool`，或将环境变量 `GRAPHTRAJ_TOOL` 指向该可执行文件。请使用版本匹配的 CLI 包，勿混用旧版全局安装。macOS 构建版本未做代码签名。

**Windows x64**：先安装 Git，解压归档包后在 PowerShell 中进入该目录运行 `.\Install-GraphTraj.ps1`，随后从开始菜单打开 GraphTraj 并添加现有项目。安装脚本会将应用连同内置的 Python 与 Electron 一并复制到 `%LOCALAPPDATA%\Programs\GraphTraj`，安装完成后即可删除解压目录。桌面端支持 Windows 并不会为原本不支持 Windows 执行的 Agent Runtime 增加执行能力。

**Ubuntu 24.04 amd64**：执行 `sudo apt install ./graphtraj-desktop_0.14.0_amd64.deb` 安装软件包，随后运行 `graphtraj-desktop`。应用本体及配套 Python 环境均安装在 `/opt/graphtraj-desktop` 下。

<a id="run-from-source"></a>
## 从源码运行

请先安装版本匹配的 Python GraphTraj 包，并确保 `graphtraj-tool` 在 `PATH` 中可用（或将 `GRAPHTRAJ_TOOL` 指向该可执行文件）。在具备 Node 22.18+ 与图形桌面会话的环境中执行：

```sh
cd desktop
npm ci
npm exec -- install-electron
npm start
```

运行 `npm start -- --project=/absolute/project/path` 可在启动时校验并直接打开指定项目；未指定时则沿用上次保存的项目选择。

<a id="projects-and-activity"></a>
## 项目与活动视图

点击 **Add project**（添加项目）并选择现有的 GraphTraj 项目根目录。项目列表保存在 `~/.graphtraj/projects.json` 中；移除条目仅将其从应用列表中摘除，不会改动项目目录内的任何文件。无法读取的记录会显式标为未知状态。如需从命令行清理桌面端索引条目与用量缓存文件，可运行 `graphtraj uninstall`（默认预览，传入 `--yes` 执行）：

- `graphtraj uninstall --project <dir> --yes`：从 `~/.graphtraj/projects.json` 中移除对应条目（同步更新 `selected`），并删除其在 `~/.graphtraj/usage-history/` 下的缓存文件，即便 `<dir>` 目录本身已被删除也可正常清理；
- `graphtraj uninstall --orphans --yes`：清理项目目录已不存在的索引条目、用量缓存及 Antigravity Sidecar；
- `graphtraj uninstall --global --yes`：删除整个 `~/.graphtraj/`（含 `projects.json`、`usage-history/` 与 `connections.yml`）以及全部 GraphTraj Sidecar，不修改任何项目目录；若 `~/.graphtraj/projects.json` 格式损坏，命令会拒绝执行，需先由用户手动修复或删除。

选中某个任务并展开对话视图，即可以并排分栏的形式同时阅读该任务下多个 Agent 的记录。每一栏均可独立纵向滚动，底部横向滚动条用于将视口外的 Agent 拉入视野。你可以收起侧边栏腾出空间、展开工具返回结果、复制文本或暂停自动跟随最新动态；切换页面后再返回时，先前的阅读位置会自动保留。

<a id="usage-dashboard"></a>
## 用量仪表盘

打开 **Global usage**（全局用量）可跨项目横向对比，打开 **Project usage**（项目用量）可按任务、Agent 或模型筛选当前项目的记录。可自定义起止日期；仪表盘默认展示今天及此前六个本地自然日的数据。归一化后的用量事实缓存在 `~/.graphtraj/usage-history` 下并跨重启保留，其中绝不包含对话正文副本。

缓存命中率按输入 token 数加权计算。缺失数据（包括未落盘的 Main 调用）以及无已知单价的用量均会显式保留展示。按日汇总会排除时间戳未知的记录；各项总计仅覆盖当前可获取的记录。

费用估算采用内置的厂商公开目录价（美元 / 百万 token），而非服务商实际账单（尤其经由第三方路由时可能存在差异）。若无法确定历史时点价格，应用会将估算值标注为按当前费率折算的近似值；不受支持的模型或未决计价条件保持不计价状态。内置价格快照参考自 [OpenAI 定价](https://developers.openai.com/api/docs/pricing)、[Astra 上下文费率](https://developers.openai.com/api/docs/models/gpt-6-astra)、[OpenAI 缓存计费说明](https://developers.openai.com/api/docs/guides/prompt-caching)与 [DeepSeek 定价](https://api-docs.deepseek.com/quick_start/pricing/)。

<a id="settings"></a>
## 设置

**Settings → Agents & models**（连接设置）用于管理与 [`graphtraj connections`](../manuals/setup-project/guide.md#share-runtime-connections-across-projects) 共享的用户级目录中的 Runtime Home、提供商与模型。可通过 Runtime 公开接口刷新模型列表，也可手动添加连接；API 密钥仅以环境变量名方式引用。登录状态保留在原 Runtime 内，发现模型列表并不代表已验证账号访问权限。若模型自动发现不可用，请按界面提示完成对应客户端配置，切勿向 GraphTraj 直接输入凭据明文。

**Teams & roles**（团队与角色）支持为当前项目新增或重命名团队、连接 Agent 节点、选用共享模型以及编辑角色指令。删除节点时，可选择一并移除其下属子树或将其子节点重新挂载；空团队可从新根节点重新搭建。推理强度（effort）选项优先读取已保存的模型能力声明；若无声明，则展示 Runtime 原生配置值并将模型支持状态标为未报告。重新选择模型会保留原有的推理强度设置。

两个设置页面均提供 **Save**（保存）以持久化修改、**Cancel**（取消）以丢弃未保存编辑。输入非法、写入失败或检测到外部并发修改时，已保存的原配置保持不变并报告原因；遇外部修改时请重新加载以对齐状态。由 Agent 发起的配置修改仍须经过原有的原生授权流程。保存后的更改仅对后续新派发的任务生效，不会中止正在运行的 Agent。
