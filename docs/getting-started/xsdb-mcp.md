<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# XSDB MCP Server

Debug bare-metal programs on live hardware straight from your AI environment. The XSDB MCP Server exposes AMD Vitis **XSDB** (the Xilinx System Debugger) to your AI client, so the assistant can connect to `hw_server`, select JTAG targets, program a bitstream or PDI, download ELFs, set breakpoints, read and write memory and registers, and inspect Versal boot state.

| Capability | What you can ask for |
|------------|----------------------|
| **Connect** | Connect to a local or remote `hw_server`, or to a QEMU model over GDB remote, and list the JTAG targets |
| **Program** | Program an FPGA bitstream or a Versal PDI, and download an ELF to a processor |
| **Run control** | Set breakpoints, run, stop, and step a core |
| **Inspect** | Read and write memory and registers, and inspect Versal boot state |
| **Sessions** | Keep several XSDB sessions open, for example one per board |

The [`hw-xsdb-debug`](../../skills/hw-xsdb-debug/) and [`hw-boot-config-debug`](../../skills/hw-boot-config-debug/) skills use this server. The server runs as a local subprocess of your AI client over stdio. Tcl you submit runs inside XSDB with that process's privileges.

## Prerequisites

- One supported AI client: **VS Code + GitHub Copilot**, **Cursor**, **Claude Code**, or any other MCP-compatible agentic AI IDE or CLI
- **AMD Vitis** with XSDB installed. Vitis **2026.1** is the tested version; 2024.1 or later is recommended. Note the install root, the folder that contains `bin/xsdb` (`bin\xsdb.bat` on Windows):
    - Linux: `/tools/Xilinx/Vitis/<release>`
    - Windows: `C:\Xilinx\Vitis\<release>`
- A debug target, needed from the [Verify](#verify) step on: a `hw_server` that reaches your board (local or `TCP:<host>:3121`), or a QEMU model with a GDB remote
- Linux x86-64 or Windows x86-64

Nothing else is needed. The server binary has no runtime dependencies: no Go, Python, or other libraries.

## Download and Install

Download the package for your host from the [release notes](https://github.com/Xilinx/ross-ai-assistant/releases) for your version. The packages are also available from the [AMD Ross Agentic AI Assistant download page](https://www.amd.com/en/support/downloads/ross-agentic-ai.html).

| Package name | Platform |
|---|---|
| `xsdb-mcp-server-<version>-linux-amd64.tar.gz` | Linux x86-64 |
| `xsdb-mcp-server-<version>-windows-amd64.zip` | Windows x86-64 |

Each package unpacks to one folder, `xsdb-mcp-server-<version>-<platform>/`:

```
xsdb-mcp-server-<version>-<platform>/
├── xsdb-mcp-server(.exe)        # the server binary
├── scripts/
│   ├── xsdb_socket_server.tcl   # required: the Tcl bridge the server runs inside XSDB
│   └── versal_helpers.tcl       # optional Versal helper procedures
├── examples/                    # sample client configurations
└── INSTALL.md                   # step-by-step setup, also written for an AI assistant to follow
```

Your AI client launches the binary directly, so unpack it in a permanent folder, not a temporary download location: the client's configuration stores its absolute path. **Keep the binary and `scripts/` together.** The server looks for `scripts/xsdb_socket_server.tcl` next to itself; if you move the binary alone, pass `--script-path`.

=== "Windows"

    ```powershell
    Expand-Archive xsdb-mcp-server-<version>-windows-amd64.zip -DestinationPath C:\Tools\
    ```

=== "Linux"

    ```bash
    mkdir -p ~/tools
    tar -xzf xsdb-mcp-server-<version>-linux-amd64.tar.gz -C ~/tools/
    chmod +x ~/tools/xsdb-mcp-server-<version>-linux-amd64/xsdb-mcp-server
    ```

Below, `<server-dir>` is the unpacked folder, and `<vitis-install>` is the Vitis install root. Check that the binary runs; it prints its options and exits:

```bash
<server-dir>/xsdb-mcp-server --help
```

The MCP server entry name is `xsdb`.

---

## Client Configuration

Every client takes the same entry: the binary, plus `--xsdb-path <vitis-install>`. Pass the Vitis **root**, not the `xsdb` launcher: the server appends `bin/xsdb` itself. If you cannot find it, run `which xsdb` (`where xsdb` on Windows) and drop the trailing `bin/xsdb`.

Add `"--working-dir", "<project-dir>"` to `args` if you want relative `.elf`, `.bit`, `.pdi`, and `.tcl` paths in your prompts to resolve in your project folder. If you merge into an existing configuration, add the `xsdb` key and leave the other servers untouched.

### VS Code

Add the server to `.vscode/mcp.json` in your workspace:

```json
{
  "servers": {
    "xsdb": {
      "type": "stdio",
      "command": "<server-dir>/xsdb-mcp-server",
      "args": ["--xsdb-path", "<vitis-install>"]
    }
  }
}
```

Run **Developer: Reload Window**, open the Copilot Chat view, and choose **Agent** in the mode selector.

### Cursor

Open **Settings → MCP → Edit Config** (the global `~/.cursor/mcp.json`), or create `.cursor/mcp.json` in your project. Note `mcpServers` (not `servers`): Cursor's configuration key differs from VS Code's.

```json
{
  "mcpServers": {
    "xsdb": {
      "command": "<server-dir>/xsdb-mcp-server",
      "args": ["--xsdb-path", "<vitis-install>"]
    }
  }
}
```

On Windows, double every backslash in JSON:

```json
{
  "mcpServers": {
    "xsdb": {
      "command": "C:\\Tools\\xsdb-mcp-server-<version>-windows-amd64\\xsdb-mcp-server.exe",
      "args": ["--xsdb-path", "C:\\Xilinx\\Vitis\\2026.1"]
    }
  }
}
```

Fully quit and reopen Cursor, then enable the `xsdb` server from Cursor's MCP settings.

### Claude Code

Register the server with `claude mcp add`, using the **absolute path** to the binary. Don't use `~` in the path: Claude Code launches the command directly, not through a shell.

```bash
claude mcp add --scope user xsdb -- <server-dir>/xsdb-mcp-server --xsdb-path <vitis-install>
claude mcp list
# xsdb: <server-dir>/xsdb-mcp-server --xsdb-path <vitis-install> - ✔ Connected
```

`--scope user` makes the server available in every project. Use `--scope project` instead to write a shared `.mcp.json` in the current project, with the same `mcpServers` block as Cursor. Start a new Claude Code session afterwards.

---

## Options

| Flag | Purpose | Default |
|------|---------|---------|
| `--xsdb-path` | Vitis install root, the folder that contains `bin/xsdb`. Do not include the launcher | Found from `PATH` |
| `--working-dir` | Base folder for relative file paths in commands | Current folder |
| `--port` | TCP port of the internal XSDB socket. Leave it at `0` so the operating system picks a free port; that is required to run several instances side by side | `0` |
| `--script-path` | Path to `scripts/xsdb_socket_server.tcl` | Searched next to the binary and in the working folder |
| `--debug` | Verbose log on stderr, shown in the client's MCP server log | Off |

## Tools

| Tool | Purpose |
|------|---------|
| `xsdb_execute` | Run Tcl in XSDB: inline commands, a `.tcl` file, or a throwaway isolated process |
| `xsdb_session_info` | Read-only session state: overview, details including the XSDB version, or recent commands |
| `xsdb_start` | Start another XSDB session, for example to debug a second board in parallel |
| `xsdb_stop` | Detach from a session, or terminate it |
| `xsdb_restart_session` | Start a fresh interpreter when a session is stuck |
| `lookup_xsdb_docs` | Search the built-in XSDB command reference offline |
| `reserve_board`, `release_board`, `list_reserved_boards` | Board farm reservation helpers |

Each tool's parameters are in the [Tool Reference](../reference/xsdb-mcp-tools.md).

The SSH tools (`ssh_connect`, `ssh_execute`, `ssh_interactive`, `ssh_disconnect`, `ssh_list_sessions`) are off by default. To turn them on, set `XSDB_MCP_ENABLE_SSH` to `1` in the `env` block of the client configuration:

```json
"env": { "XSDB_MCP_ENABLE_SSH": "1" }
```

## Verify

Ask your AI client to call `xsdb_execute` with these commands:

> Use xsdb_execute to run `connect` then `targets` and show me the JTAG targets.

For a remote `hw_server`, use `connect -url TCP:<host>:3121`. A working install lists the board's JTAG tree, for example `1  Versal xcvc1902` with `RPU`, `APU`, `PPU`, `PMC`, and `PL` below it on a VCK190. Cores may show `(Reset)` until the board has been brought up; that is expected.

With no board, connect to a QEMU model instead: `gdbremote connect <host>:<port>`, then `targets`. Use `gdbremote connect` for a GDB port; `connect -url` is only for a `hw_server`.

You can also ask for `xsdb_session_info` with `info=detail` to confirm that the session is live and see the XSDB version.

## Setting Up With an AI Assistant

The `INSTALL.md` in each package is written so you can hand it to your AI assistant together with the package and let it do the setup. If you do, check that it:

- Detects the operating system and picks the matching package, unpack command, and configuration file
- Detects the XSDB path or asks you for it, rather than guessing
- Merges an `xsdb` key into the existing configuration without overwriting other servers
- Leaves SSH off unless you ask for it
- Tells you to restart the client, then runs the [Verify](#verify) step

## Troubleshooting

| Issue | Solution |
|-------|----------|
| The `xsdb_*` tools do not appear, or `claude mcp list` shows `✘ Failed to connect` | Check that the `command` path exists and is executable (`chmod +x` on Linux), validate the JSON, then fully quit and reopen the client |
| `xsdb not found at specified path: <path>/bin/xsdb/bin/xsdb` | `--xsdb-path` points at the launcher. Pass the Vitis root: run `which xsdb` (`where xsdb`) and drop the trailing `bin/xsdb`. `claude mcp list` still says Connected in this case, because it only checks that the server starts |
| `xsdb_socket_server.tcl not found` | The binary was moved away from `scripts/`. Put them back together, or pass `--script-path` |
| Windows path errors | Double every backslash in JSON (`C:\\Xilinx\\...`) |
| `Connection refused` after `connect -url TCP:<host>:<port>` | Start `hw_server` on the machine the board is attached to, check that it listens on port 3121, and check the network path and firewall |
| `connect -url` never returns | The port is a GDB server (QEMU), not a `hw_server`. Run `xsdb_restart_session`, then `gdbremote connect <host>:<port>` |
| `connect` works but `targets` prints nothing | The `hw_server` sees no device. Check the board power, the JTAG cable, and the boot-mode switches |
| Several instances collide | Leave `--port` at `0` so each instance gets its own free port, and use `xsdb_start` for another session |
| Anything else | Add `"--debug"` to `args`; the log appears in the client's MCP server log |

For the full skill-side setup, including the expected `targets` output for each board family and a QEMU target, see the [`hw-xsdb-debug` setup reference](../../skills/hw-xsdb-debug/references/setup.md).

---
