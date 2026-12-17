<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Tool Reference

XSDB MCP exposes **6 tools**. Only `xsdb_execute` sends commands to XSDB; the rest manage sessions and look up
documentation. All tools run locally over stdio. You rarely call these
directly: the AI client selects the right tool for your request. For installation, see
[XSDB MCP Server](../getting-started/xsdb-mcp.md) in Getting Started.

## Run

| Tool | What it does |
|------|--------------|
| `xsdb_execute` | Run Tcl in XSDB: inline commands (`code`), a `.tcl` script on disk (`file`, sourced in the session), or a throwaway run in a fresh process (`isolated=true`, captures all `puts` output but keeps no state). Connecting to `hw_server` or a QEMU model, programming, downloading, breakpoints, memory and registers all go through this tool |

Options of `xsdb_execute`:

| Parameter | Meaning |
|-----------|---------|
| `code` / `file` | The Tcl to run: inline (one command or a multi-line script), or an absolute path to a `.tcl` file. Give one of them |
| `session_id` | Which session to use. Omit it for the default session, created on first use |
| `verbosity` | `digest` (default) keeps the start, the end and any error lines of very large output; `full` returns everything; `errors` returns only errors |
| `isolated`, `auto_flush` | Run in a fresh XSDB process; with `auto_flush`, flush after each `puts` |

## Sessions

Each session is a separate XSDB process with its own `hw_server` connection, target selection and breakpoints.
A default session is created on the first command; you need more only to debug several boards at the same time.

| Tool | What it does |
|------|--------------|
| `xsdb_session_info` | Read-only session state: `info=list` (default) for one line per session, `info=detail` for full details including the XSDB version, `info=history` for recent commands (`limit`, default 25) |
| `xsdb_start` | Start an additional session, optionally with its own `working_dir` or Vitis install (`xsdb_path`), and return its id |
| `xsdb_stop` | Detach from a session; the XSDB process keeps its connection, target selection and breakpoints for later use. Set `terminate=true` to exit it and discard that state |
| `xsdb_restart_session` | Start a fresh interpreter when a session is stuck or its `hw_server` connection is stale. You need to reconnect afterwards |

## Reference

| Tool | What it does |
|------|--------------|
| `lookup_xsdb_docs` | Search the built-in XSDB command reference (`query`, for example "mrd memory read options"), offline |

The server also provides two documents as MCP resources, which clients that support resources can read:
`guidelines://xsdb-debug` (debug workflow best practices) and `guidelines://xsdb-versal` (Versal PDI loading,
PLM debug and processor bring-up).

## Example

The [qemu-first-debug](../../examples/hw-xsdb-debug/qemu-first-debug/README.md) example needs no board: it loads a
program on a QEMU ZCU102, stops at `main`, reads memory and registers, takes a backtrace and finds a data abort.

## Workflow skills

The tools above are general-purpose: a single `xsdb_execute` call runs anything XSDB can do. The skill below builds
on them; your AI client should prefer it over raw tool calls. Install the skills as described in
[Quick Start](../../README.md#quick-start), and connect the XSDB MCP Server first.

| Skill | Description |
|-------|-------------|
| `hw-xsdb-debug` | Debug bare-metal programs over JTAG or on a QEMU model: bring up a core (FSBL, boot PDI, bitstream), download, break, step, and inspect registers, memory and call stacks |

Worked examples are in the [examples](../../examples/README.md) folder.

<p class="sphinxhide" align="center"><sub>Copyright © 2026 Advanced Micro Devices, Inc</sub></p>
<p class="sphinxhide" align="center"><sup><a href="https://www.amd.com/en/corporate/copyright">Terms and Conditions</a></sup></p>
