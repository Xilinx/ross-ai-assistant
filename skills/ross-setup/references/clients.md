<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# MCP client configuration

Where each AI client keeps its MCP servers, the entry shape it expects, how to add an entry
from its CLI, and how to make it reload. The servers themselves (`command`, `args`, `env`)
are the same for every client; see [servers.md](servers.md).

Client formats change between releases. When the client has an `mcp add` command, use it,
because it always writes the shape the installed version expects. When editing by hand, match
the shape of entries already in the file. If the user's client is not listed here, read its
MCP documentation, then use the closest format family below.

## Every server as a neutral entry

Translate this into the client's format. `<...>` values come from servers.md and the user's
machine:

| Server | command | args | env | Remote URL |
|---|---|---|---|---|
| `vivado-mcp-server` | `<mcp-dir>/vivado-mcp-server-<platform>-<version>` | `--stdio` | `VIVADO_PATH=<amd-root>/Vivado/bin/vivado` | |
| `amd-doc-search` | | | | `https://ross.amd.com/mcp/doc-search` |
| `chipscope` | `<mcp-dir>/chipscope-mcp-.../chipscope-mcp` | `start` | `CHIPSCOPE_MCP_OUTPUT_DIR=<ws>/chipscope-mcp-out` | |
| `pdm` | `<mcp-dir>/pdm-mcp/pdm-mcp` | `--pdm-bin <amd-root>/Pdm/bin/pdm` | | |
| `xsdb` | `<mcp-dir>/xsdb-mcp-server-.../xsdb-mcp-server` | `--xsdb-path <amd-root>/Vitis --working-dir <ws>` | | |

`<amd-root>` defaults to the 2026.2 release root: `/opt/Xilinx/2026.2` on Linux and
`C:\AMDDesignTools\2026.2` on Windows. On Windows the AMD launchers are `.bat` files
(`Vivado\bin\vivado.bat`, `Pdm\bin\pdm.bat`) and the server binaries are `.exe`. See
servers.md for the full table.

In Cursor and VS Code the Vivado AI Extension, when installed, provides `vivado-mcp-server` and `amd-doc-search` itself; see servers.md, "Who manages Vivado MCP".
Do not add them by hand there unless the extension is not installed.

## Which file, which shape

`<ws>` is the workspace root. The shape letters refer to the sections below. On Windows, `~`
is `%USERPROFILE%` (for example `%USERPROFILE%\.cursor\mcp.json`, `%USERPROFILE%\.claude.json`,
`%USERPROFILE%\.codex\config.toml`, `%USERPROFILE%\.kiro\settings\mcp.json`), except where the
table gives an `%APPDATA%` path.

| Client | User scope | Workspace scope | Shape | CLI to add | Reload |
|---|---|---|---|---|---|
| Cursor (now Grok Build) | `~/.cursor/mcp.json` | `<ws>/.cursor/mcp.json` | A | (none) | Settings > MCP toggle, or *Developer: Reload Window* |
| VS Code + GitHub Copilot | `~/.config/Code/User/mcp.json` (macOS `~/Library/Application Support/Code/User/`, Windows `%APPDATA%\Code\User\`) | `<ws>/.vscode/mcp.json` | B | `code --add-mcp '<json>'` (desktop `code` only) | **Start** above the entry in `mcp.json`, or reload window |
| GitHub Copilot CLI | `~/.copilot/mcp-config.json` | `<ws>/.mcp.json` or `<ws>/.github/mcp.json` (shape A) | C | `copilot mcp add` | new session; `copilot mcp list` |
| Cursor CLI (`agent`) | same files as Cursor (Grok Build) | same as Cursor | A | (none: edit the file) | new session; `agent mcp list` |
| Claude Code (CLI `claude`, IDE extensions) | `~/.claude.json` (`$CLAUDE_CONFIG_DIR/.claude.json` when that is set) | `<ws>/.mcp.json` | A, remote `"type": "http"` | `claude mcp add` | restart `claude`; `/mcp`, `claude mcp list` |
| Genie (AMD's Claude Code wrapper, CLI `genie`) | same file as Claude Code | `<ws>/.mcp.json` | A, remote `"type": "http"` | `genie mcp add` (same flags as `claude mcp add`) | restart `genie`; `/mcp`, `genie mcp list` |
| Claude Desktop | `~/.config/Claude/claude_desktop_config.json` (macOS `~/Library/Application Support/Claude/`, Windows `%APPDATA%\Claude\`) | (none) | A, stdio only | (none) | quit fully and reopen |
| Codex (CLI, IDE, app) | `~/.codex/config.toml` | `<ws>/.codex/config.toml` (trusted projects) | D | `codex mcp add` | new session |
| Google Antigravity (app, IDE, CLI `agy`) | `~/.gemini/config/mcp_config.json` | `<ws>/.agents/mcp_config.json` | A, remote `serverUrl` | `agy mcp add` | `/mcp` > reload, or *Manage MCP Servers* > refresh; `agy mcp list` |
| Gemini CLI | `~/.gemini/settings.json` | `<ws>/.gemini/settings.json` | A, remote `httpUrl` | `gemini mcp add` | restart; `/mcp` |
| Factory Droid | `~/.factory/mcp.json` | `<ws>/.factory/mcp.json` | A, plus `"type": "stdio"\|"http"` | `droid mcp add` | automatic on save; `/mcp` |
| Devin CLI | `~/.config/devin/mcp_config.json` (Windows `%APPDATA%\devin\`) | `<ws>/.devin/mcp_config.json`; personal `<ws>/.devin/mcp_config.local.json` | A | `devin mcp add` | new session; `devin mcp list` |
| Devin Desktop / Windsurf | `~/.config/devin/mcp_config.json` (older Windsurf: `~/.codeium/windsurf/mcp_config.json`) | (none) | A, remote `serverUrl` or `url` | (none) | MCP panel refresh |
| Devin (web app) | Customize > MCPs > **+** > New MCP (form) | | see note | | |
| Amazon Kiro (IDE, CLI `kiro-cli`) | `~/.kiro/settings/mcp.json` | `<ws>/.kiro/settings/mcp.json` | A | `kiro-cli mcp add` | automatic on save (IDE); `kiro-cli mcp status --name <n>`, `/mcp` (CLI) |
| OpenCode | `~/.config/opencode/opencode.json` | `<ws>/opencode.json` or `<ws>/.opencode/opencode.json` | E | `opencode mcp add` | restart; `opencode mcp list` |
| Pi | `~/.pi/agent/mcp.json` | `<ws>/.pi/mcp.json` (trusted projects) | A | `pi mcp add` | new session; `pi mcp list` |
| Cline | `~/.cline/data/settings/cline_mcp_settings.json` (VS Code: the extension's `globalStorage/.../settings/`) | (none) | A, remote `"type": "streamableHttp"` | MCP Servers > Configure | automatic |
| Zed | `~/.config/zed/settings.json` (Windows `%APPDATA%\Zed\settings.json`) | `<ws>/.zed/settings.json` | F | (none) | automatic on save |
| goose | `~/.config/goose/config.yaml` (Windows `%APPDATA%\Block\goose\config\`) | (none) | G | `goose configure` > Add Extension | restart session |

**Devin web app:** its stdio servers run on Devin's cloud machine, not the user's computer, so
they cannot reach a locally installed Vivado, PDM or JTAG cable. Use the Devin CLI on the
machine with the AMD tools, or have the user add the servers to the Devin machine image and
install the AMD tools there too. `amd-doc-search` (HTTP) works from the web app as is.

**Pi with `pi-mcp-adapter`:** that extension replaces Pi's built-in MCP and also reads
`<ws>/.mcp.json` and `~/.config/mcp/mcp.json` (shape A). Check `pi list` before choosing a file.

**Default to user scope** for `amd-doc-search`, `vivado-mcp-server`, `pdm` and `xsdb`, and write a
workspace file only when the user asks for a project config. A server's own writer may pick
the workspace for you (`pdm-mcp --install-config`); do not use it for a user-scope setup.
`chipscope` is per workspace,
because its output folder lives there.

## Shape A: `mcpServers`, with `command`/`args`/`env`

Cursor, Claude Code, Claude Desktop, Antigravity, Gemini CLI, Factory, Devin, Windsurf, Kiro,
Pi, Cline. The stdio entry is identical in all of them:

```json
{
  "mcpServers": {
    "xsdb": {
      "command": "/abs/path/xsdb-mcp-server",
      "args": ["--xsdb-path", "/abs/path/Vitis", "--working-dir", "/abs/path/ws"],
      "env": {}
    },
    "amd-doc-search": { "url": "https://ross.amd.com/mcp/doc-search" }
  }
}
```

The remote entry key differs:

| Client | Remote entry |
|---|---|
| Cursor, Kiro, Pi, Devin CLI, Windsurf | `{ "url": "..." }` |
| Antigravity | `{ "serverUrl": "..." }` (`url` also accepted) |
| Gemini CLI | `{ "httpUrl": "..." }` (`url` there means legacy SSE) |
| Claude Code, Factory | `{ "type": "http", "url": "..." }` |
| Cline | `{ "type": "streamableHttp", "url": "..." }` |
| Claude Desktop | not in the file: Settings > Connectors > Add custom connector |

Per-client extras worth setting: Kiro `"autoApprove": []`, Antigravity `"timeoutSeconds": 600`,
Gemini CLI `"timeout": 600000` (ms). Long Vivado runs need generous timeouts.

## Shape B: VS Code (`servers`, `type` required)

```json
{
  "servers": {
    "xsdb": {
      "type": "stdio",
      "command": "/abs/path/xsdb-mcp-server",
      "args": ["--xsdb-path", "/abs/path/Vitis"]
    },
    "amd-doc-search": { "type": "http", "url": "https://ross.amd.com/mcp/doc-search" }
  }
}
```

## Shape C: GitHub Copilot CLI (`type: local`, tool list)

```json
{
  "mcpServers": {
    "xsdb": {
      "type": "local",
      "command": "/abs/path/xsdb-mcp-server",
      "args": ["--xsdb-path", "/abs/path/Vitis"],
      "tools": ["*"]
    },
    "amd-doc-search": { "type": "http", "url": "https://ross.amd.com/mcp/doc-search", "tools": ["*"] }
  }
}
```

## Shape D: Codex (`config.toml`)

```toml
[mcp_servers.xsdb]
command = "/abs/path/xsdb-mcp-server"
args = ["--xsdb-path", "/abs/path/Vitis"]
env = { }
startup_timeout_sec = 60
tool_timeout_sec = 7200   # long Vivado/PDM calls; the default timeout cuts them off

[mcp_servers.amd-doc-search]
url = "https://ross.amd.com/mcp/doc-search"
```

## Shape E: OpenCode (`mcp`, command is one array, `environment`)

Current releases nest servers under `mcp.servers`. Older releases put them directly under
`mcp` and use `"enabled": true`. Match the file, or let `opencode mcp add` write it:

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "xsdb": {
        "type": "local",
        "command": ["/abs/path/xsdb-mcp-server", "--xsdb-path", "/abs/path/Vitis"],
        "environment": {}
      },
      "amd-doc-search": { "type": "remote", "url": "https://ross.amd.com/mcp/doc-search" }
    }
  }
}
```

```bash
opencode mcp add xsdb --global -- /abs/path/xsdb-mcp-server --xsdb-path /abs/path/Vitis
opencode mcp add amd-doc-search --global --url https://ross.amd.com/mcp/doc-search
```

OpenCode's default request timeout is short; if Vivado calls time out, add the `timeout`
setting the installed version documents.

## Shape F: Zed (`context_servers`)

```json
{
  "context_servers": {
    "xsdb": {
      "command": "/abs/path/xsdb-mcp-server",
      "args": ["--xsdb-path", "/abs/path/Vitis"],
      "env": {}
    },
    "amd-doc-search": { "url": "https://ross.amd.com/mcp/doc-search" }
  }
}
```

## Shape G: goose (`config.yaml` extensions)

```yaml
extensions:
  xsdb:
    name: xsdb
    type: stdio
    enabled: true
    cmd: /abs/path/xsdb-mcp-server
    args: ["--xsdb-path", "/abs/path/Vitis"]
    envs: {}
    timeout: 3600
  amd-doc-search:
    name: amd-doc-search
    type: streamable_http
    enabled: true
    uri: https://ross.amd.com/mcp/doc-search
    timeout: 300
```

## Terminal (CLI) clients

Most agent CLIs share their config with the matching IDE or app, so one setup covers both.
They also run where they are started: over SSH, a CLI runs the servers on the remote host,
which is where the AMD tools must be.

Use the CLI of the client you are running in, and check that it exists before calling it
(`command -v genie claude`, PowerShell `Get-Command`). Genie, AMD's Claude Code wrapper, sets
`GENIE_CLAUDE_BIN` and `GENIE_CREDENTIALS_FILE` in the environment of the commands it runs; its
CLI is `genie` (it forwards `mcp add`/`mcp list` to Claude Code and shares Claude Code's
files), and `claude` is often not installed next to it. If no CLI is found, edit the file by
hand.

The servers' own arguments start with `-` (`--stdio`, `--pdm-bin`, `--xsdb-path`), so put
**all client options before the server name** and the server's command line after `--`.
Otherwise the client parses `--xsdb-path` as its own flag. Each CLI below is shown adding
`amd-doc-search` first (always set it up first), then the same `xsdb` stdio server with one
environment variable. Run `<cli> mcp add --help` first, because flags change between versions.

| CLI | Binary | Shares config with | Writes to |
|---|---|---|---|
| Claude Code | `claude` | Claude Code IDE extensions, Genie | `~/.claude.json` (`--scope user`), `<ws>/.mcp.json` (`--scope project`); the default `--scope local` is a per-project section of `~/.claude.json`, not user scope |
| Genie | `genie` | Claude Code (same files) | as Claude Code |
| Codex CLI | `codex` | Codex IDE extension and app | `~/.codex/config.toml` |
| GitHub Copilot CLI | `copilot` | (its own file; VS Code is separate) | `~/.copilot/mcp-config.json` |
| Cursor CLI | `agent` (alias `cursor-agent`) | Cursor (Grok Build) editor | `~/.cursor/mcp.json`, `<ws>/.cursor/mcp.json` |
| Antigravity CLI | `agy` | Antigravity app and IDE | `~/.gemini/config/mcp_config.json`, `<ws>/.agents/mcp_config.json` |
| Gemini CLI | `gemini` | | `~/.gemini/settings.json` (`-s user`), `<ws>/.gemini/settings.json` |
| Factory Droid | `droid` | Factory app and IDE plugins | `~/.factory/mcp.json` |
| Devin CLI | `devin` | Devin Desktop / Windsurf (user file) | `~/.config/devin/mcp_config.json` (`-s user`), `<ws>/.devin/` (`-s project`, `-s local`) |
| Kiro CLI | `kiro-cli` | Kiro IDE | `~/.kiro/settings/mcp.json` (`--scope global`), `<ws>/.kiro/settings/mcp.json` |
| OpenCode | `opencode` | OpenCode desktop app and IDE | `~/.config/opencode/opencode.json` (`--global`), else the project config |
| Pi | `pi` | | `~/.pi/agent/mcp.json`, `<ws>/.pi/mcp.json` |
| goose | `goose` | goose desktop app | `~/.config/goose/config.yaml` |

```bash
# Claude Code: the server NAME FIRST, then the options, then `--` and the command. `-e` takes
# several values, so a name written after `-e K=V` is read as one more variable and the add
# fails with "Invalid environment variable format: <name>". In Genie, use `genie` instead.
claude mcp add amd-doc-search --scope user --transport http https://ross.amd.com/mcp/doc-search
claude mcp add xsdb --scope user --transport stdio -e K=V -- /abs/path/xsdb-mcp-server --xsdb-path /abs/path/Vitis

# Codex
codex mcp add amd-doc-search --url https://ross.amd.com/mcp/doc-search
codex mcp add --env K=V xsdb -- /abs/path/xsdb-mcp-server --xsdb-path /abs/path/Vitis
# then add tool_timeout_sec = 7200 under [mcp_servers.vivado-mcp-server] by hand (no flag for it)

# GitHub Copilot CLI
copilot mcp add --transport http amd-doc-search https://ross.amd.com/mcp/doc-search
copilot mcp add --env K=V xsdb -- /abs/path/xsdb-mcp-server --xsdb-path /abs/path/Vitis

# Cursor CLI: no add command; edit ~/.cursor/mcp.json (shape A), then approve the servers
agent mcp enable xsdb

# Antigravity CLI: flags must precede the name
agy mcp add amd-doc-search https://ross.amd.com/mcp/doc-search
agy mcp add --env K=V xsdb -- /abs/path/xsdb-mcp-server --xsdb-path /abs/path/Vitis

# Gemini CLI
gemini mcp add -s user --transport http amd-doc-search https://ross.amd.com/mcp/doc-search
gemini mcp add -s user -e K=V xsdb /abs/path/xsdb-mcp-server -- --xsdb-path /abs/path/Vitis

# Factory Droid: the whole command line is one quoted argument
droid mcp add --type http amd-doc-search https://ross.amd.com/mcp/doc-search
droid mcp add --env K=V xsdb "/abs/path/xsdb-mcp-server --xsdb-path /abs/path/Vitis"

# Devin CLI (default scope is local, a gitignored workspace file)
devin mcp add -s user amd-doc-search https://ross.amd.com/mcp/doc-search
devin mcp add -s user -e K=V xsdb -- /abs/path/xsdb-mcp-server --xsdb-path /abs/path/Vitis

# Kiro CLI: --command is the executable only; arguments go in --args as a JSON array
kiro-cli mcp add --name amd-doc-search --scope global --url https://ross.amd.com/mcp/doc-search
kiro-cli mcp add --name xsdb --scope global --command /abs/path/xsdb-mcp-server \
  --args '["--xsdb-path","/abs/path/Vitis"]' --env K=V

# OpenCode
opencode mcp add --global --url https://ross.amd.com/mcp/doc-search amd-doc-search
opencode mcp add --global --env K=V xsdb -- /abs/path/xsdb-mcp-server --xsdb-path /abs/path/Vitis

# Pi
pi mcp add amd-doc-search --url https://ross.amd.com/mcp/doc-search
pi mcp add --env K=V xsdb -- /abs/path/xsdb-mcp-server --xsdb-path /abs/path/Vitis

# goose: interactive (goose configure > Add Extension > Command-line Extension), or edit
# config.yaml (shape G). For one session only:
goose session --with-extension "/abs/path/xsdb-mcp-server --xsdb-path /abs/path/Vitis"
```

Gemini CLI is the exception to the `--` rule: the command comes first, and `--` only fences off
the arguments that start with `-`. After any `mcp add`, open the file it wrote and check the
 entry. A mis-parsed flag shows up as a missing or extra `args` element.

### Verify from the terminal

| CLI | List servers and their status | Tools of one server |
|---|---|---|
| Claude Code | `claude mcp list` (connects to each); `/mcp` in a session | `/mcp` > server |
| Genie | `genie mcp list`; `/mcp` in a session | `/mcp` > server |
| Codex | `codex mcp list`, `codex mcp get <n>` | `/mcp` in a session |
| Copilot CLI | `copilot mcp list`, `copilot mcp get <n>` | `/mcp` in a session |
| Cursor CLI | `agent mcp list` | `agent mcp list-tools <n>` |
| Antigravity CLI | `agy mcp list`; `/mcp` in a session | `/mcp` |
| Gemini CLI | `gemini mcp list`; `/mcp` in a session | `/mcp desc` |
| Factory Droid | `droid mcp list` | `/mcp` in a session |
| Devin CLI | `devin mcp list` | `/mcp` in a session |
| Kiro CLI | `kiro-cli mcp list`, `kiro-cli mcp status --name <n>` | `/mcp` in a session |
| OpenCode | `opencode mcp list` | `/mcps` in a session |
| Pi | `pi mcp list` (connects; exit 1 if any server fails) | `/mcp` in a session |
| goose | `goose info -v` | in a session, ask for the tool list |

A server listed as connected with a tool count is ready. Then run the server's state check
(servers.md) from inside a session.

### Approvals and non-interactive runs

CLIs ask before using a new server or tool. In scripted (`-p` / headless) runs that prompt
cannot be answered, so the tools look missing. Approve them up front: Cursor
`agent mcp enable <n>` or `agent --approve-mcps`, Kiro `"autoApprove": ["*"]` in the entry, Gemini
`"trust": true` in the entry, and for the others the CLI's documented allow-list or permissions
setting (Claude Code `--allowedTools "mcp__vivado-mcp-server__*"`, Droid `droid mcp permissions`). Only
auto-approve on the user's request: `vivado_execute` and `xsdb_execute` run arbitrary Tcl.

## Editing safely

1. Copy the file: `cp -p FILE FILE.bak-$(date +%Y%m%d-%H%M%S)` (PowerShell:
   `Copy-Item FILE "FILE.bak-$(Get-Date -Format yyyyMMdd-HHmmss)"`).
2. Parse it (JSON, JSONC, TOML or YAML), change or add only your entry, write it back, and
   re-parse it to confirm it is valid. Never rewrite the file from memory: other entries and
   their credentials must survive byte for byte. JSONC files (OpenCode, Zed, VS Code) may hold
   comments; edit them as text if a JSON parser would drop the comments.
3. Use absolute paths. `~` and `$HOME` are not expanded in `command` by every client (Pi is one
   that does). On Windows, write JSON paths with doubled backslashes (`C:\\AMDDesignTools\\...`)
   or forward slashes, and TOML paths in single quotes.
4. Tools started by an editor do not inherit the shell's `PATH` or a sourced `settings64.sh`
   (`settings64.bat` on Windows); put tool paths in `args`/`env` explicitly.
5. Never put credentials in a workspace file that is committed (`.mcp.json`, `.cursor/mcp.json`,
   `.factory/mcp.json`, `.devin/mcp_config.json`, `.kiro/settings/mcp.json`, `opencode.json`).
   None of these four servers needs a credential.

## Installing this skill in each client

Skills are folders with a `SKILL.md`. Most clients read the shared Agent Skills location; put
the folder there and add a link for the clients that use their own directory:

| Location | Read by |
|---|---|
| `~/.agents/skills/` (user) or `<ws>/.agents/skills/` | Codex, Cursor, GitHub Copilot (VS Code, CLI), OpenCode, Factory Droid, Pi, Kiro CLI 3.7.1+, Antigravity, goose, Amp, Gemini CLI, Devin (repo) |
| `~/.claude/skills/` or `<ws>/.claude/skills/` | Claude Code (also read by Cursor, Copilot, OpenCode, Devin) |
| `~/.kiro/skills/` or `<ws>/.kiro/skills/` | Kiro IDE and CLI |
| `~/.gemini/config/skills/` | Antigravity (personal) |

```bash
mkdir -p ~/.agents/skills ~/.claude/skills
cp -r ross-setup ~/.agents/skills/
ln -s ~/.agents/skills/ross-setup ~/.claude/skills/ross-setup
```

Windows (PowerShell; a directory junction needs no administrator rights, unlike a symlink):

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.agents\skills", "$env:USERPROFILE\.claude\skills" | Out-Null
Copy-Item -Recurse ross-setup "$env:USERPROFILE\.agents\skills\"
New-Item -ItemType Junction -Path "$env:USERPROFILE\.claude\skills\ross-setup" -Target "$env:USERPROFILE\.agents\skills\ross-setup"
```

Clients that install the Ross plugin (Cursor, Claude Code, Codex) get the skill with the plugin.
