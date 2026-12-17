<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Setup plan, refusal, verification, and report templates

Read this file only for an interactive setup. A read-only or non-interactive check never needs it.

## Phase 2: setup plan

Present ALL discoveries and proposed actions in a **single message**. Fill the fields from the `vmc-setup-check.sh` JSON.

```
VMC Agentic Toolkit — Setup Plan
==================================

Platform:  Linux x86_64

Prerequisite: Simulink Agentic Toolkit (SATK)
  matlab-mcp-server:                     ~/.MathWorks/AgenticToolkits/v1/bin/matlab-mcp-server v0.16.0  ✓
  MCP Server Toolbox:                    ~/.MathWorks/AgenticToolkits/v1/mltbx/simulink-agentic-toolkit.mltbx  ✓
  SATK state:                             ~/.MathWorks/AgenticToolkits/v1/state.yaml  ✓
  satk_initialize:                        not required in startup.m for installer session-mode=auto (SATK-2026.11.a+). The skills-test dispatcher uses session-mode=new and prefixes the MATLAB -r script with addpath(satk_root) and satk_initialize.

Agent platform: Claude Code (detected)
  Status:       Tested

VMC plugin status:    not installed

Proposed actions:
  Plugin:       Register vitis-model-composer plugin via:
                  claude plugin marketplace add <TOOLKIT_ROOT>
                  claude plugin install vitis-model-composer@vmc-agentic-toolkit
                  claude plugin install toolkit@vmc-agentic-toolkit
  Global skills: not needed (Claude Code uses the plugin marketplace; skills are discovered there)

IMPORTANT — VMC environment is the user's responsibility:
  Before using VMC skills, the user's MATLAB session must have VMC loaded
  (xmcStart, AIE/HDL/HLS paths). Either start MATLAB the way you normally do
  for VMC work, or install the optional VMC startup-profile wrappers and
  launch via `~/.vmc-agentic-toolkit/bin/vmc-agent-start <profile>`.
  Do not add addpath or satk_initialize to startup.m. See the SATK session section.

Proceed with this plan?
```

### Decision points

| Decision | Default | How to override |
|---|---|---|
| Agent platform | Auto-detected | User says "use [platform]" |
| Plugin source path | Current toolkit repo | User provides path |

## If the SATK prerequisite check FAILED (`verdict` is `SATK_MISSING`)

Do not propose any install actions. Output:

```
VMC Agentic Toolkit — Setup REFUSED
=====================================

Missing prerequisite: Simulink Agentic Toolkit (SATK)
  Detected: matlab-mcp-server NOT FOUND at ~/.MathWorks/AgenticToolkits/v1/bin/
  Detected: SATK state NOT FOUND at ~/.MathWorks/AgenticToolkits/v1/state.yaml
  (also checked ~/.matlab/agentic-toolkits/ and ~/.local/bin/matlab-mcp-core-server — not found)

The VMC Agentic Toolkit is a skills-only layer that depends on SATK for the
MATLAB MCP server and the MATLAB MCP Server Toolbox. Install SATK with the
Agentic Toolkit Installer (SATK-2026.11.a or later). See the SATK session
section for startup.m.

Next step:
  git clone https://github.com/matlab/simulink-agentic-toolkit
  cd simulink-agentic-toolkit
  claude   # (or your agent CLI), then ask: "Set up the Simulink Agentic Toolkit"

Once SATK is set up and verified, re-run VMC setup.
```

Stop here. Do not proceed to Phase 3.

## Phase 4: what to tell the user after `--verify`

### Claude Code

The skills become discoverable in the **next** Claude Code session, because the available-skills system reminder is emitted on session start. Tell the user:

> The VMC plugin was just installed. Start a **new Claude Code session**, then ask: "List the vitis-model-composer skills you have available." Every skills/vmc-* directory the installer linked should be listed.
>
> To exercise an end-to-end pathway: with MATLAB open and VMC loaded, ask "What's the SelectHardware on the Hub block in `<a model with a Hub>`?" — the agent should invoke `vmc-hub-configuration` and return the device. Do not add `addpath` or `satk_initialize` to `startup.m`. See the SATK session section.

### Other platforms

Tell the user:

> Restart [platform name], then ask: "Configure the Hub block to target VEK280." If the agent picks up the `vmc-hub-configuration` skill and runs `vmchub_set_param` via the SATK MCP server, setup was successful.

### If verification fails

1. Confirm the plugin is registered (or the skill symlinks exist): re-run `vmc-setup-check.sh --verify`.
2. Confirm SATK is functioning — ask the agent "What version of MATLAB is running?" first. If SATK fails, VMC will too.
3. Confirm the user's MATLAB session has VMC loaded (try a `vmchub_*` call via SATK's `evaluate_matlab_code`); if `vmchub_set_param` is undefined, MATLAB was started without VMC.

## Phase 5: final report

Present a final summary:

- Toolkit root path
- SATK prerequisite status (passed)
- Agent platform configured
- Plugins / skill symlinks created
- State file location

**IMPORTANT — keep these in place for the toolkit to work:**

> 1. **SATK must remain installed.** Do not delete `~/.MathWorks/AgenticToolkits/v1/bin/matlab-mcp-server`, the toolboxes under `~/.MathWorks/AgenticToolkits/v1/mltbx/`, or `~/.MathWorks/AgenticToolkits/v1/state.yaml`. Older installs keep the same files under `~/.matlab/agentic-toolkits/` or `~/.simulink-agentic-toolkit/`. The VMC toolkit calls into SATK's MCP server for all MATLAB execution.
>
> 2. **Each MATLAB session needs VMC loaded.** Start MATLAB the way you normally do for VMC work (so `xmcStart` and AIE/HDL/HLS paths are active). Do not add `addpath` or `satk_initialize` to `startup.m`. See the SATK session section.
>
> 3. **Do not call `xmcStart` from the agent.** VMC environment setup is your responsibility, not the agent's. Agent-driven `xmcStart` calls can leave the session in a confused state.

**For Claude Code:** list installed plugins; next steps are starting a new session and listing the `vitis-model-composer:*` skills.

**For other platforms:** mark as "EXPERIMENTAL"; restart the agent and try a hub-configuration prompt; troubleshooting checks above.

## Re-run behavior

When setup is run again:
1. Re-run discovery — SATK status may have changed.
2. Re-confirm prerequisite — refuse if SATK is gone.
3. Re-register the plugin (no-op if already registered, refresh if the toolkit moved).
4. Re-create symlinks (idempotent — `ln -sfn` overwrites).
5. Update `~/.vmc-agentic-toolkit/config.json` with the new timestamp.

## Legacy SATK layout

If `~/.MathWorks/AgenticToolkits/v1/` is absent, `vmc-setup-check.sh` also checks the previous locations. A working older install satisfies the prerequisite:
- `~/.matlab/agentic-toolkits/bin/matlab-mcp-server` and `~/.matlab/agentic-toolkits/config.json` (`mcpToolboxPath` in that file)
- `~/.local/bin/matlab-mcp-core-server`, `~/.local/share/MATLABMCPCoreServerToolkit.mltbx`, and `~/.simulink-agentic-toolkit/config.json`
