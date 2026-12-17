# Gemini CLI Setup Guidance

**Status: Experimental — untested, provided as-is.**

VMC ships **no MCP server**. Gemini reads `gemini-extension.json` at the toolkit root for metadata and discovers skills from `~/.agents/skills/`.

## Phase 3b: Register skills

```bash
bash "<TOOLKIT_ROOT>/skills/vmc-setup/scripts/install-global-skills.sh" "<TOOLKIT_ROOT>"
```

This creates symlinks under `~/.agents/skills/` for every `skills/vmc-*` skill (one link per directory, setup skill included).

## Verification

Restart Gemini CLI. Ask: "List the vitis-model-composer skills you have available." every skills/vmc-* directory the installer linked should appear.

For an end-to-end test: with MATLAB running and VMC loaded, ask "Configure the Hub block to target VEK280." Gemini should invoke `vmc-hub-configuration` and route the call through the SATK MCP server. `addpath` and `satk_initialize` are not required for the Agentic Toolkit Installer (SATK-2026.11.a or later); if `startup.m` has them, ask the user to remove them (do not edit the file).

## If Gemini does not discover the skills

- Confirm the symlinks resolve.
- Confirm SATK works first.
- Check `~/.gemini/settings.json` for any conflicting skill discovery paths.
