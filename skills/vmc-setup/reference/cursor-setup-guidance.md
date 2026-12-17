# Cursor Setup Guidance

**Status: Experimental — untested, provided as-is.**

VMC ships **no MCP server**. Cursor reads plugin manifests from `.cursor-plugin/plugin.json` in the toolkit root, which already lists both skill directories.

## Phase 3b: Register skills

Cursor discovers skills from `~/.agents/skills/`. The installer links each `skills/vmc-*` directory under that path.

If Cursor uses the global-skills directory as a fallback:

```bash
bash "<TOOLKIT_ROOT>/skills/vmc-setup/scripts/install-global-skills.sh" "<TOOLKIT_ROOT>"
```

## Verification

Restart Cursor. Ask: "List the vitis-model-composer skills you have available." every skills/vmc-* directory the installer linked should appear.

For an end-to-end test: with MATLAB running and VMC loaded, ask "Configure the Hub block to target VEK280." Cursor should invoke `vmc-hub-configuration` and route the call through the SATK MCP server. `addpath` and `satk_initialize` are not required for the Agentic Toolkit Installer (SATK-2026.11.a or later); if `startup.m` has them, ask the user to remove them (do not edit the file).

## If Cursor does not discover the skills

- Confirm SATK works first.
- Check Cursor's plugin/skill loading logs for errors.
- Try the global-skills symlink fallback above.
