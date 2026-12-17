# OpenAI Codex Setup Guidance

**Status: Experimental — untested, provided as-is.**

VMC ships **no MCP server**, so baseline Codex setup is just making the skills discoverable in `~/.agents/skills/`. Codex's `plugin.json` only supports a single skills path; the global-skills symlinks deliver the rest.

An optional VMC-owned startup-profile workflow is also available. It keeps SATK's MCP server in place but inserts a VMC-owned dispatcher in front of it so a named VMC + MATLAB combination can be selected when the session starts.

## Phase 3b: Register skills

```bash
bash "<TOOLKIT_ROOT>/skills/vmc-setup/scripts/install-global-skills.sh" "<TOOLKIT_ROOT>"
```

The installer links every `skills/vmc-*` directory. Its closing line prints the count. To re-check later:

```bash
ls -l ~/.agents/skills/ | grep 'vmc-agentic-toolkit'   # expect one link per skills/vmc-* directory (5 at this commit; the installer's closing line prints the count)
```

That filter matches the toolkit directory name, so adjust it if the toolkit lives somewhere renamed. Do not filter on the SATK skill directory — that tree uses a similar layout and would be counted too.

If you also want the per-project plugin manifest discovery, the toolkit's `.codex-plugin/plugin.json` will pick up the `vitis-model-composer/` skills directory when the toolkit directory is opened in Codex.

## Verification

Restart Codex. Ask: "List the vitis-model-composer skills you have available." Every `skills/vmc-*` directory the installer linked should appear.

For an end-to-end test: with MATLAB running and VMC loaded, ask "Configure the Hub block to target VEK280." Codex should invoke `vmc-hub-configuration` and route the call through the SATK MCP server. `addpath` and `satk_initialize` are not required for the Agentic Toolkit Installer (SATK-2026.11.a or later); if `startup.m` has them, ask the user to remove them (do not edit the file).

## Optional startup-profile workflow

If the user wants Codex sessions to start from a named VMC + MATLAB profile, follow `startup-profile-guidance.md` (Install, Codex configuration, Launch flow; start with `--agent codex`).

## If Codex does not discover the skills

- Confirm the symlinks resolve (`readlink ~/.agents/skills/vmc-hub-configuration`).
- Confirm SATK works first.
- Check `~/.codex/config.toml` for any conflicting skill discovery paths.
