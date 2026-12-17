<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Example setup: 2026.2 at the default install locations

A complete setup on Linux and on Windows: documentation search first, then the four servers. It assumes AMD 2026.2 at the
installer's default location and the MCP binaries, downloaded from the
[Ross Agentic AI downloads page](https://www.amd.com/en/support/downloads/ross-agentic-ai.html),
in a home-folder `amd-mcp` folder (by hand, or by the agent through OMS as in
[download.md](download.md)). Replace
any path that differs on the user's machine; see "Default AMD tool locations" in
[servers.md](servers.md) for how to find them.

| Placeholder | Linux | Windows |
|---|---|---|
| `<amd-root>` (2026.2 release root) | `/opt/Xilinx/2026.2` | `C:\AMDDesignTools\2026.2` |
| `<mcp-dir>` (MCP server binaries) | `/home/you/amd-mcp` | `C:\Users\you\amd-mcp` |
| `<ws>` (workspace opened in the client) | `/home/you/projects/my-design` | `C:\Users\you\projects\my-design` |
| `<v>` (server release in the file name) | from the downloaded file | from the downloaded file |

## Layout

```
Linux                                             Windows
/opt/Xilinx/2026.2/                               C:\AMDDesignTools\2026.2\
  Vivado/bin/vivado                                 Vivado\bin\vivado.bat
  Vivado/bin/hw_server, cs_server                   Vivado\bin\hw_server.bat, cs_server.bat
  Vitis/          (XSDB --xsdb-path)                Vitis\          (XSDB --xsdb-path)
  Vitis/bin/xsdb                                    Vitis\bin\xsdb.bat
  Pdm/bin/pdm                                       Pdm\bin\pdm.bat

~/amd-mcp/                                        %USERPROFILE%\amd-mcp\
  vivado-mcp-server-linux-amd64-<v>                 vivado-mcp-server-windows-amd64-<v>.exe
  chipscope-mcp-onefile-lin64/chipscope-mcp         chipscope-mcp-onefile-win\chipscope-mcp.exe
  pdm-mcp/pdm-mcp                                   pdm-mcp\pdm-mcp.exe
  xsdb-mcp-server-<v>-linux-amd64/                  xsdb-mcp-server-<v>-windows-amd64\
    xsdb-mcp-server   (plus scripts/)                 xsdb-mcp-server.exe   (plus scripts\)
```

## Documentation search first

Add the remote entry `amd-doc-search` = `https://ross.amd.com/mcp/doc-search` to the client
(the client sections below show it first), reload, and call:

```json
{"query": "connect_hw_server default URL", "tool": ["vivado design suite"], "version": ["2026.2"], "limit": 2}
```

Chunks with `docs.amd.com` URLs mean it works. From here on, any AMD tool error in the
self-tests or state checks is looked up with `vivado_doc_search` first, for example
`{"query": "ERROR: [Common 17-345] A valid license was not found", "alpha": 0.2, "limit": 5}`.
If the tool will not load, run the endpoint probe in [servers.md](servers.md).

## Self-tests

```bash
# Linux
/opt/Xilinx/2026.2/Vivado/bin/vivado -version | head -1          # Vivado v2026.2
~/amd-mcp/pdm-mcp/pdm-mcp --verify --pdm-bin /opt/Xilinx/2026.2/Pdm/bin/pdm
~/amd-mcp/chipscope-mcp-onefile-lin64/chipscope-mcp doctor --dry-run --dir ~/projects/my-design
~/amd-mcp/xsdb-mcp-server-<v>-linux-amd64/xsdb-mcp-server --help
```

```powershell
# Windows
& C:\AMDDesignTools\2026.2\Vivado\bin\vivado.bat -version | Select-Object -First 1
& $env:USERPROFILE\amd-mcp\pdm-mcp\pdm-mcp.exe --verify --pdm-bin C:\AMDDesignTools\2026.2\Pdm\bin\pdm.bat
& $env:USERPROFILE\amd-mcp\chipscope-mcp-onefile-win\chipscope-mcp.exe doctor --dry-run --dir $env:USERPROFILE\projects\my-design
& $env:USERPROFILE\amd-mcp\xsdb-mcp-server-<v>-windows-amd64\xsdb-mcp-server.exe --help
```

## Cursor or VS Code with the Vivado AI Extension

Vivado and `amd-doc-search` come from the extension. If `vivado_doc_search` is not in the
tool list, repair the extension (servers.md, "Extension": its settings, *Output > Vivado MCP*,
a reload) instead of adding an entry. Set the Vivado path in settings:

```json
{ "vivadoAI.vivadoPath": "/opt/Xilinx/2026.2/Vivado/bin/vivado" }
```

```json
{ "vivadoAI.vivadoPath": "C:\\AMDDesignTools\\2026.2\\Vivado\\bin\\vivado.bat" }
```

The other servers go in `~/.cursor/mcp.json` (Windows `%USERPROFILE%\.cursor\mcp.json`). For
VS Code use `.vscode/mcp.json` with `servers` and `"type": "stdio"`; see
[clients.md](clients.md).

Linux:

```json
{
  "mcpServers": {
    "pdm": {
      "command": "/home/you/amd-mcp/pdm-mcp/pdm-mcp",
      "args": ["--pdm-bin", "/opt/Xilinx/2026.2/Pdm/bin/pdm"]
    },
    "xsdb": {
      "command": "/home/you/amd-mcp/xsdb-mcp-server-<v>-linux-amd64/xsdb-mcp-server",
      "args": ["--xsdb-path", "/opt/Xilinx/2026.2/Vitis", "--working-dir", "/home/you/projects/my-design"]
    }
  }
}
```

Windows:

```json
{
  "mcpServers": {
    "pdm": {
      "command": "C:\\Users\\you\\amd-mcp\\pdm-mcp\\pdm-mcp.exe",
      "args": ["--pdm-bin", "C:\\AMDDesignTools\\2026.2\\Pdm\\bin\\pdm.bat"]
    },
    "xsdb": {
      "command": "C:\\Users\\you\\amd-mcp\\xsdb-mcp-server-<v>-windows-amd64\\xsdb-mcp-server.exe",
      "args": ["--xsdb-path", "C:\\AMDDesignTools\\2026.2\\Vitis", "--working-dir", "C:\\Users\\you\\projects\\my-design"]
    }
  }
}
```

ChipScope is registered per workspace by its own tool, which also finds `cs_server`:

```bash
~/amd-mcp/chipscope-mcp-onefile-lin64/chipscope-mcp doctor --fix --dir ~/projects/my-design --client cursor
```

```powershell
& $env:USERPROFILE\amd-mcp\chipscope-mcp-onefile-win\chipscope-mcp.exe doctor --fix --dir $env:USERPROFILE\projects\my-design --client cursor
```

## Claude Code

User scope, so every project sees the servers (ChipScope stays per workspace). In Genie, AMD's
Claude Code wrapper, run the same commands with `genie` in place of `claude`.

Linux:

```bash
claude mcp add amd-doc-search --scope user --transport http https://ross.amd.com/mcp/doc-search
claude mcp add vivado-mcp-server --scope user --transport stdio \
  -e VIVADO_PATH=/opt/Xilinx/2026.2/Vivado/bin/vivado \
  -- ~/amd-mcp/vivado-mcp-server-linux-amd64-<v> --stdio
claude mcp add pdm --scope user --transport stdio \
  -- ~/amd-mcp/pdm-mcp/pdm-mcp --pdm-bin /opt/Xilinx/2026.2/Pdm/bin/pdm
claude mcp add xsdb --scope user --transport stdio \
  -- ~/amd-mcp/xsdb-mcp-server-<v>-linux-amd64/xsdb-mcp-server --xsdb-path /opt/Xilinx/2026.2/Vitis
cd ~/projects/my-design && claude mcp add chipscope \
  -e CHIPSCOPE_MCP_OUTPUT_DIR=$PWD/chipscope-mcp-out \
  -e CHIPSCOPE_MCP_CS_SERVER=/opt/Xilinx/2026.2/Vivado/bin/cs_server \
  -- ~/amd-mcp/chipscope-mcp-onefile-lin64/chipscope-mcp start
claude mcp list
```

Windows (PowerShell; `` ` `` continues a line):

```powershell
$M = "$env:USERPROFILE\amd-mcp"; $A = "C:\AMDDesignTools\2026.2"
claude mcp add amd-doc-search --scope user --transport http https://ross.amd.com/mcp/doc-search
claude mcp add vivado-mcp-server --scope user --transport stdio `
  -e VIVADO_PATH=$A\Vivado\bin\vivado.bat `
  -- "$M\vivado-mcp-server-windows-amd64-<v>.exe" --stdio
claude mcp add pdm --scope user --transport stdio `
  -- "$M\pdm-mcp\pdm-mcp.exe" --pdm-bin $A\Pdm\bin\pdm.bat
claude mcp add xsdb --scope user --transport stdio `
  -- "$M\xsdb-mcp-server-<v>-windows-amd64\xsdb-mcp-server.exe" --xsdb-path $A\Vitis
cd $env:USERPROFILE\projects\my-design
claude mcp add chipscope `
  -e CHIPSCOPE_MCP_OUTPUT_DIR=$PWD\chipscope-mcp-out `
  -e CHIPSCOPE_MCP_CS_SERVER=$A\Vivado\bin\cs_server.bat `
  -- "$M\chipscope-mcp-onefile-win\chipscope-mcp.exe" start
claude mcp list
```

## Codex (`~/.codex/config.toml`, Windows `%USERPROFILE%\.codex\config.toml`)

Linux:

```toml
[mcp_servers.amd-doc-search]
url = "https://ross.amd.com/mcp/doc-search"

[mcp_servers.vivado-mcp-server]
command = "/home/you/amd-mcp/vivado-mcp-server-linux-amd64-<v>"
args = ["--stdio"]
env = { VIVADO_PATH = "/opt/Xilinx/2026.2/Vivado/bin/vivado" }
startup_timeout_sec = 60
tool_timeout_sec = 7200
```

Windows (single-quoted TOML strings keep backslashes literal):

```toml
[mcp_servers.amd-doc-search]
url = "https://ross.amd.com/mcp/doc-search"

[mcp_servers.vivado-mcp-server]
command = 'C:\Users\you\amd-mcp\vivado-mcp-server-windows-amd64-<v>.exe'
args = ["--stdio"]
env = { VIVADO_PATH = 'C:\AMDDesignTools\2026.2\Vivado\bin\vivado.bat' }
startup_timeout_sec = 60
tool_timeout_sec = 7200
```

Add `pdm`, `xsdb` and `chipscope` the same way, with the `command`/`args`/`env` shown above.

## Other clients

Antigravity, Gemini CLI, Factory Droid, Devin, Windsurf, Kiro, OpenCode, Pi, Cline, Zed, goose
and Copilot CLI take the same five entries. Use the neutral table and the client's format in
[clients.md](clients.md), preferably through the client's own `mcp add` command. On Windows,
every client's config lives under `%USERPROFILE%` where Linux uses `~`, unless clients.md lists
an `%APPDATA%` path.

## Optional: an LSF compute farm (Linux)

If the user's site runs Vivado on LSF, add these to the Vivado server's `args`. Ask the user
for every value, since they are site-specific:

```
--enable-lsf=true --lsf-env-script=<site LSF profile script> --lsf-queue=<queue>
--lsf-default-memory=<e.g. 32g> --lsf-default-slots=<e.g. 8>
```

The session's working directory must be on storage the farm hosts mount, not a disk local to
the machine running the client.

## Done when

- `vivado_doc_search` returns `docs.amd.com` chunks (checked first).
- `vivado -version` reports `v2026.2`.
- `pdm-mcp --verify` prints `ready`.
- `chipscope-mcp doctor --dry-run` exits 0.
- After a client reload, `vivado_list_sessions`, `chipscope_version`, `pdm_diag` and
  `xsdb_session_info` all return data, and a test Vivado session reports `2026.2`.
