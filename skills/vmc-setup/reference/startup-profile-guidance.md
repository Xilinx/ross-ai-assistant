# Startup Profile Guidance

- [What it does](#what-it-does)
- [Runtime files](#runtime-files)
- [Environment overrides](#environment-overrides)
- [Profile format](#profile-format)
- [Launch flow](#launch-flow)
- [MCP flow](#mcp-flow)
- [Codex configuration](#codex-configuration)
- [Install](#install)

This optional workflow adds a VMC-owned startup layer on top of the Simulink Agentic Toolkit (SATK) without modifying the SATK repo.

> **Linux and macOS only.** The runtime wrappers are Python scripts run through `uv` (shebang `uv run --script`, so `uv` must be on PATH) that source `settings64.sh` in a POSIX shell; there is no Windows equivalent. Do not offer this workflow when platform detection reports `MINGW*`/`MSYS*`. On Windows, the user starts MATLAB with VMC loaded themselves. Skills installation itself is supported on Windows via the PowerShell installer.

## What it does

- Keeps the agent's MCP configuration stable.
- Lets you choose a named VMC + MATLAB combination when the agent session starts.
- Launches Vitis Model Composer from the shell using `settings64.sh`. The current supported SATK install is the Agentic Toolkit Installer, SATK-2026.11.a or later: `addpath` and `satk_initialize` are not required, and if `startup.m` has them, the user should remove them (the agent does not edit it). SATK-2026.10.a and the manual `setupAgenticToolkit("install")` path still need `satk_initialize` once per session.
- Uses a thin dispatcher to launch SATK's `matlab-mcp-server`, which starts the profile's Vitis Model Composer.

## Runtime files

The installer writes to `~/.vmc-agentic-toolkit/`:

```text
~/.vmc-agentic-toolkit/
  config.json
  profiles.json
  bin/
    vmc-agent-start
    vmc-mcp-dispatch.py
  logs/
    vmc-agent-start.log
```

## Environment overrides

| Variable | Default | Effect |
|---|---|---|
| `VMC_AGENTIC_TOOLKIT_HOME` | `~/.vmc-agentic-toolkit` | Relocates the runtime root shown above. Export it for **both** the install and every launch — the installer and the two runtime scripts read the same variable, so setting it for only one of them splits the install from the session that reads it. |
| `VMC_PROFILES_PATH` | `<runtime root>/profiles.json` | Points the MCP dispatcher at a specific profiles file. |
| `VMC_LAUNCH_WAIT` | `10` | Seconds `vmc-agent-start` watches the VMC launch for an early exit before starting the agent. Raise it on slow filesystems or slow license servers; lower it to shorten startup once the profile is known good. |

## Profile format

`profiles.json` is the source of truth. Each profile declares both the MATLAB and VMC installations explicitly:

```json
{
  "version": 1,
  "default_profile": "r2025b_vmc2026_1",
  "profiles": {
    "r2025b_vmc2026_1": {
      "description": "MATLAB R2025b with Vitis Model Composer 2026.1",
      "matlab_root": "/absolute/path/to/matlab/R2025b",
      "vmc_root": "/absolute/path/to/Model_Composer",
      "vmc_settings_sh": "/absolute/path/to/Model_Composer/settings64.sh",
      "satk_root": "/absolute/path/to/simulink-agentic-toolkit",
      "agent": {
        "preferred": "codex"
      }
    }
  }
}
```

## Launch flow

`vmc-agent-start --matlab <MATLAB_RELEASE> --vmc <VMC_VERSION>` does the shell-side work. Pass `--agent claude` or `--agent codex` to choose which agent starts after VMC launches.

1. Reads `~/.vmc-agentic-toolkit/profiles.json`
2. Validates `matlab_root`, `vmc_root`, `vmc_settings_sh`, and `satk_root`
3. Runs:

```bash
source <vmc_settings_sh>
model_composer -matlab <matlab_root>
```

4. Launches Claude Code or Codex with `SATK_PROFILE=<profile>`

The script does not require `startup.m` to call `satk_initialize`. For the Agentic Toolkit Installer (SATK-2026.11.a or later), if `startup.m` has `addpath(...)` or `satk_initialize`, ask the user to remove them; do not edit the file.

## MCP flow

`vmc-mcp-dispatch.py` does the MCP-side work:

1. Resolves the selected profile from `SATK_PROFILE` or `default_profile`
2. Reads `satk_root` and validates the selected profile
3. Launches the real SATK MCP server:

```bash
~/.MathWorks/AgenticToolkits/v1/bin/matlab-mcp-server \
  --matlab-session-mode=new \
  --matlab-root=<runtime>/matlab-root \
  --matlab-display-mode=nodesktop \
  --extension-file=<satk_root>/tools/tools.json
```

`<runtime>/matlab-root/bin/matlab` is a wrapper. It sources the profile's `settings64.sh` and execs `model_composer -matlab <matlab_root>`, which runs `xmcStart` and then the MCP server's connector script. The wrapper prefixes that `-r` script with `addpath(satk_root)` and `satk_initialize`. The session is Model Composer, not a plain MATLAB, and it is stopped when the MCP process exits.

## Codex configuration

Point Codex at the dispatcher instead of directly at `matlab-mcp-core-server`:

```toml
[mcp_servers.simulink]
command = "/home/you/.vmc-agentic-toolkit/bin/vmc-mcp-dispatch.py"
args = []
tool_timeout_sec = 600
```

For Claude Code, register the same dispatcher with Claude's native MCP settings:

```bash
claude mcp add-json vmc-agentic-toolkit '{"command":"/home/you/.vmc-agentic-toolkit/bin/vmc-mcp-dispatch.py","args":[]}' -s user
```

## Install

Install the runtime with the startup-profile command in the `SKILL.md` routing table (`install-vmc-runtime.sh`).

Then edit `~/.vmc-agentic-toolkit/profiles.json` and start a session with the explicit flag form:

```bash
~/.vmc-agentic-toolkit/bin/vmc-agent-start --matlab R2025b --vmc 2026.1
~/.vmc-agentic-toolkit/bin/vmc-agent-start --agent claude --matlab R2025b --vmc 2026.1
```

The full profile-name form remains available for compatibility:

```bash
~/.vmc-agentic-toolkit/bin/vmc-agent-start r2025b_vmc2026_1
```
