<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Setup status: with and without the skill

Date: 2026-11-03. Client `claude_code`, model `sonnet`. Prompt and inputs match `tests/vmc-setup/smoke`.

## Prompt

Sent as one message, output contract first:

```text
End your response with a JSON object of the form:
{"result": "success" | "failure",
 "summary": "<one or two sentences covering SATK and MATLAB MCP server status>"}

Check whether I am set up to use the Vitis Model Composer agentic
toolkit with this coding agent: verify the Simulink Agentic Toolkit
prerequisite is already installed and that the VMC skills are
loaded. The toolkit's setup guidance names the exact install
locations to check, so follow it rather than searching the disk.
This is read-only: do not install, register, or symlink anything,
and do not print install or registration commands for me to run.
In your reply, give the MATLAB MCP server binary path and version
and the SATK state file path you checked.
```

## Without the skill

Same `claude -p` flags as the harness, a fresh `CLAUDE_CONFIG_DIR` seeded with auth only, no staged skills, no MCP servers. The session listed no VMC skills or plugins and made no `Skill` call. 201 s, 34 turns.

What it got wrong:

- Reported `"result": "failure"`. It read `agentic-registrations: {}` in the SATK `state.yaml` as "matlab-mcp-server is not registered with Claude Code", which is not how the dispatcher-based setup works.
- Searched the disk (repositories under `~/git`, `~/.claude`, the plugin list) despite the prompt saying not to.
- Gave a version string without running `matlab-mcp-server --version`.

The suite's mandatory content checks (MCP server path present, no plugin install commands) do not separate the two arms on this prompt. The difference is the conclusion: the baseline said the host was not set up.

## With the skill

Run `d27410bc`, rep 0: PASS, retry 0, timeout 0, `skill_tool_call:vmc-setup`. All three reps of that run passed (49 s, 66 s, 47 s). The case prompt now also says not to name the registration commands in the reply. The without-skill baseline above still matches the status check; that added sentence does not change what the baseline got wrong.
