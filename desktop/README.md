# GraphTraj desktop

The desktop app offers a project graph, recorded Agent activity, a usage
dashboard, shared model connections and project team configuration. It is an
optional monitoring and configuration window: it does not provide task
execution controls, and the GraphTraj CLI works without Node or Electron.
Back to the [GraphTraj README](../README.md).

## Install

**macOS (Apple Silicon).** Extract the ZIP and open `GraphTraj.app` from the
extracted folder; copying it to `/Applications` is optional. Electron is
included, but Python is separate. Install the accompanying GraphTraj and
graftling wheels in a Python environment, and make `graphtraj-tool` available
on the app's launch `PATH` or set `GRAPHTRAJ_TOOL` to that executable. Use the
matching CLI package rather than an older global installation. The macOS build
is unsigned.

**Windows x64.** Install Git, extract the ZIP, and run `.\Install-GraphTraj.ps1`
from its folder in PowerShell. Then open GraphTraj from the Start menu and add
an existing project. The installer copies the app to
`%LOCALAPPDATA%\Programs\GraphTraj`; Python and Electron are included, so the
extracted archive is no longer needed after installation. Desktop support does
not add Windows execution support to Agent Runtimes that lack it.

**Ubuntu 24.04 amd64.** Install the package with
`sudo apt install ./graphtraj-desktop_0.1.0_amd64.deb`, then run
`graphtraj-desktop`. The app and its matching Python environment are installed
under `/opt/graphtraj-desktop`.

## Run from source

Install the matching Python GraphTraj version and make `graphtraj-tool`
available on `PATH` (or set `GRAPHTRAJ_TOOL` to its executable). With Node
22.18+ and a graphical desktop session:

```sh
cd desktop
npm ci
npm exec -- install-electron
npm start
```

You can also launch with `npm start -- --project=/absolute/project/path` to
validate and select a project directly. Without it, the saved selection is used.

## Projects and activity

Choose **Add project** and select an existing GraphTraj project root. The
project list is stored in `~/.graphtraj/projects.json`; removing an entry
removes it from the app's list and leaves its project files intact.
Unavailable records remain explicitly unknown.

Select a task and expand chat to read its Agents in parallel columns. Each
column scrolls independently; the bottom scrollbar reaches offscreen Agents.
Hide the sidebar for more room, expand tool results, copy text or pause
following new activity. Returning from another page preserves your reading
position.

## Usage dashboard

Open **Global usage** to compare projects, or **Project usage** to filter the
selected project's records by task, Agent or model. Choose a start and end date;
the default covers today and the preceding six local calendar days. Normalized
history is saved under `~/.graphtraj/usage-history` and survives reopening the
app. It contains usage facts, not copies of conversations.

Cache-hit rates are weighted by input tokens. Missing usage, including
unrecorded Main calls, and quantities without a known price stay visible. Date
totals exclude records whose time is unknown; totals cover only the available
records.

Cost estimates use bundled prices from the original model vendor, in USD per
million tokens. They are not provider bills, especially for third-party routes.
When historical prices cannot be established, the app labels the estimate as a
current-rate approximation. Unsupported models or unresolved pricing conditions
remain unpriced. The snapshot's official sources are
[OpenAI pricing](https://developers.openai.com/api/docs/pricing),
[Astra context rates](https://developers.openai.com/api/docs/models/gpt-6-astra),
[OpenAI cache accounting](https://developers.openai.com/api/docs/guides/prompt-caching)
and [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/).

## Settings

**Settings → Agents & models** (Connections) manages Runtime Homes, providers
and models in the user catalog that
[`graphtraj connections`](../manuals/setup-project/guide.md#share-runtime-connections-across-projects)
also uses. Refresh models through the Runtime's public interface or add a manual
connection; API keys are referenced by environment variable name only. Login
stays in the original Runtime, and discovering a model does not establish
account access. If discovery is unavailable, follow the displayed client setup
guidance rather than entering credentials into GraphTraj.

**Teams & roles** for the selected project adds or renames teams, connects
Agent nodes, selects shared models and edits instructions. When deleting a node,
choose whether to remove its branch or reconnect its children; an empty team
can be rebuilt with a new root. Effort choices use saved model capabilities
when available; otherwise they show the native Runtime configuration values,
with model support explicitly unreported. Reselecting a model retains its
effort.

Both settings pages provide **Save** to persist changes once and **Cancel** to
discard unsaved edits. Invalid input, write failures and external changes leave
the saved configuration intact and show the reason; reload to resolve an
external change. Agent-initiated configuration changes still require their
existing native authorization. These settings apply to future dispatch; editing
them does not stop running Agents.
