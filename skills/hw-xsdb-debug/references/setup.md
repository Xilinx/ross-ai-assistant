<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Install and register the XSDB MCP server

This skill drives AMD Vitis XSDB through the `xsdb-mcp-server` (an MCP server that speaks over stdio). It needs
this guide only once per machine. Replace every `<...>` with your own value.

**Version pairing.** This skill expects `xsdb-mcp-server` **1.1.0 or later** and was validated with 1.1.0 against
Vitis 2026.1 XSDB. The version is in the archive name and in the server's MCP handshake
(`xsdb-mcp 1.1.0`); the XSDB it runs is shown by `xsdb_session_info` with `info=detail`
(`XSDB Version: 2026.1`).

## Prerequisites

| Need | Detail |
|---|---|
| Vitis 2026.1 | Its XSDB. `<vitis-install>` is the install root, the folder that contains `bin/xsdb` (`bin/xsdb.bat` on Windows). |
| A debug target | A `hw_server` that reaches your board (local or `TCP:<host>:3121`), **or** a QEMU model with a GDB remote (`-gdb tcp:<host>:<port>`). The server starts without either; they are needed from the verify step on. |
| An AI coding app | Claude Code or Cursor (any MCP client that launches stdio servers works). |
| A writable folder | `<install-dir>`, where you unpack the server. |

## Install

1. Download the release asset for your OS (and the checksums file) from <XSDB_MCP_SERVER_RELEASES_URL>:

   | OS | Asset |
   |---|---|
   | Linux x86-64 | `xsdb-mcp-server-<version>-linux-amd64.tar.gz` |
   | Windows x86-64 | `xsdb-mcp-server-<version>-windows-amd64.zip` |
   | macOS Intel / Apple silicon | `xsdb-mcp-server-<version>-darwin-amd64.tar.gz` / `-darwin-arm64.tar.gz` |

2. Check and unpack it (Linux shown; on Windows use `Get-FileHash -Algorithm SHA256` and `Expand-Archive`):

   ```bash
   sha256sum -c --ignore-missing checksums-<version>.sha256
   # xsdb-mcp-server-<version>-linux-amd64.tar.gz: OK
   mkdir -p <install-dir> && tar -xzf xsdb-mcp-server-<version>-linux-amd64.tar.gz -C <install-dir>
   ```

   The archive unpacks to one folder, `xsdb-mcp-server-<version>-<os>-<arch>/`, below. Call it `<server-dir>`:

   ```
   <server-dir>/xsdb-mcp-server        (xsdb-mcp-server.exe on Windows)
   <server-dir>/scripts/xsdb_socket_server.tcl   required
   <server-dir>/scripts/versal_helpers.tcl       optional
   <server-dir>/examples/  INSTALL.md
   ```

   **Keep the binary and `scripts/` together.** The server looks for `scripts/xsdb_socket_server.tcl` next to
   itself; if you move the binary alone, pass `--script-path <path>/xsdb_socket_server.tcl`. The binary has no other
   runtime dependency (no Go, no Python).

3. Smoke test (prints the options and exits):

   ```bash
   <server-dir>/xsdb-mcp-server --help
   ```

   Options you may need: `--xsdb-path <vitis-install>` (the Vitis **root**, not the launcher; optional if `xsdb`
   is on `PATH`), `--working-dir <dir>` (base for relative file paths in commands), `--script-path`, `--debug`
   (verbose log on stderr). Leave `--port` at its default, `0`, so several instances can run side by side.

## Register it in your AI coding app

The entry is the same everywhere: the binary, plus `--xsdb-path <vitis-install>`.

**Claude Code**

```bash
claude mcp add xsdb -- <server-dir>/xsdb-mcp-server --xsdb-path <vitis-install>
claude mcp list
# xsdb: <server-dir>/xsdb-mcp-server --xsdb-path <vitis-install> - ✔ Connected
```

This registers it for the current project and only for you. Add `--scope user` to make it available in every
project, or `--scope project` to write a shared `.mcp.json` (Claude Code asks you to approve a project server once,
on the first `claude` start; until then `claude mcp list` shows "Pending approval"). The same entry in a
`.mcp.json` file:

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

**Cursor.** Open Settings → MCP → Edit Config (the global `mcp.json`), or create `.cursor/mcp.json` in your
project, and add the same `mcpServers` block as above. Then fully quit and reopen Cursor.

On Windows write `command` as `<server-dir>\\xsdb-mcp-server.exe` (every backslash doubled in JSON), and do the same
in `--xsdb-path`. Add `"--working-dir", "<project-dir>"` to `args` if you want relative paths in your prompts to
resolve in your project folder. If you merge into an existing config, add the `xsdb` key and leave the other
servers untouched.

The default tool set the app now offers: `xsdb_execute`, `xsdb_session_info`, `xsdb_start`, `xsdb_stop`,
`xsdb_restart_session`, `lookup_xsdb_docs`, plus the board-reservation helpers `reserve_board`, `release_board` and
`list_reserved_boards` (this skill does not use those three). SSH tools stay off unless you set
`XSDB_MCP_ENABLE_SSH=1`.

## Verify

Ask the assistant to call `xsdb_execute` (each line below is one call; the output is what a working install prints).

**1. A board behind a hw_server**

```tcl
connect -url TCP:<host>:3121 -symbols     ;# or just `connect` for a board on this machine
# attempting to launch symbol_server
# [return value] tcfchan#0
targets
```

A ZCU102 after power-on, before any bring-up, lists its JTAG tree (ids and names differ per board and state;
`references/board-catalog.md` has the tree of each family):

```
  1  PS TAP
     2  PMU
     3  PL
  4  PSU
     5  RPU (Reset)
        6  Cortex-R5 #0
        7  Cortex-R5 #1
     8  APU
        9  Cortex-A53 #0
       10  Cortex-A53 #1
       ...
```

A VCK190 lists `1  Versal xcvc1902` with `RPU`, `APU` (Cortex-A72 #0, #1), `PPU`, `PMC` and `PL` below it. Seeing the
board's own device/processor names means the install works end to end. The cores may show `(Reset)`
until the bring-up in `SKILL.md` (Step 3) has run; that is expected.

**2. No board: a QEMU target over GDB remote**

```tcl
gdbremote connect <host>:<port>
# attempting to launch xrt_server
targets
```

```
  1  GdbClient (<host>:<port>)
     2  p1
        3  cortex-a53-arm-cpu apu-cpu[0] (Running)
        4  cortex-a53-arm-cpu apu-cpu[1] (Running)
        5  cortex-a53-arm-cpu apu-cpu[2] (Running)
        6  cortex-a53-arm-cpu apu-cpu[3] (Running)
```

QEMU halts its CPUs when a client connects, but XSDB may first show them as `Running`: select a core and sync the
state (`targets 3`, then `catch {stop}`, then `state` prints `Stopped: (Suspended)`). `references/qemu-target.md`
has the details. Use `gdbremote connect` for a GDB port; `connect -url` is only for a hw_server.

If both outputs look like the above, setup is done. Also useful: `xsdb_session_info` (`info=list`) shows the
session, `info=detail` the XSDB version (`XSDB Version: 2026.1`).

## Update and uninstall

- **Update:** download the new release, unpack it next to the old one, and change `<server-dir>` in the
  registration (`claude mcp remove xsdb`, then `claude mcp add ...` again; or edit the JSON); restart the app.
- **Uninstall:** `claude mcp remove xsdb` (or delete the `xsdb` key from the JSON), then delete `<server-dir>`.

## If it does not work

| Symptom | Cause | Fix |
|---|---|---|
| The `xsdb_*` tools are not listed, or `claude mcp list` shows `✘ Failed to connect` | The `command` path is wrong or the file is not executable, the JSON is malformed, or the app was not restarted | Check that `command` exists (`chmod +x` on Linux/macOS), validate the JSON, then fully quit and reopen the app. |
| The tools are listed, but a call returns `failed to start xsdb: xsdb not found at specified path: <path>/bin/xsdb/bin/xsdb` | `--xsdb-path` points at the launcher; the server appends `bin/xsdb` itself | Pass the Vitis root. Find it with `which xsdb` (`where xsdb`) and drop the trailing `bin/xsdb`. Note that `claude mcp list` still says Connected: it only checks that the server starts. |
| `failed to start xsdb: xsdb_socket_server.tcl not found` | The binary was moved away from `scripts/` | Put them back together, or pass `--script-path <dir>/xsdb_socket_server.tcl`. |
| `XSDB error: Connection refused` after `connect -url TCP:<host>:<port>` | No `hw_server` on that host and port, a wrong port, or a firewall | Start `hw_server` on the machine the board is attached to (`<vitis-install>/bin/hw_server`), check it listens on 3121, check the network path. |
| `connect -url TCP:<host>:<port>` never returns | The port is a GDB server (QEMU), not a hw_server | `xsdb_restart_session`, then `gdbremote connect <host>:<port>`. |
| `gdbremote connect` is refused right after a previous session | XSDB's helper still holds the old GDB connection | Wait about 10 s and retry. |
| `connect` works but `targets` prints nothing | The hw_server sees no device: board off, JTAG cable not seen, or a boot-mode setting that disables JTAG | Power-cycle, check the cable and the boot-mode switches, and try again. A board in use by someone else, or an unpowered one, looks the same. |
| `Invalid target. Use "connect" command ...` | No `connect` in this session yet (or the session was restarted) | Run `connect` or `gdbremote connect` first. |
| Several instances or boards in parallel | Each needs its own XSDB session | Use `xsdb_start` for another session; keep `--port` at 0. |

To see what the server does, add `--debug` to `args` (the log goes to the app's MCP log).
