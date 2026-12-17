# Sourcegraph Amp Setup Guidance

**Status: Experimental — untested, provided as-is.**

VMC ships **no MCP server**. Amp's setup is making skills discoverable through whichever skill discovery mechanism the user's Amp installation uses.

## Phase 3b: Register skills

Try the global-skills helper first:

```bash
bash "<TOOLKIT_ROOT>/skills/vmc-setup/scripts/install-global-skills.sh" "<TOOLKIT_ROOT>"
```

If Amp uses a different skill discovery path, point it at `~/.agents/skills/` after the installer has linked the `skills/vmc-*` directories.

## Verification

Restart Amp. Ask: "List the vitis-model-composer skills you have available." every skills/vmc-* directory the installer linked should appear.

For an end-to-end test: with MATLAB running and VMC loaded, ask "Configure the Hub block to target VEK280." Amp should invoke `vmc-hub-configuration` and route the call through the SATK MCP server. `addpath` and `satk_initialize` are not required for the Agentic Toolkit Installer (SATK-2026.11.a or later); if `startup.m` has them, ask the user to remove them (do not edit the file).
