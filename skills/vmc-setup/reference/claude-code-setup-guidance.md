# Claude Code Setup Guidance

**Status: Tested**

This reference file contains Claude Code-specific instructions for Phase 3b of the VMC setup skill.

Do not use this file for a non-interactive test or a read-only verification. Those requests only check that SATK and the MATLAB MCP server are already installed. Phase 3b below is for an interactive setup.

## Overview

Claude Code uses a plugin marketplace. The VMC Agentic Toolkit ships two plugins:

- `vitis-model-composer` — the domain skills (`vmc-hub-configuration`, `vmc-aie-block-library`, `vmc-hdl-block-library`, `vmc-query-block-library`)
- `toolkit` — the setup skill (`vmc-setup`)

VMC ships **no MCP server** — it rides on the SATK MCP server already registered by SATK's setup. There is no `claude mcp add-json` step.

For users who install the optional VMC startup-profile runtime, Claude Code can also register a separate `vmc-agentic-toolkit` MCP entry that points at the VMC dispatcher. This leaves any existing SATK `simulink` MCP entry untouched.

## Prerequisite

SATK must be installed and its MCP server registered. The setup skill's Phase 1 verifies this; do not reach this reference file unless the SATK prerequisite check passed.

## Phase 3b: Register the VMC plugin

### Step 1: Add the marketplace

```bash
claude plugin marketplace add "<TOOLKIT_ROOT>"
```

`<TOOLKIT_ROOT>` is the absolute path to the `vmc-agentic-toolkit` repo (typically `~/git/vmc-agentic-toolkit`). If the marketplace is already registered, this is a no-op.

### Step 2: Install both plugins

```bash
claude plugin install vitis-model-composer@vmc-agentic-toolkit
claude plugin install toolkit@vmc-agentic-toolkit
```

Claude's native prompt will ask the user to choose scope for each plugin. Do NOT implement your own scope selection — let Claude Code handle it.

### Step 3: Verify plugin installation

```bash
claude plugin list 2>&1
```

Confirm that `vitis-model-composer@vmc-agentic-toolkit` and `toolkit@vmc-agentic-toolkit` appear.

## If Plugin Commands Fail

If `claude` CLI commands fail (e.g., older Claude Code without plugin support):

1. Report the error clearly.
2. Skip plugin installation — skills can be invoked by reading `SKILL.md` files directly from the repo.
3. There is no MCP server step to fall back on; VMC is skills-only.

## Verification

Follow SKILL.md Phase 4. It names `vmc-hub-configuration` and the skills in this drop.

If skills don't appear in the new session, force a refresh:

```bash
claude plugin uninstall vitis-model-composer@vmc-agentic-toolkit
claude plugin uninstall toolkit@vmc-agentic-toolkit
claude plugin install   vitis-model-composer@vmc-agentic-toolkit
claude plugin install   toolkit@vmc-agentic-toolkit
```

## Optional startup-profile MCP registration

If the user is using `~/.vmc-agentic-toolkit/bin/vmc-agent-start`, register a separate Claude MCP server:

```bash
claude mcp add-json vmc-agentic-toolkit '{"command":"/home/you/.vmc-agentic-toolkit/bin/vmc-mcp-dispatch.py","args":[]}' -s user
```

This keeps Claude's existing SATK MCP configuration intact. Start a session with:

```bash
~/.vmc-agentic-toolkit/bin/vmc-agent-start --agent claude --matlab R2025b --vmc 2026.1
```

`vmc-agent-start` will export `SATK_PROFILE` before launching Claude Code, and the registered `vmc-agentic-toolkit` MCP entry will launch the dispatcher against that selected profile.
