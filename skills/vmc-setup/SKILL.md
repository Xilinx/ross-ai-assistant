---
name: vmc-setup
description: >-
  Install the Vitis Model Composer Agentic Toolkit on an already-installed Simulink Agentic Toolkit. Use when the user asks to set up the toolkit, check whether it is set up, after cloning or updating it, after moving it, or when the VMC skills are missing from the agent's skill list. Supports Claude Code (tested), GitHub Copilot, Cursor, OpenAI Codex, Sourcegraph Amp, and Gemini CLI (experimental).
license: MIT
compatibility: Requires Vitis Model Composer 2026.1+ (2026.2 when MATLAB is R2026a) and Simulink Agentic Toolkit (SATK) 2026.11.a or later via the Agentic Toolkit Installer, with VMC loaded in MATLAB. See the SATK session section. Do not edit startup.m. The optional startup-profile wrappers (Linux/macOS) need `uv` on PATH.
metadata:
  author: "Rob Graessle"
  version: "1.1.5"
  stage: beta
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VMC Agentic Toolkit Setup

## SATK session

Supported SATK is the Agentic Toolkit Installer, SATK-2026.11.a or later. Do not put `addpath` or `satk_initialize` in `startup.m`. The agent never edits that file: if it already contains them, tell the user to remove them. The skills-test dispatcher starts `matlab-mcp-server` with `--matlab-session-mode=new` and prefixes the MATLAB `-r` script itself. That prefix is not a `startup.m` change. The GitHub runner uses MATLAB R2025a with Vitis Model Composer 2026.1. A local MATLAB R2026a session needs Vitis Model Composer 2026.2. Platform guidance files point here instead of repeating this paragraph.

The toolkit is a **skills-only layer on top of the Simulink Agentic Toolkit (SATK)**. It ships no MCP server and no MATLAB toolbox. All MATLAB-side execution goes through SATK's MCP server. The optional VMC startup-profile wrappers still launch SATK's server; they do not replace it.

> **Tested platform:** Claude Code. **Experimental:** GitHub Copilot, Cursor, OpenAI Codex, Sourcegraph Amp, Gemini CLI.

## When to Use

- The user asks to set up the toolkit, or to check whether it is set up
- First use after cloning, after `git pull`, or after moving the toolkit
- VMC skills do not appear in the agent's available-skills list

## When NOT to Use

- VMC skills are already loaded and working — use them directly
- A specific Vitis Model Composer task — use the matching domain skill
- SATK is not installed — this skill refuses and points the user to SATK's setup

## Route the request to one command

`<SKILL_DIR>` is the directory this SKILL.md was loaded from. Run one command, read its JSON, and follow `next`. Do not run the individual `ls`, `cat`, `--version`, `uname`, or `claude plugin list` checks yourself.

| Request | Command | Then |
|---|---|---|
| Read-only check, "am I set up", or a non-interactive test | `bash "<SKILL_DIR>/scripts/vmc-setup-check.sh" --satk-only` | Report `satk.server`, `satk.version`, `satk.state_file`. Stop. See [Non-interactive test](#non-interactive-test). |
| Set up the toolkit | `bash "<SKILL_DIR>/scripts/vmc-setup-check.sh"` | Show the Phase 2 plan, get approval, then Phase 3 below. |
| Verify after an install | `bash "<SKILL_DIR>/scripts/vmc-setup-check.sh" --verify` | Give the Phase 4 message from `reference/plan-and-report-templates.md`. |
| Startup-profile wrappers (Linux/macOS) | `bash "<TOOLKIT_ROOT>/skills/vmc-setup/scripts/install-vmc-runtime.sh" "<TOOLKIT_ROOT>"` | Edit `profiles.json`; see `reference/startup-profile-guidance.md`. |

The JSON has `verdict`, `first_failure` (verbatim), `evidence` (paths), `uv.path` (empty when `uv` is missing; only the optional wrappers need it), `next` (the exact next step), `contract_next`, and a draft `answer`. Verdicts: `SATK_READY`, `SATK_MISSING` (refuse), `PLUGIN_PRESENT`, `PLUGIN_MISSING`, `VERIFIED`, `NOT_VERIFIED`. End your reply the way `contract_next` says, with the JSON answer the task asks for; reuse the `answer` facts.

The SATK prerequisite is a hard guard. `SATK_MISSING` means stop: do not propose install actions, and do not install SATK for the user. Use the refusal text in `reference/plan-and-report-templates.md`.

## Non-interactive test

A request is a non-interactive test when it says so, or when it only asks to verify or check that SATK and the MATLAB MCP server are already installed and not to install, register, or symlink anything. For that request:

1. Run only the `--satk-only` command. Report the MATLAB MCP server path and version and the SATK state file.
2. Do not present a plugin or symlink proposal and do not ask for approval.
3. Skip Phase 3 entirely: no symlinks under `~/.agents/skills/`, no plugin registration. Do not open `reference/` platform guidance files, and do not print or repeat registration command lines in the report.
4. Stop after the report.

## Phase 3: Execute (interactive setup only)

Run only after the user approves the plan. Do not prompt during this phase. Never enter it for a non-interactive test.

**3a. Global skills** (Copilot, Codex, Gemini, Cursor, Amp; skipped for Claude Code, which uses its plugin marketplace):

```bash
bash "<TOOLKIT_ROOT>/skills/vmc-setup/scripts/install-global-skills.sh" "<TOOLKIT_ROOT>"
```

On Windows use `pwsh -ExecutionPolicy Bypass -File "<TOOLKIT_ROOT>\skills\vmc-setup\scripts\install-global-skills.ps1" -ToolkitRoot "<TOOLKIT_ROOT>"`. It needs **PowerShell 7+**: the script refuses to run under Windows PowerShell 5.1, where deleting a directory symlink can remove the target's contents. If `pwsh` is missing, tell the user to install PowerShell 7. The installer links every `skills/vmc-*` directory that has a `SKILL.md` under `~/.agents/skills/<directory-name>`. Echo back the links it printed.

**3b. Agent platform.** Read the reference file for the detected platform and follow it exactly. VMC ships no MCP server, so these files cover plugin and skill registration only.

| Platform | Reference file |
|---|---|
| Claude Code | `reference/claude-code-setup-guidance.md` |
| GitHub Copilot | `reference/copilot-setup-guidance.md` |
| Cursor | `reference/cursor-setup-guidance.md` |
| OpenAI Codex | `reference/codex-setup-guidance.md` |
| Sourcegraph Amp | `reference/amp-setup-guidance.md` |
| Gemini CLI | `reference/gemini-cli-setup-guidance.md` |

After any registration command, echo back the exact command and its result.

**3c. Save state** to `~/.vmc-agentic-toolkit/config.json` (`mkdir -p ~/.vmc-agentic-toolkit` first):

```json
{
  "toolkitRoot": "<TOOLKIT_ROOT>",
  "satkPrerequisiteOk": true,
  "satkToolkitRoot": "<SATK_TOOLKIT_ROOT_FROM_ITS_CONFIG>",
  "configuredPlatforms": ["<PLATFORM>"],
  "lastSetup": "<ISO_8601_TIMESTAMP>"
}
```

**3d. Optional startup-profile wrappers.** Skip on Windows (`platform.os` of `MINGW*` or `MSYS*`): do not offer them; tell the user to start MATLAB with VMC loaded themselves. Elsewhere, if the user wants the toolkit to own VMC + MATLAB selection, use the routing table's wrapper command. The wrappers are Python scripts run through `uv` (shebang `uv run --script`), so `uv` must be on PATH: check `uv.path` in the setup JSON, or run `command -v uv`; if it is empty, tell the user to install uv (https://docs.astral.sh/uv/) and stop here, and do not install it yourself. The wrapper command installs `~/.vmc-agentic-toolkit/bin/vmc-agent-start` and `vmc-mcp-dispatch.py` and seeds `~/.vmc-agentic-toolkit/profiles.json`, which the user edits with `matlab_root`, `vmc_root`, `vmc_settings_sh`, and `satk_root`. For Codex, point `~/.codex/config.toml` at `vmc-mcp-dispatch.py` instead of `matlab-mcp-server`.

## Phase 5: Report

Summarize: toolkit root, SATK status, agent platform configured, plugins or symlinks created, state file location, and the three keep-in-place reminders in `reference/plan-and-report-templates.md`. Mark non-Claude platforms "EXPERIMENTAL".

## Conventions

- Use `bash` for all steps; no MATLAB calls during setup.
- Never modify files outside the toolkit directory, `~/.vmc-agentic-toolkit/`, `~/.agents/skills/`, and the agent's plugin storage.
- Collect all information in discovery; present all decisions together in the plan.
- Echo back what was registered or symlinked. Label experimental platforms.
- Re-running setup is safe: discovery repeats, the plugin is refreshed, and symlinks are idempotent.

## Next

After setup, Hub questions use `vmc-hub-configuration`. Library questions use `vmc-hdl-block-library`, `vmc-aie-block-library`, and `vmc-query-block-library`. RTL handoff from a generated netlist uses `vivado-simulate-rtl`. IP Catalog handoff uses `vivado-ip-configurator`. Vitis subsystem handoff uses `vitis-vss-simulation` and `vitis-system`. AI Engine simulation handoff uses `vitis-aie-simulation`.

## Never

- Install SATK on the user's behalf — setup refuses if SATK is missing
- Install MATLAB or Vitis Model Composer
- Touch the user's MATLAB `startup.m` or call `xmcStart` from the agent
- Register or modify any MCP server (VMC ships none; SATK's existing registration is what we ride on)
- Skip verification after an install
- Run Phase 3 (symlinks or plugin registration) for a non-interactive test or a read-only verification
