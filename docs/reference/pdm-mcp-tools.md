<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Tool Reference

PDM MCP exposes **11 tools**. Only `pdm_execute` reaches PDM; the rest keep
sessions and context in order. All tools run locally over stdio. You rarely
call these directly: the AI client selects the right tool for your request.
For installation, see [PDM MCP Server](../getting-started/pdm-mcp.md) in
Getting Started.

## Run

| Tool | What it does |
|------|--------------|
| `pdm_execute` | Run Python against PDM's own API in a session that stays alive between calls. This is where all the actual work happens |

## Reference & help

| Tool | What it does |
|------|--------------|
| `pdm_api_reference` | The whole PDM Python API in one call, for the release of the PDM you use, so the assistant does not have to discover it piece by piece |
| `pdm_help` | PDM methodology and API guidance, answered locally |

## Sessions

| Tool | What it does |
|------|--------------|
| `pdm_start` | Start an additional session. Each session is a separate PDM process and can run a different `pdm` executable |
| `pdm_stop` | Stop a session and release its PDM process. Anything unsaved in it is lost |
| `pdm_list_sessions` | List the sessions currently running: which `pdm` executable each uses and its version, how long it has been up and idle |
| `pdm_diag` | Report server health and the state of one named session, with the list of running sessions, without disturbing PDM |

## History & notes

| Tool | What it does |
|------|--------------|
| `pdm_history` | Show earlier `pdm_execute` calls for a session, with their results. Survives a restart |
| `pdm_todos` | Keep a task list for multi-step work |
| `pdm_feedback` | Record notes about a task, on this machine only |
| `pdm_client_info` | Report which MCP client is connected |

## Example

The [first-steps](../../examples/pdm-mcp/first-steps/README.md) example
walks through a first session with these tools: a power estimate from a part
number, a Vivado power report import, and a search for what to change to
lower the total.

## Workflow skills

The tools above are general-purpose: a single `pdm_execute` call configures
or reads anything PDM exposes. Two guided workflows build on them for
end-to-end tasks; your AI client should prefer the matching skill over raw
tool calls. They are part of the Ross skills: install the skills as a
plugin or individually, as described in [Quick Start](../../README.md#quick-start),
and connect the PDM MCP Server first.

| Skill | Description |
|-------|-------------|
| `pdm-estimate-power` | Build a power and thermal budget from a part number or a specification, and check it against a stated budget |
| `pdm-what-if-analysis` | Turn a Vivado Report Power `.xpe` or `.pdmx` export of a routed design, or a saved PDM model, into a what-if analysis |

Worked examples for both skills are in the
[examples](../../examples/README.md) folder.

<p class="sphinxhide" align="center"><sub>Copyright © 2026 Advanced Micro Devices, Inc</sub></p>
<p class="sphinxhide" align="center"><sup><a href="https://www.amd.com/en/corporate/copyright">Terms and Conditions</a></sup></p>
