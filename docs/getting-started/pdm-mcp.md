<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# PDM MCP Server

Estimate and analyse device power straight from your AI environment. PDM MCP brings agentic AI to AMD Power Design Manager (PDM): create a power estimate for a device, import a Vivado power report, sweep across settings, compare process corners, find the biggest contributors and save the results, just by asking your AI client.

> **Beta release.** The PDM MCP Server and its workflow skills are a Beta release, provided for evaluation and feedback. Review their results before you rely on them for design sign-off.

| Capability | What you can ask for |
|------------|----------------------|
| **Power estimates** | Create a project for a device, configure clocks, logic, memory and IP, and read total, static and dynamic power |
| **Import** | Import a Vivado power report (`.xpe` or `.pdmx`) and break power down by block. A `.pdmx` file is supported by Report Power from Vivado 2026.2 |
| **Compare** | Process corners, junction temperature and other settings, side by side |
| **Tune** | Find the largest contributors and what can be changed to reduce them |
| **Export** | `.pwr` power summaries, `.xdc` constraints, the power-design XML for the schematic checklist, saved projects (`.pdm`) and, on PDM 2026.2, a standalone `.py` script that recreates the project |
| **Sessions** | Keep a project loaded across questions, including across an editor restart |

One tool, `pdm_execute`, runs Python against PDM's own Python API in a session that stays alive between calls, so a project handle survives a whole conversation. Every figure comes from PDM's own calculation. The server runs as a local subprocess of your AI client over stdio, and sessions stay on your machine. Python you submit runs inside PDM with that process's privileges: the trust model of a scripting console, not a sandbox. The [Tool Reference](../reference/pdm-mcp-tools.md) lists all 11 tools.

## Prerequisites

- One supported AI client: **VS Code + GitHub Copilot**, **Cursor**, **Claude Code**, or any other MCP-compatible agentic AI IDE or CLI
- **PDM 2026.1 or PDM 2026.2**, installed and licensed. The server carries an API reference for each of these releases and serves the one that matches the PDM you point it at. On a release it is not qualified for, it says the reference may not match.
- Linux x86-64 or Windows x86-64

Nothing else is needed. The server is a single self-contained executable: no interpreter and no other files have to stay beside it.

## Download and Install

Download the package for your host from the [release notes](https://github.com/Xilinx/ross-ai-assistant/releases) for your version. The packages are also available from the [AMD Ross Agentic AI Assistant download page](https://www.amd.com/en/support/downloads/ross-agentic-ai.html).

| Package name | Platform |
|---|---|
| `pdm-mcp-server-windows-amd64-<version>.zip` | Windows |
| `pdm-mcp-server-linux-amd64-<version>.zip` | Linux |

Replace `<version>` in the commands below with the release you downloaded. Compare the package's SHA-256 with the checksum published next to the download:

=== "Windows"

    ```powershell
    Get-FileHash .\pdm-mcp-server-windows-amd64-<version>.zip -Algorithm SHA256
    ```

=== "Linux"

    ```bash
    sha256sum pdm-mcp-server-linux-amd64-<version>.zip
    ```

Each package holds the server executable, `README.md`, `INSTALL.md` (step-by-step setup, also written for an AI assistant to follow), `VERSION`, and an `examples/` folder with a configuration fragment for each client.

Your AI client launches the executable directly, so put it in a permanent folder, not a temporary download location, and do not move it later: the client's configuration stores its absolute path. Rename it to `pdm-mcp` (`pdm-mcp.exe` on Windows) as you move it; everything below uses that name, and it stays the same after an upgrade.

=== "Windows"

    ```powershell
    mkdir pdm-mcp-package
    tar -xf pdm-mcp-server-windows-amd64-<version>.zip -C pdm-mcp-package
    mkdir C:\pdm-mcp
    move pdm-mcp-package\pdm-mcp-server-windows-amd64-<version>.exe C:\pdm-mcp\pdm-mcp.exe
    cd C:\pdm-mcp
    ```

=== "Linux"

    ```bash
    unzip pdm-mcp-server-linux-amd64-<version>.zip -d pdm-mcp-package
    mkdir -p ~/pdm-mcp
    mv pdm-mcp-package/pdm-mcp-server-linux-amd64-<version> ~/pdm-mcp/pdm-mcp
    chmod +x ~/pdm-mcp/pdm-mcp
    cd ~/pdm-mcp
    ```

## Verify Before Connecting a Client

Run `--verify` with the path to your installation's `pdm` launcher. It checks the server and locates PDM, then exits:

=== "Windows"

    ```powershell
    .\pdm-mcp.exe --verify --pdm-bin C:\path\to\Pdm\bin\pdm.bat
    ```

=== "Linux"

    ```bash
    ./pdm-mcp --verify --pdm-bin /path/to/Pdm/bin/pdm
    ```

Success ends with `[pdm-mcp] ready`. Do this step first: an MCP client that cannot start a server usually reports only that it exited, which tells you nothing about why.

PDM is located from `--pdm-bin` (or the `PDM_MCP_PDM_BIN` variable) first, then `pdm` on `PATH`. Pass `--pdm-bin` in the client configuration as well: a client launched from a desktop menu does not inherit your terminal's `PATH`, which is the usual reason a server that verifies from a terminal fails inside an editor.

The MCP server entry name is `pdm`.

---

## VS Code & Cursor

`--install-config` writes the workspace configuration file in the current folder. Run it from the project folder you will open. If the file already exists, it writes nothing and prints the snippet to merge by hand; `--print-config` prints the snippet without writing anything.

### VS Code

=== "Windows"

    ```powershell
    cd C:\path\to\workspace
    C:\pdm-mcp\pdm-mcp.exe --install-config --client vscode --pdm-bin C:\path\to\Pdm\bin\pdm.bat
    ```

=== "Linux"

    ```bash
    cd /path/to/workspace
    ~/pdm-mcp/pdm-mcp --install-config --client vscode --pdm-bin /path/to/Pdm/bin/pdm
    ```

This writes `.vscode/mcp.json`:

```json
{
  "servers": {
    "pdm": {
      "type": "stdio",
      "command": "/home/you/pdm-mcp/pdm-mcp",
      "args": ["--pdm-bin", "/path/to/Pdm/bin/pdm"]
    }
  }
}
```

Run **Developer: Reload Window**, open the Copilot Chat view, choose **Agent** in the mode selector, and ask a power question.

### Cursor

=== "Windows"

    ```powershell
    cd C:\path\to\workspace
    C:\pdm-mcp\pdm-mcp.exe --install-config --client cursor --pdm-bin C:\path\to\Pdm\bin\pdm.bat
    ```

=== "Linux"

    ```bash
    cd /path/to/workspace
    ~/pdm-mcp/pdm-mcp --install-config --client cursor --pdm-bin /path/to/Pdm/bin/pdm
    ```

This writes `.cursor/mcp.json`. Note `mcpServers` (not `servers`): Cursor's configuration key differs from VS Code's.

```json
{
  "mcpServers": {
    "pdm": {
      "command": "/home/you/pdm-mcp/pdm-mcp",
      "args": ["--pdm-bin", "/path/to/Pdm/bin/pdm"]
    }
  }
}
```

Open the workspace in Cursor, then enable the `pdm` server from Cursor's MCP settings.

---

## Claude Code

To make the server available in every project, register it for your user with `claude mcp add`, using the **absolute path** to the executable. Don't use `~` in the path: Claude Code launches the command directly, not through a shell.

=== "Windows"

    ```powershell
    claude mcp add --scope user pdm -- C:\pdm-mcp\pdm-mcp.exe --pdm-bin C:\path\to\Pdm\bin\pdm.bat
    ```

=== "Linux"

    ```bash
    claude mcp add --scope user pdm -- /home/you/pdm-mcp/pdm-mcp --pdm-bin /path/to/Pdm/bin/pdm
    ```

To make it available in one project only, run `--install-config` from that project folder instead. It writes `.mcp.json` there, and also enables the `pdm` server and allows its tools in `.claude/settings.local.json`, so you are not prompted on every call:

```bash
cd /path/to/workspace
~/pdm-mcp/pdm-mcp --install-config --client claude --pdm-bin /path/to/Pdm/bin/pdm
```

Check the registration with `claude mcp list`, then start a new Claude Code session.

---

## Settings

The defaults are right for most installs. Set these in the `env` block of the client configuration (or with `-e NAME=value` for Claude Code) if you need to change them:

| Variable | Purpose | Default |
|---|---|---|
| `PDM_MCP_PDM_BIN` | Full path to the `pdm` executable, used when `--pdm-bin` is not given | — |
| `PDM_MCP_IDLE_TIMEOUT` | Seconds a session may sit unused before it stops. `0` disables the timeout | `3600` |
| `PDM_MCP_STARTUP_TIMEOUT` | Seconds to wait for a session to be ready | `180` |
| `PDM_MCP_CALL_TIMEOUT` | Default time limit, in seconds, for one call inside a session (Linux) | `120` |
| `PDM_MCP_DEBUG` | Adds full tracebacks to errors and resolved paths to `pdm_diag` | unset |

## Output Files

Nothing is written to your folders unless you ask. A project created without a path lives in a scratch folder that is deleted when the project closes, so save it if you want to keep it. After each export the server confirms that a non-empty file was written.

| You ask for | File written, at the absolute path you give |
|---|---|
| Save the project | `.pdm` project file |
| Power summary | `.pwr` text report |
| XDC constraints | `.xdc` with the thermal constraints and, optionally, the supply-rail lines |
| Power-design export | `.xml` data for the schematic checklist |
| Python script (PDM 2026.2) | `.py` standalone script that recreates the project |

Calls that write a file (saving a project, importing an `.xpe` or `.pdmx`, and the export calls) require an absolute path and refuse `..` segments, system directories, and your own credential and shell-startup files. Symbolic links are resolved first, so a link into a protected location is refused too. Only these calls are checked; nothing else is a sandbox.

The server keeps its own files under `~/.pdm-mcp-py` (`%USERPROFILE%\.pdm-mcp-py` on Windows), readable only by you: the session list, engine logs, and each session's history of the code it ran.

## Verify

Ask your AI client:

> Run pdm_diag and tell me the server version and session state.

A fresh install reports a session state of `not running`, with a note that no session of that name exists yet. That is normal: a session is created by the first `pdm_execute` or `pdm_start`. Then give it a first real job:

> Create a PDM project for xcvc1902-vsva2197-2MP-e-S, add a 300 MHz clock, put 50,000 LUTs and 50,000 registers at a 12.5% toggle rate on that clock, and tell me the total, static and dynamic power.

The first call can take 30–60 seconds while PDM starts. Later calls reuse the same session.

## Working Notes

- A session holds one project at a time. Creating or opening another replaces it. To work on two at once, for example the same design on two PDM releases, ask your assistant to start a second session.
- Sessions keep running after your editor closes, so a loaded project is still there when you come back. A session unused for an hour is shut down and its PDM process freed, and anything unsaved in it is lost. Save before you leave something part-finished, or set `PDM_MCP_IDLE_TIMEOUT` to `0`.
- To inspect or stop sessions outside a chat, use `pdm-mcp --list-sessions` and `pdm-mcp --stop-session -session-id ID`.

## Troubleshooting

| Issue | Solution |
|-------|----------|
| The server reports no PDM executable | Pass `--pdm-bin` with the full path to the `pdm` launcher, set `PDM_MCP_PDM_BIN`, or put `pdm` on your `PATH`. Naming the path in the client configuration is the most reliable option |
| `pdm_diag` says `not running` | No session with the name it reports on exists yet; the server is healthy. Check `sessions_running`, pass the `session_id` of a running session, or start one with the first `pdm_execute` |
| Tools fail immediately, or "session not ready" | Run `pdm_diag`; it needs no project. A session that cannot start reports the reason in `~/.pdm-mcp-py/engine_<session>.log` |
| Tools do not appear in the client | Check that the `pdm` server is registered and enabled in your client's MCP configuration, then restart or reload the client. Some clients list MCP tools only in agent or tool-use mode |
| Every call shows a permission prompt | Allow the `pdm` server's tools in the client's tool-approval settings. A project setup for Claude Code made with `--install-config` already allows them |
| Slow first call | PDM startup can take 30–60 s. Increase `PDM_MCP_STARTUP_TIMEOUT` on slow filesystems |
| A save or export path was rejected | Use an absolute path with no `..` segments, outside system directories and credential files |
| Something is still running after closing the editor | Expected: sessions are kept so a loaded project survives a restart. Ask your assistant to list sessions and stop the one you no longer need |
| Client cannot start `pdm` after moving the folder | The client's configuration stores the executable's absolute path. Run `--install-config` (or `claude mcp add`) again from the new location |
| Which build is installed? | Run `pdm-mcp --version`. It also lists the PDM releases this build carries an API reference for |

---
