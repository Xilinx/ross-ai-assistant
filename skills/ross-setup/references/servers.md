<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# The servers: doc search first, then the four tool servers

Per server: where it comes from, how to find an existing install, how to verify it, the
config entry, and the state check, on Linux and Windows. Client file locations and formats
are in [clients.md](clients.md). Complete per-OS examples are in
[example-setup.md](example-setup.md).

The failure lists below cover the MCP servers and their config. For an AMD tool error they
do not list (license checkout, `hw_server`/`cs_server`, cable drivers, installer, a Vivado
or PDM message ID), query `vivado_doc_search` with the exact message before trying a fix
(SKILL.md, "Troubleshooting with doc search").

## Default AMD tool locations (2026.2)

The default release is **2026.2** for Vivado, Vitis, PDM and `hw_server`. Use another release
only when 2026.2 is not installed or the user asks for one.

From 2025.1, the AMD Unified Installer puts every product of a release under one release
folder, `<install_dir>/<release>/<Product>` (UG973 "Installer Changes", UG1742
"Setting Up the Environment"). Its default `<install_dir>` is `/opt/Xilinx` on Linux and
`C:\AMDDesignTools` on Windows. The install path must not contain spaces.

| Tool (2026.2) | Linux default | Windows default |
|---|---|---|
| release root `<amd-root>` | `/opt/Xilinx/2026.2` | `C:\AMDDesignTools\2026.2` |
| Vivado (`VIVADO_PATH`, `vivadoAI.vivadoPath`) | `/opt/Xilinx/2026.2/Vivado/bin/vivado` | `C:\AMDDesignTools\2026.2\Vivado\bin\vivado.bat` |
| Vivado environment script | `/opt/Xilinx/2026.2/Vivado/settings64.sh` | `C:\AMDDesignTools\2026.2\Vivado\settings64.bat` |
| Vitis root (XSDB `--xsdb-path`) | `/opt/Xilinx/2026.2/Vitis` | `C:\AMDDesignTools\2026.2\Vitis` |
| XSDB launcher | `/opt/Xilinx/2026.2/Vitis/bin/xsdb` | `C:\AMDDesignTools\2026.2\Vitis\bin\xsdb.bat` |
| PDM (`--pdm-bin`) | `/opt/Xilinx/2026.2/Pdm/bin/pdm` | `C:\AMDDesignTools\2026.2\Pdm\bin\pdm.bat` |
| `hw_server` | `/opt/Xilinx/2026.2/Vivado/bin/hw_server` | `C:\AMDDesignTools\2026.2\Vivado\bin\hw_server.bat` |
| `cs_server` (`CHIPSCOPE_MCP_CS_SERVER`) | `/opt/Xilinx/2026.2/Vivado/bin/cs_server` | `C:\AMDDesignTools\2026.2\Vivado\bin\cs_server.bat` |
| Lab Edition (hardware only) | `/opt/Xilinx/2026.2/Vivado_Lab/bin/vivado_lab` | `C:\AMDDesignTools\2026.2\Vivado_Lab\bin\vivado_lab.bat` |

On Windows the launchers are `.bat` files, not `.exe`. Point the MCP config at the `.bat`.

Many sites install elsewhere: `/tools/Xilinx`, a shared network mount, or a custom folder.
Releases before 2025.1 used the older layout `<install_dir>/<Product>/<release>`, for example
`/tools/Xilinx/Vivado/2024.2/bin/vivado` or `C:\Xilinx\Vivado\2024.2\bin\vivado.bat`. Find the
real location of the release the user named, else of 2026.2:

```bash
# Linux
ls -d /opt/Xilinx/*/Vivado /tools/Xilinx/*/Vivado /tools/Xilinx/Vivado/* 2>/dev/null
command -v vivado xsdb pdm hw_server      # a sourced settings64.sh puts them on PATH
echo "$XILINX_VIVADO" "$XILINX_VITIS"     # set by settings64.sh
```

```powershell
# Windows (PowerShell)
Get-ChildItem C:\AMDDesignTools\*\Vivado, C:\Xilinx\*\Vivado, C:\Xilinx\Vivado\* -Directory -ErrorAction SilentlyContinue
where.exe vivado xsdb pdm hw_server
$env:XILINX_VIVADO; $env:XILINX_VITIS
```

Confirm the release with `vivado -version` (`vivado.bat -version`) before using a path. If the
user named a release, use that one even when a newer one is installed; do not move them to
the newest. If they named none and several releases are installed without 2026.2, ask which
one to use.

## Server binaries per OS

**Download:** the Ross MCP downloads are on the
[Ross Agentic AI downloads page](https://www.amd.com/en/support/downloads/ross-agentic-ai.html):
the Vivado MCP server (`vivado-mcp-server-linux-amd64-<version>`,
`vivado-mcp-server-windows-amd64-<version>.exe`), ChipScope MCP
(`chipscope-mcp-onefile-lin64-<version>.tgz`, `chipscope-mcp-onefile-win-<version>.zip`),
the Vivado AI Extension (`vivado-ai-extension-<version>.vsix`) and the embedding models for the
local knowledge base. Take the newest version listed. If a server is not on the machine, send
the user to that page for the file for their OS and wait; do not download it from another
site. If the page does not list a server the user needs (at the time of writing it does not
list PDM MCP or XSDB MCP), tell the user to look there first and otherwise ask their AMD
contact for it.

The agent can also fetch the files on that page itself, through OMS: it gives the user a local
sign-in URL (`scripts/ross_signin.py`), the user signs in with their AMD account, and the files
download with the user's own token. See [download.md](download.md).

Keep the binaries in one permanent folder of the user's choice, `<mcp-dir>`. Typical choices
are `~/amd-mcp` on Linux and `%USERPROFILE%\amd-mcp` on Windows, with no spaces in the path.

| Server | Linux | Windows |
|---|---|---|
| Vivado MCP | `vivado-mcp-server-linux-amd64-<version>` | `vivado-mcp-server-windows-amd64-<version>.exe` |
| ChipScope MCP | `chipscope-mcp-onefile-lin64-<version>.tgz` (or `onedir`) > `chipscope-mcp` | `chipscope-mcp-onefile-win-<version>.zip` > `chipscope-mcp.exe` |
| PDM MCP | `pdm-mcp` | `pdm-mcp.exe` |
| XSDB MCP | `xsdb-mcp-server-<version>-linux-amd64.tar.gz` > `xsdb-mcp-server` | `xsdb-mcp-server-<version>-windows-amd64.zip` > `xsdb-mcp-server.exe` |

Linux needs `chmod +x` on each binary. Windows may block downloaded executables; if a server
will not start, run `Unblock-File <path>` in PowerShell.

Look for existing binaries before asking the user. Check the client configs already on disk
first, then search:

```bash
find ~ -maxdepth 4 \( -name 'vivado-mcp-server*' -o -name chipscope-mcp -o -name pdm-mcp -o -name xsdb-mcp-server \) -type f 2>/dev/null
```

```powershell
Get-ChildItem $env:USERPROFILE -Recurse -Depth 4 -ErrorAction SilentlyContinue -Include 'vivado-mcp-server*.exe','chipscope-mcp.exe','pdm-mcp.exe','xsdb-mcp-server.exe'
```

### Servers bundled with the Ross plugin

The Ross plugin (Cursor, Claude Code, Codex) comes in two editions with the same name,
`amd-ross-ai-assistant` (`amd-ross-agentic-ai-assistant` before 2026.12.1), so the name does
not tell you which one is installed. Its files do:

| Edition | At the plugin root | Servers |
|---|---|---|
| Skills only | `skills/`, no `servers/` | none: set each server up from the downloads above |
| Skills and MCP servers | `skills/`, `servers/launch.cjs`, `mcp.json` or `.mcp.json` | all four, registered by the plugin itself |

`<plugin>` is two folders above this skill (`<plugin>/skills/ross-setup`) when the skill came
with the plugin. The other edition, or a plugin installed next to a skill copied by hand or
from the VSIX, is in the client's plugin folders:

```bash
find ~/.cursor/plugins ~/.claude/plugins ~/.codex/plugins -maxdepth 7 -path '*/servers/launch.cjs' 2>/dev/null
```

```powershell
Get-ChildItem "$env:USERPROFILE\.cursor\plugins", "$env:USERPROFILE\.claude\plugins", "$env:USERPROFILE\.codex\plugins" -Recurse -Depth 7 -Filter launch.cjs -ErrorAction SilentlyContinue | Where-Object { $_.Directory.Name -eq 'servers' }
```

No match means no MCP edition is installed. Both editions installed in one client load every
skill twice: report it and suggest keeping the MCP edition; do not uninstall either unasked.

The MCP edition keeps the servers in `<plugin>/servers/<server>/<platform>/`, where
`<platform>` is `linux-amd64` or `windows-amd64`. Its MCP config registers them as `vivado`,
`chipscope`, `xsdb` and `pdm`, each started as `node <plugin>/servers/launch.cjs <server>
[args]`; the launcher picks the build for the host. A folder holds either the executable
itself (2026.12.1 release candidates) or, when the plugin has `servers/index.json`, the
producer's download unchanged (often a `.zip` or `.tar.gz`): the index names each file and
its SHA-256, and on first start the launcher checks the archive and unpacks it into a cache,
`ROSS_MCP_CACHE` if set, else `~/.cache/ross-mcp` (`$XDG_CACHE_HOME/ross-mcp`) on Linux or
`%LOCALAPPDATA%\ross-mcp` on Windows. Either way, the launcher is the simplest check:
`node <plugin>/servers/launch.cjs <server> --version` (`--help` for XSDB) runs the bundled
build. The executables in release 2026.12.1:

| Server | `linux-amd64` | `windows-amd64` | Version from |
|---|---|---|---|
| Vivado MCP | `vivado-mcp-server-oms-linux-amd64-<version>` | `vivado-mcp-server-oms-windows-amd64-<version>.exe` | `--version` (`vivado-mcp-server 2026.12.1-RC2 ...`) |
| ChipScope MCP | `chipscope-mcp` (onefile) | `chipscope-mcp.exe` (onefile) | `--version` (`chipscope-mcp 2026.12.1+build.2...`); `build_manifest.json` beside it names the bundled `chipscopy` |
| PDM MCP | `pdm-mcp` | `pdm-mcp.exe` | `--version` (`pdm-mcp 2026.12.1`, with the PDM releases it is built for) |
| XSDB MCP | `xsdb-mcp-server`, with `scripts/` | `xsdb-mcp-server.exe`, with `scripts/` | none: it has no version flag; the plugin release is its version |

The same files come as one archive, `ross-mcp-bundle-<version>.tar.gz`. With the MCP edition
installed:

- **Do not download these servers again** and do not add a second client entry for them.
  Run each server's self-test through the launcher, or on the executable in the folder or
  the cache, as for a download. The one
  exception is an outdated Vivado server: see "Upgrade an installed Vivado MCP server".
- **`node` must be on the client's `PATH`** (the client's, not only your shell's). Without
  it all four plugin servers fail to start: install Node.js, then reload the client.
- **The AMD tools are still the user's.** The plugin entries pass no `VIVADO_PATH`,
  `--xsdb-path` or `--pdm-bin`, so each server finds its tool on `PATH` or at its default.
  When the tool is elsewhere, put its `bin` folder on the client's `PATH`, or, if the client
  can disable the plugin's entry, disable it and register the bundled executable (in the
  folder, or in the cache once started) with the full entry from the server's section below.
- **Vivado twice in Cursor:** the Vivado AI Extension also registers a Vivado server. Keep
  one and disable the other in the client's MCP settings. Never edit the plugin's files; a
  plugin update replaces them.

With the skills-only edition, in VS Code with GitHub Copilot, and in other clients, the
plugin gives no servers: use the downloads above.

**Windows paths in config files:** JSON needs every backslash doubled
(`"C:\\AMDDesignTools\\2026.2\\Vivado\\bin\\vivado.bat"`). Forward slashes
(`"C:/AMDDesignTools/2026.2/Vivado/bin/vivado.bat"`) also work in most clients. TOML (Codex)
takes single-quoted literal strings, `'C:\AMDDesignTools\2026.2\Vivado\bin\vivado.bat'`.

---

## Documentation search (`amd-doc-search`): set up first

A hosted, remote (Streamable HTTP) MCP server: `https://ross.amd.com/mcp/doc-search`. Nothing
to download, no credential, identical on Linux and Windows. It reports itself as
`AMD Doc Search` and offers one tool, `vivado_doc_search`. Despite the tool's name it covers
Vivado, Vitis, PetaLinux and Vitis AI, plus device, board and licensing documentation.

Set it up before every other server (SKILL.md step 0); later steps use it to troubleshoot AMD
tool errors.

**Entry:** a remote entry named `amd-doc-search` with that URL. The key differs per client
(`url`, `serverUrl`, `httpUrl`, `"type": "http"`); see clients.md. Example (Claude Code):

```bash
claude mcp add amd-doc-search --scope user --transport http https://ross.amd.com/mcp/doc-search
```

In Cursor and VS Code, check for the Vivado AI Extension first ("Who manages Vivado MCP"
below): when it is installed it registers `amd-doc-search` itself, so a missing tool means
repairing the extension ("Extension" below), not adding an entry. Without it, add the entry
by hand when `vivado_doc_search` is not in the tool list, and remove a hand entry if the tool
then appears twice.

**State check:** `vivado_doc_search` with
`{"query": "connect_hw_server default URL", "tool": ["vivado design suite"], "version": ["2026.2"], "limit": 2}`.
Working = chunks, each with a `title` and a `url` on `docs.amd.com` or
`adaptivesupport.amd.com`.

**Tool arguments:** `query` (required), `limit` (1-50, default 10), `alpha` (0 = keyword,
1 = semantic, default 0.5; use about 0.2 for exact message IDs), and optional filters `tool`
(`vivado design suite`, `vitis`, `petalinux tools`, `vitis ai`), `version` (for example
`2026.2`) and `family` (for example `versal`, `vck190 evaluation kit`). Values outside the
server's lists are rejected, so read the tool schema when unsure.

**Endpoint probe without a client** (a JSON `result` naming `AMD Doc Search` means the network
path is fine and any remaining problem is in the client config):

```bash
# Linux
curl -sS -m 20 -X POST https://ross.amd.com/mcp/doc-search \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"probe","version":"1"}}}' \
  | head -c 300
```

```powershell
# Windows
$body = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"probe","version":"1"}}}'
(Invoke-WebRequest -UseBasicParsing -Method Post -Uri https://ross.amd.com/mcp/doc-search -TimeoutSec 20 `
  -ContentType 'application/json' -Headers @{Accept = 'application/json, text/event-stream'} -Body $body).Content.Substring(0, 300)
```

**Known failure modes:**

| Symptom | Cause | Fix |
|---|---|---|
| Probe times out, or `curl: (6)`/`(7)` (could not resolve or connect) | no route to the internet, firewall, or a proxy is required | ask the user for the site proxy; set `HTTPS_PROXY` in the environment the *client* starts from (not only in a terminal) and restart the client |
| Probe reports a certificate error | a TLS-inspecting proxy | the user installs the site's root certificate for the client (Node-based clients read `NODE_EXTRA_CA_CERTS`); never disable certificate checks |
| Probe works, tool missing in the client | entry not loaded: wrong key for this client, invalid JSON, or no reload | compare the entry with clients.md for this client, re-parse the file, reload |
| Client only runs local (stdio) servers | the client has no remote-server support | use the client's connector UI if it has one (Claude Desktop: Settings > Connectors), or skip doc search for that client and say so |
| Tool works, results empty | filters too narrow or a value the index does not use | drop `version`, then `family`, then `tool`; reword the query |
| Documentation queries must not leave the site | policy | deploy the AMD Embedded Local Knowledge Base (Docker; its embedding models are on the Ross downloads page) and point the entry at its `http://127.0.0.1:<port>/mcp/doc-search` (use `127.0.0.1`, not `localhost`, which can resolve to IPv6 `::1`) |

---

## Vivado MCP (`vivado-mcp-server`)

**Two ways to provide it; use one per client, never both:**

| Way | When |
|---|---|
| The **Vivado AI Extension** VSIX (Cursor, VS Code). It bundles and registers the MCP server and `amd-doc-search`, and bundles the Ross skills; no MCP config to write. | The user has it installed, or asks for it. |
| The standalone **Vivado MCP server** binary for the OS (`amd-doc-search` is its own entry, above). | Every other case, in every client, including Cursor and VS Code when the skills came from the Ross plugin and there is no extension. The VSIX is then optional: say so, and do not download it unasked. |

Where to get them: the binaries and the VSIX are on the
[Ross Agentic AI downloads page](https://www.amd.com/en/support/downloads/ross-agentic-ai.html).

**Entry name: `vivado-mcp-server`**, the key the extension writes. Never `vivado`: that key
belongs to a plugin that ships a Vivado server of its own. Clients do not treat two names for
one server as one, so both would list every Vivado tool twice, and the extension reads a
`vivado` entry as such a plugin and stops registering its own.

### Who manages Vivado MCP (check before any download)

```bash
# Linux. The extension in this editor (prints e.g. amd.vivado-ai-extension@1.2.3):
cursor --list-extensions --show-versions | grep -i vivado-ai-extension    # or: code ...
# The Ross plugin, wherever a client installed it; a servers/launch.cjs marks the MCP edition:
ls -d ~/.cursor/plugins/local/*ross* ~/.cursor/plugins/cache/*/*ross* ~/.claude/plugins/cache/*/*ross* 2>/dev/null
find ~/.cursor/plugins ~/.claude/plugins ~/.codex/plugins -maxdepth 7 -path '*/servers/launch.cjs' 2>/dev/null
# Existing Vivado and doc-search entries, under either name:
grep -l -E '"(vivado|vivado-mcp-server|amd-doc-search)"' ~/.claude.json ~/.cursor/mcp.json \
  ~/.config/Code/User/mcp.json 2>/dev/null
```

```powershell
# Windows
cursor --list-extensions --show-versions | Select-String vivado-ai-extension   # or: code ...
Get-ChildItem "$env:USERPROFILE\.cursor\plugins\local\*ross*", "$env:USERPROFILE\.cursor\plugins\cache\*\*ross*", "$env:USERPROFILE\.claude\plugins\cache\*\*ross*" -ErrorAction SilentlyContinue
Get-ChildItem "$env:USERPROFILE\.cursor\plugins", "$env:USERPROFILE\.claude\plugins", "$env:USERPROFILE\.codex\plugins" -Recurse -Depth 7 -Filter launch.cjs -ErrorAction SilentlyContinue | Where-Object { $_.Directory.Name -eq 'servers' }
```

The Ross plugin (`amd-ross-ai-assistant`; `amd-ross-agentic-ai-assistant` before 2026.12.1)
comes in two editions under the same name: **skills only**, or **skills plus MCP servers**
(`servers/launch.cjs` and an `mcp.json` at its root; it registers `vivado`, `chipscope`,
`xsdb` and `pdm` itself). The `find` above lists the MCP edition only.

In a remote (SSH) window, run these on the remote host: the extension and its server run there.
Read the entries without printing other servers' secrets (SKILL.md, Rules).

| Found | Do |
|---|---|
| Extension installed | It owns `vivado-mcp-server` and `amd-doc-search` in this editor. Not working: repair it (below). Add no binary entry. |
| Extension, plus a `vivado` entry from a plugin that ships a server | The extension stands down for that plugin when `vivadoAI.mcpRegistration` is `auto` (default). Leave both; tools appear once. |
| Extension, plus a hand-written `vivado` or `vivado-mcp-server` entry | Two registrations: every tool appears twice. Keep the extension's. Offer to remove the hand-written one, or, if the user wants their own, set `vivadoAI.mcpRegistration` to `never`. |
| Ross plugin, skills only, no extension | VSIX optional. Set up the binary only if Vivado MCP is not working. |
| Ross plugin, MCP edition, no extension | VSIX optional. The plugin's `vivado` is the Vivado MCP server: check that it works; add no binary entry. |
| Claude Code and the extension | The extension registers `vivado-mcp-server` in Claude Code too when `vivadoAI.claudeCodeRegistration` is `enabled`; then do not add one. With `ask` or `disabled` it writes none, so register the binary under the same name; if the user later enables it, the extension offers to take that entry over (*Replace* or *Keep Mine*) instead of adding another. |

### Extension (Cursor / VS Code)

**Repair, when it is installed but the Vivado tools are missing or failing:** set
`vivadoAI.vivadoPath` (step 2 below); check that `vivadoAI.mcpRegistration` is not `never`
(the user may have set it on purpose: ask before changing it); read *Output > Vivado MCP*,
which logs who owns the registration; then *Developer: Reload Window* (Cursor needs a full
restart for skills). Do not add a binary entry to work around it.

1. Install, when the user has asked for it: Extensions > `...` > *Install from VSIX...*, or
   `cursor --install-extension <file>.vsix` (`code --install-extension` for VS Code). In a
   remote SSH window, install it **in the remote**.
2. Set `vivadoAI.vivadoPath` in settings to the Vivado launcher: by default
   `/opt/Xilinx/2026.2/Vivado/bin/vivado` (Linux) or
   `C:\AMDDesignTools\2026.2\Vivado\bin\vivado.bat` (Windows). Local windows use user
   settings. A remote window uses the remote's machine settings
   (`~/.cursor-server/data/Machine/settings.json` or `~/.vscode-server/data/Machine/settings.json`).
   Without it the server falls back to `vivado` on `PATH`, which is often a different release.
3. The extension restarts its MCP server when that setting changes; tools disappear for a few
   seconds and come back.

### Binary (all other clients)

```bash
# Linux
chmod +x <mcp-dir>/vivado-mcp-server-linux-amd64-<version>
<mcp-dir>/vivado-mcp-server-linux-amd64-<version> --help | head
```

```powershell
# Windows
& "$env:USERPROFILE\amd-mcp\vivado-mcp-server-windows-amd64-<version>.exe" --help
```

Entry (Claude Code shown; see clients.md for the others):

```bash
# Linux
claude mcp add vivado-mcp-server --scope user --transport stdio \
  -e VIVADO_PATH=/opt/Xilinx/2026.2/Vivado/bin/vivado \
  -- <mcp-dir>/vivado-mcp-server-linux-amd64-<version> --stdio
```

```powershell
# Windows
claude mcp add vivado-mcp-server --scope user --transport stdio `
  -e VIVADO_PATH=C:\AMDDesignTools\2026.2\Vivado\bin\vivado.bat `
  -- "$env:USERPROFILE\amd-mcp\vivado-mcp-server-windows-amd64-<version>.exe" --stdio
```

Transport flag, pick one:

| Flag | Behaviour | When |
|---|---|---|
| `--stdio` | full server in-process, one per client | default choice; no shared state between IDEs |
| `--stdio-bridge` | starts (or reuses) a background HTTP server and bridges to it | Claude Desktop; clients that should share sessions |
| (none) | HTTP/SSE server on a port (`--port`, default 18090) | a server other clients connect to by URL |

Useful flags and variables:
- `VIVADO_PATH` (`--vivado-path`): the Vivado launcher (or its directory).
- `VIVADO_ENV_SCRIPT` (`--env-script`): a shell script sourced before Vivado starts.
- `XILINXD_LICENSE_FILE` (`--license-file`): the license server.
- `--enable-lsf=true` with `--lsf-env-script`, `--lsf-queue`, `--lsf-default-memory`,
  `--lsf-default-slots` (Linux, LSF farms only): runs big jobs on the farm. The session's
  working directory must be on storage the farm mounts.
- `--enable-ssh`.
- `--kill-all`: stops every MCP server process of this user. Running Vivado sessions survive.

`VIVADO_EXTENSION_SESSION=1` and `VIVADO_ATTACHABLE_SESSIONS=1` enable `extension_mode`
sessions that the AMD Vivado IDE extension attaches to. That mode is qualified for
**Vivado 2026.1 only**; with 2026.2 it is refused while ordinary sessions keep working. Leave
these unset unless the user needs that extension.

**State check:** call `vivado_list_sessions` (safe any time). Working = a JSON session list
(possibly empty). For the version actually launched: `vivado_start(working_dir=..., session_type="general")`,
then `vivado_execute` with `version -short; puts [info nameofexecutable]`, then `vivado_stop`.
Expect the release you configured: the one the user named, else `2026.2`.


**Binary probe without a client** (prints a JSON `result` with `serverInfo`):

```bash
# Linux
echo '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"t","version":"1"}}}' \
  | timeout 20 <mcp-dir>/vivado-mcp-server-linux-amd64-<version> --stdio | head -c 300
```

```powershell
# Windows
'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"t","version":"1"}}}' |
  & "$env:USERPROFILE\amd-mcp\vivado-mcp-server-windows-amd64-<version>.exe" --stdio | Select-Object -First 1
```

**Failures:**
- Tools missing after install: reload the client, and check *Output > Vivado MCP*.
- Wrong Vivado version: the path was resolved from `PATH`. Set `vivadoAI.vivadoPath` or
  `VIVADO_PATH`.
- A stale, already-running server still holds the old path; it keeps its environment until
  restarted.
- On Windows, a path containing spaces, or a `vivado.exe` used where `vivado.bat` belongs.


### Upgrade an installed Vivado MCP server

The Vivado MCP server works with any Vivado release, so keep it current whatever Vivado the
user runs (SKILL.md step 3). Upgrading changes the server binary (or the extension), never
the Vivado it drives.

1. **Installed version.** `<binary> --version` prints, for example,
   `vivado-mcp-server 2026.11.1 (commit: ..., channel: customer)`. If an older build has no
   `--version`, read the version from its file name, `vivado-mcp-server-<os>-amd64-<version>`.
   For the extension: `cursor --list-extensions --show-versions` (or `code ...`).
2. **Newest version.** The newest release on the downloads page (download.md, section 1). If
   you cannot read the page, ask the user what it lists; if neither works, finish the setup
   with the installed server and say the version could not be checked.
3. **Older: upgrade.** Download the newest file into `<mcp-dir>` next to the old one (step 4
   routes), `chmod +x` it, and check it with `--version` and the binary probe above. Then
   point the client entry's command at the new file and change nothing else in it: keep
   `VIVADO_PATH`, `--stdio` and every other flag and variable. For the extension, install the
   newer VSIX over the old one; `vivadoAI.vivadoPath` stays as it is.
   **A server the Ross plugin registers** is upgraded with the plugin, not file by file: first
   update the plugin through the client (a newer plugin release brings the newer server). If
   the newest plugin still bundles an older server and the user wants the newer one now,
   disable the plugin's `vivado` entry in the client's MCP settings and register the
   downloaded binary as a normal user-scope entry (the Vivado MCP section above), with
   `VIVADO_PATH` set to the Vivado the plugin's server used (the one on the client's `PATH`).
   Never replace or edit files in the plugin folder.
   When you write the command before the new file exists (a plan, a dry run, or the newest
   version still unread), write `<newest>` where the version goes, for example
   `vivado-mcp-server-linux-amd64-<newest>`, and say where the real name comes from. Do not
   fill in the installed file's name: a reader runs that command as written and stays on the
   old server.
4. **Restart.** Reload the client so it starts the new server. A server that is still running
   keeps the old binary; stop it only if you started it.
5. **Report** the old and new version, the entry you changed, and that the Vivado release is
   unchanged. Leave the old binary in place and tell the user it can be deleted once the new
   one works.

---

## ChipScope MCP (`chipscope`)

Versal hardware debug through ChipScoPy. Distributed as a PyInstaller archive (`onefile`, or
`onedir` with an `_internal/` folder). Extract it to a **permanent** folder; the client runs the
binary from there. On first start it unpacks bundled plugins to a per-user cache
(`~/.local/share/chipscope-mcp/plugins` on Linux), so the first start is slower.

```bash
# Linux
./chipscope-mcp version                                        # release + bundled chipscopy version
./chipscope-mcp doctor --dry-run --dir /abs/path/ws            # read-only preflight; exit 0 = ok
./chipscope-mcp doctor --fix --dir /abs/path/ws --client cursor   # or vscode / claude / all
```

```powershell
# Windows
.\chipscope-mcp.exe version
.\chipscope-mcp.exe doctor --dry-run --dir C:\path\to\ws
.\chipscope-mcp.exe doctor --fix --dir C:\path\to\ws --client cursor
```

`doctor --fix` writes and merges `<ws>/.cursor/mcp.json` and/or `<ws>/.vscode/mcp.json`
(+ `.vscode/settings.json` with `chat.mcp.apps.enabled: true`), and fills in
`CHIPSCOPE_MCP_CS_SERVER` when it finds `cs_server`. For Claude Code, from the workspace:

```bash
claude mcp add chipscope \
  -e CHIPSCOPE_MCP_OUTPUT_DIR=/abs/path/ws/chipscope-mcp-out \
  -e CHIPSCOPE_MCP_CS_SERVER=/opt/Xilinx/2026.2/Vivado/bin/cs_server \
  -- /abs/path/chipscope-mcp start
```

Entry (Windows values shown):

```json
"chipscope": {
  "command": "C:\\Users\\you\\amd-mcp\\chipscope-mcp-onefile-win\\chipscope-mcp.exe",
  "args": ["start"],
  "env": {
    "CHIPSCOPE_MCP_OUTPUT_DIR": "C:\\path\\to\\ws\\chipscope-mcp-out",
    "CHIPSCOPE_MCP_CS_SERVER": "C:\\AMDDesignTools\\2026.2\\Vivado\\bin\\cs_server.bat"
  }
}
```

Optional variables:
- `HW_SERVER_URL` / `CS_SERVER_URL`: servers to connect to by default, as `TCP:host:port` or
  `host:port`, not `http://`. Typical local ports: `hw_server` 3121, `cs_server` 3042.
- `CHIPSCOPE_MCP_CS_SERVER`: full path to a `cs_server` to launch when none is running.
  Otherwise Vivado's `bin` must be on `PATH`.

**State check:** `chipscope_version` (no hardware needed). Working = version text. With
hardware: `chipscope_session` to connect, then `chipscope_device` to list devices.

**Failures:**
- `doctor --dry-run` FAIL lines carry a `Fix:` hint.
- No `cs_server` found: set `CHIPSCOPE_MCP_CS_SERVER`.
- `hw_server` newer than the chipscopy release: use the 2026.2 `hw_server` with the 2026.2
  ChipScope MCP.

---

## PDM MCP (`pdm`)

One self-contained executable, `pdm-mcp` (Linux) or `pdm-mcp.exe` (Windows). Needs PDM
installed and licensed. Its Windows support is marked early by its own install guide.

```bash
# Linux
chmod +x pdm-mcp
./pdm-mcp --verify --pdm-bin /opt/Xilinx/2026.2/Pdm/bin/pdm      # must print "ready"
./pdm-mcp --install-config --client cursor --pdm-bin /opt/Xilinx/2026.2/Pdm/bin/pdm   # or claude / vscode
./pdm-mcp --print-config --client cursor --pdm-bin ...           # show the snippet, write nothing
```

```powershell
# Windows
.\pdm-mcp.exe --verify --pdm-bin C:\AMDDesignTools\2026.2\Pdm\bin\pdm.bat
.\pdm-mcp.exe --print-config --client cursor --pdm-bin C:\AMDDesignTools\2026.2\Pdm\bin\pdm.bat
```

`--install-config` writes the **workspace** file (`.cursor/mcp.json`, `.mcp.json`,
`.vscode/mcp.json`) in the current directory and writes nothing if that file already exists
(it prints the snippet and suggests `--out`). Use it only when the user asks for a project
config; its own INSTALL.md suggests it for every setup, but the default here is user scope. For
user scope, pass the same command line to the client's `mcp add` with its user-scope option
(`claude mcp add pdm --scope user -- /abs/path/pdm-mcp --pdm-bin <pdm>`, `genie` in Genie), or
merge the `--print-config` snippet into the user file by hand. Run `pdm-mcp` by its absolute
path for either writer: it writes the command as it was invoked, so `./pdm-mcp` ends up in the
config as a relative path that the client cannot start.

```json
"pdm": {
  "command": "/abs/path/pdm-mcp",
  "args": ["--pdm-bin", "/opt/Xilinx/2026.2/Pdm/bin/pdm"]
}
```

Always pass `--pdm-bin`: an editor does not inherit the shell that found PDM. On Linux, add
`"env": { "DISPLAY": "<display>" }` only if PDM fails without an X display, using a display that
is live on that host (ask the user). Do not guess the PDM release: a wrong one runs fine and
returns wrong numbers.

PDM is found from `--pdm-bin` or `PDM_MCP_PDM_BIN`, then `RDI_BINROOT/pdm`, then `pdm` on
`PATH`. Sessions and logs live in `~/.pdm-mcp-py` (`%USERPROFILE%\.pdm-mcp-py`) and survive an
editor restart.

**State check:** `pdm_diag`. Working = JSON with `server_version` and `tool_count: 11`;
`session_state: "not running"` is normal (a PDM session starts on first use).

---

## XSDB MCP (`xsdb`)

One Go binary, `xsdb-mcp-server` (`xsdb-mcp-server.exe` on Windows), shipped with
`scripts/xsdb_socket_server.tcl` (required) and `scripts/versal_helpers.tcl`. Keep the
`scripts/` folder next to the binary, or pass `--script-path`. The archive's `INSTALL.md`
documents the flags, but its config step covers Claude Desktop and Cursor only: register the
server in the client you are running in, at user scope unless the user asks for the project
(SKILL.md, setup step 6).

```bash
# Linux
tar -xzf xsdb-mcp-server-<version>-linux-amd64.tar.gz -C <mcp-dir>/
<mcp-dir>/xsdb-mcp-server-<version>-linux-amd64/xsdb-mcp-server --help
```

```powershell
# Windows
Expand-Archive xsdb-mcp-server-<version>-windows-amd64.zip -DestinationPath $env:USERPROFILE\amd-mcp
& "$env:USERPROFILE\amd-mcp\xsdb-mcp-server-<version>-windows-amd64\xsdb-mcp-server.exe" --help
```

Entry (Linux, then Windows):

```json
"xsdb": {
  "command": "/abs/path/xsdb-mcp-server",
  "args": ["--xsdb-path", "/opt/Xilinx/2026.2/Vitis", "--working-dir", "/abs/path/ws"]
}
```

```json
"xsdb": {
  "command": "C:\\Users\\you\\amd-mcp\\xsdb-mcp-server-<version>-windows-amd64\\xsdb-mcp-server.exe",
  "args": ["--xsdb-path", "C:\\AMDDesignTools\\2026.2\\Vitis", "--working-dir", "C:\\path\\to\\ws"]
}
```

`--xsdb-path` is the **Vitis install root** (the folder containing `bin/xsdb` or
`bin\xsdb.bat`), not the launcher; strip a trailing `bin/xsdb`. Omit it only if `xsdb` is on the
client's `PATH`. `--port 0` (default) lets several instances run side by side. SSH tools are
off unless `env: { "XSDB_MCP_ENABLE_SSH": "1" }`; boardfarm `reserve_board` works without it.

**State check:** `xsdb_session_info` with `info=list`. Working = a session overview.
`lookup_xsdb_docs` works without hardware.
