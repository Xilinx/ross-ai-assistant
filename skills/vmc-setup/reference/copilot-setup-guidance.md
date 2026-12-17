# GitHub Copilot Setup Guidance

**Status: Experimental — untested, provided as-is.**

VMC ships **no MCP server**, so Copilot setup is just making the skills discoverable in `~/.agents/skills/` (or `~/.copilot/skills/` as a fallback). All MATLAB-side calls go through SATK's existing MCP server registration — that is Copilot's responsibility per SATK's setup, not this toolkit's.

## Phase 3b: Register skills

The global-skills helper script handles symlinking:

```bash
bash "<TOOLKIT_ROOT>/skills/vmc-setup/scripts/install-global-skills.sh" "<TOOLKIT_ROOT>"
```

This creates symlinks under `~/.agents/skills/` (or `~/.copilot/skills/` if the primary cannot be created). After running, verify:

```bash
ls -l ~/.agents/skills/ | grep 'vmc-agentic-toolkit'   # expect one link per skills/vmc-* directory (5 at this commit; the installer's closing line prints the count)
```

every skills/vmc-* directory should appear as symlinks back into the toolkit repo; the installer's closing line reports the count directly. The filter above matches the toolkit directory name, so adjust it if the toolkit lives somewhere renamed. Do not filter on the SATK skill directory — that tree uses a similar layout and would be counted too.

## Verification

Restart VS Code (or whatever Copilot host) and open a workspace. Ask Copilot: "List the vitis-model-composer skills you have available." Every `skills/vmc-*` skill, including the setup skill, should be discoverable.

For a real test: with MATLAB running and VMC loaded, ask "Configure the Hub block to target VEK280." Copilot should pick up `vmc-hub-configuration` and route the call through the SATK MCP server. `addpath` and `satk_initialize` are not required for the Agentic Toolkit Installer (SATK-2026.11.a or later); if `startup.m` has them, ask the user to remove them (do not edit the file).

## If Copilot does not discover the skills

- Confirm the symlinks resolve (`readlink ~/.agents/skills/vmc-hub-configuration`).
- Confirm SATK works first — VMC depends on it. Ask Copilot "What MATLAB version is running?" and confirm SATK responds.
- Check Copilot's skill discovery configuration in your VS Code settings; some installations require an explicit skill directory path.
