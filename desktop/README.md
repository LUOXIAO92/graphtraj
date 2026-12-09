# GraphTraj desktop

**English** · [简体中文](README.zh-CN.md) · [日本語](README.ja.md)

The desktop app displays the project graph, recorded Agent activity, a usage
dashboard, shared model connections and project team settings. It is strictly an
optional monitoring and configuration tool: it has no task execution controls,
and the GraphTraj CLI runs without Node or Electron. Return to the
[GraphTraj README](../README.md).

## Install

**macOS (Apple Silicon).** Unzip the archive and open `GraphTraj.app` from the
extracted folder (copying it to `/Applications` is optional). Electron is
bundled, while Python is not: install the matching GraphTraj and `graftling`
wheels in a Python environment, then make `graphtraj-tool` available on the
app's launch `PATH` or set `GRAPHTRAJ_TOOL` to that executable. Use the
matching CLI package rather than an older global installation. The macOS build
is unsigned.

**Windows x64.** Install Git, unzip the archive, and run `.\Install-GraphTraj.ps1`
from its folder in PowerShell. Then open GraphTraj from the Start menu and add
an existing project. The installer copies the app to
`%LOCALAPPDATA%\Programs\GraphTraj` with Python and Electron bundled, so you can
delete the extracted archive afterward. Desktop support does not add Windows
execution support to Agent Runtimes that lack it.

**Ubuntu 24.04 amd64.** Install the package with
`sudo apt install ./graphtraj-desktop_0.15.0_amd64.deb`, then run
`graphtraj-desktop`. Both the app and its matching Python environment install
under `/opt/graphtraj-desktop`.

## Run from source

Install the matching Python GraphTraj package and make `graphtraj-tool`
available on `PATH` (or set `GRAPHTRAJ_TOOL` to its executable). With Node
22.18+ and a graphical desktop session:

```sh
cd desktop
npm ci
npm exec -- install-electron
npm start
```

Run `npm start -- --project=/absolute/project/path` to validate and open a
specific project on launch; otherwise the app uses your saved selection.

## Projects and activity

Choose **Add project** and select an existing GraphTraj project root. The
project list is stored in `~/.graphtraj/projects.json`; removing an entry takes
it off the app's list while leaving its project files intact. Unavailable
records remain explicitly unknown. To clean desktop index entries and cached
usage files from the CLI, run `graphtraj uninstall` (preview by default,
`--yes` to apply):

- `graphtraj uninstall --project <dir> --yes` removes the matching entry from
  `~/.graphtraj/projects.json` (updating `selected`) and deletes its
  `~/.graphtraj/usage-history/` cache files, even if `<dir>` was already
  deleted;
- `graphtraj uninstall --orphans --yes` removes index entries, usage caches and
  Antigravity Sidecars for projects whose directories no longer exist;
- `graphtraj uninstall --global --yes` deletes `~/.graphtraj/` (including
  `projects.json`, `usage-history/` and `connections.yml`) and all GraphTraj
  Sidecars without modifying any project directory; a malformed
  `~/.graphtraj/projects.json` is refused and must be fixed or removed by the
  user first.

Select a task and expand the chat view to read its Agents side by side in
parallel columns. Each column scrolls independently, and the horizontal bottom
scrollbar brings offscreen Agents into view. You can hide the sidebar for more
room, expand tool results, copy text, or pause following new activity;
switching pages and returning preserves your reading position.

## Usage dashboard

Open **Global usage** to compare projects, or **Project usage** to filter the
selected project's records by task, Agent or model. Pick a start and end date;
by default, the dashboard covers today plus the previous six local calendar
days. Normalized usage facts are cached under `~/.graphtraj/usage-history`
across restarts and never contain copies of conversations.

Cache-hit rates are weighted by input tokens. Missing data—including unrecorded
Main calls—and quantities without a known price stay visible. Date totals
exclude records with unknown timestamps; totals cover only the records
available.

Cost estimates use bundled vendor list prices in USD per million tokens rather
than provider invoices (especially on third-party routes). When historical
prices cannot be established, the app labels the estimate as a current-rate
approximation. Unsupported models or unresolved pricing conditions remain
unpriced. The bundled snapshot draws from
[OpenAI pricing](https://developers.openai.com/api/docs/pricing),
[Astra context rates](https://developers.openai.com/api/docs/models/gpt-6-astra),
[OpenAI cache accounting](https://developers.openai.com/api/docs/guides/prompt-caching)
and [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/).

## Settings

**Settings → Agents & models** (Connections) manages Runtime Homes, providers
and models in the user catalog shared with
[`graphtraj connections`](../manuals/setup-project/guide.md#share-runtime-connections-across-projects).
Refresh models through a Runtime's public interface or add a manual connection;
API keys are referenced by environment variable name only. Login stays in the
original Runtime, and discovering a model does not verify account access. If
discovery is unavailable, follow the displayed client setup guidance rather than
entering credentials into GraphTraj.

**Teams & roles** lets you add or rename teams for the selected project,
connect Agent nodes, pick shared models and edit instructions. When deleting a
node, choose whether to remove its branch or reconnect its children; an empty
team can be rebuilt from a new root. Effort options come from saved model
capabilities when available; otherwise they show native Runtime configuration
values, with model support marked unreported. Re-selecting a model preserves its
effort.

Both settings pages offer **Save** to persist changes and **Cancel** to
discard unsaved edits. Invalid input, write errors and external changes leave
the saved configuration intact and report the reason; reload to reconcile an
external change. Agent-initiated configuration edits still require their
existing native authorization. Saved changes apply only to future dispatches and
do not stop running Agents.
