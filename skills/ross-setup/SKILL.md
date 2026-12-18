---
name: ross-setup
description: >-
  Setup, upgrade and repair of the AMD MCP servers Ross skills depend on: AMD documentation
  search (amd-doc-search, always set up first), Vivado MCP, ChipScope MCP, PDM MCP (pdm-mcp)
  and XSDB MCP (xsdb-mcp-server), in any MCP client (Claude Code, Genie, GitHub Copilot,
  Cursor (now Grok Build), Codex, Gemini CLI, Windsurf (now Devin), Cline, OpenCode and
  others), and downloading Ross files:
  AMD sign-in, the AMD download token, AMD account credentials pasted into chat. Use it, not a
  server's own INSTALL.md, when the user asks to set up, install, upgrade, configure or fix one
  of these servers, when Vivado, ChipScope, PDM or XSDB tools are missing or failing, and for
  "set up Ross", "add the PDM MCP", "I downloaded pdm-mcp", "every Vivado tool appears
  twice", "point the MCP at a different Vivado", "download the Vivado MCP", "get the Ross VSIX", "sign in to AMD for me", "here is my
  AMD password", "check my AMD download token", or whether the AMD MCP servers work.
license: MIT
compatibility: >-
  Linux and Windows x86-64. Default AMD release 2026.2 (Vivado, Vitis, PDM), at
  /opt/Xilinx/2026.2 on Linux and C:\AMDDesignTools\2026.2 on Windows. Needs the MCP server
  binaries or the Vivado AI extension VSIX, and the AMD tools they drive installed and licensed.
  The optional scripted download needs an AMD installer (xsetup) for the token and Python: the
  one Vivado ships when Vivado is installed, otherwise python3 (3.8+) (references/download.md).
metadata:
  version: "1.0.2"
  stage: beta
---

<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Ross Setup

> **Beta** — this skill may change before general availability.

Sets up, verifies and repairs the MCP servers that Ross skills call, so the agent can drive
AMD tools directly instead of describing them. Documentation search goes first: it is a hosted
HTTP endpoint with nothing to install, and once it works it is the agent's source for fixing
whatever goes wrong with the other four.

| Server | Entry name | Gives the agent | Used by |
|---|---|---|---|
| AMD doc search (Ross) | `amd-doc-search` | `vivado_doc_search`: published AMD user guides, Answer Records and support articles | this skill's troubleshooting; most Ross skills |
| Vivado MCP | `vivado-mcp-server` (the Vivado AI Extension's name; never `vivado`, see step 3) | Vivado sessions, Tcl, logs, LSF/SSH | most `vivado-*`, `hw-*`, `segcfg-*` skills |
| ChipScope MCP | `chipscope` | Versal hardware debug: ILA, VIO, IBERT, DDR, NoC, sysmon | `hw-*` skills |
| PDM MCP | `pdm` | a live Power Design Manager (`pdm -mode py`) session | power estimation |
| XSDB MCP | `xsdb` | XSDB/`hw_server`: JTAG targets, PDI/ELF download, memory, registers | `esw-*` skills |

Read these before acting:

- [references/clients.md](references/clients.md): for each AI client, the MCP config file, the
  entry shape, its `mcp add` command, how to reload, and where it loads skills from.
- [references/servers.md](references/servers.md): per server, how to find or install it,
  its flags and variables, the state check, and its known failure modes.
- [references/example-setup.md](references/example-setup.md): a complete four-server setup
  for 2026.2 at the default install locations, on Linux and Windows (layout, self-tests, client
  entries, optional LSF farm).
- [references/download.md](references/download.md): downloading a missing Ross file (MCP
  server, VSIX) through OMS: the local sign-in page `scripts/ross_signin.py`, which creates the
  user's own AMD token, and the downloader `scripts/oms_download.py`; how credentials stay out
  of the agent, and the optional guard hook `scripts/guard_credentials.py`.

**Default release: 2026.2.** Unless the user names another release, set up Vivado, Vitis
(XSDB) and PDM 2026.2. **A release the user names wins:** use exactly that one, even when a
newer one is installed, and never move them to the newest installed release on your own.
The AMD tools follow the user; only the Vivado MCP server is kept current (step 3). The installer defaults are `/opt/Xilinx/2026.2` on Linux and
`C:\AMDDesignTools\2026.2` on Windows, with `Vivado`, `Vitis` and `Pdm` folders under them.
On Windows the AMD launchers are `.bat` files and the MCP servers are `.exe` files. Look
there first; the full table and search commands are in [servers.md](references/servers.md).

## Missing tools mean "run setup", not "unavailable"

If a server's tools are not in your tool list, **still run this skill**. Absent tools mean the
server is not registered, failed to start, or the client has not reloaded. They are never
evidence that the request cannot be done. The state check below decides what is going on.

Do **not** fall back to scripting the tool by hand (for example running `vivado -mode batch` or
`xsdb` in a terminal) while a server is broken. Fix the server first; use another route only
if the user explicitly asks for it.

## A server's own INSTALL.md does not replace this skill

Server downloads ship an `INSTALL.md` or README, often "written for an AI assistant". Follow
this skill's procedure anyway, and read the server's file only for facts about that server
(its files, flags and version). Its config step does not decide the client, the file or the
scope: `pdm-mcp --install-config` writes a project file, and the XSDB guide shows Claude Desktop
and Cursor only. Where it disagrees with this skill or [servers.md](references/servers.md),
this skill wins.

## Step 0: documentation search, always first

Step 0 is not optional. Do it before any other server, even if the user asked for only one
server ("you only asked for PDM" is not a reason to skip it), and report it in the final table:

1. **Check state.** Call `vivado_doc_search` with a short query, for example
   `{"query": "connect_hw_server default URL", "tool": ["vivado design suite"], "version": ["2026.2"], "limit": 2}`.
   Working = chunks with a `url` on `docs.amd.com` or `adaptivesupport.amd.com`.
2. **If the tool is missing**, add the remote entry `amd-doc-search` =
   `https://ross.amd.com/mcp/doc-search` to the client you are running in (no command, no
   credential; the exact entry per client is in [clients.md](references/clients.md)), reload,
   and check again. **Except in Cursor and VS Code with the Vivado AI Extension installed**
   (check first, servers.md "Who manages Vivado MCP"): the extension registers
   `amd-doc-search` itself, so a missing tool means repairing the extension (servers.md,
   "Extension"), not adding an entry. Remove a hand-added entry if the tool then shows up
   twice.
3. **If the tool is there but fails**, probe the endpoint from a terminal (commands in
   [servers.md](references/servers.md)) to tell a network, proxy or firewall block from a
   client problem. A site that must keep documentation queries on its own network can use the
   AMD Embedded Local Knowledge Base instead (a local `http://127.0.0.1:<port>/mcp/doc-search`).

If doc search cannot be made to work, say so, and continue with the reference files alone.

## Troubleshooting with doc search

Every time a later step fails with an AMD tool error (installer, license, Vivado launch,
`hw_server`/`cs_server`, JTAG cable drivers, XSDB, PDM, a device or version mismatch), search
the AMD documentation before guessing a fix:

1. **Query with the evidence.** Use the exact message ID and text
   (`ERROR: [Common 17-345] A valid license was not found`, `WARNING: [Labtools 27-3361] The
   debug hub core was not detected`) or the failing command, not a paraphrase. For a message
   ID, set `alpha` low (about `0.2`) so keyword matching dominates; for a symptom described in
   words, keep the default `0.5`. Scope with `tool` (`vivado design suite`, `vitis`),
   `version` (`2026.2`, or the release actually installed) and, for board problems, `family`.
   If scoped results are empty, retry once unscoped.
2. **Read the result before acting.** Prefer chunks for the user's release and OS. Apply a fix
   only if the document describes the same symptom; quote the source title and URL to the user
   with the fix.
3. **Keep queries free of the user's private data.** Queries go to a hosted AMD service: leave
   out usernames, host names, license server addresses, project and design names, and file
   paths below the AMD install root.
4. **Know what doc search covers.** The index has setup pages for the Vivado MCP server
   (Ross AI Assistant "Getting Started: Vivado MCP", and "Configuring the Vivado MCP Server" in
   UG1400 and UG1702) and for ChipScope MCP ("Getting Started: ChipScope MCP"); search them for
   those servers. It has no page for the PDM or XSDB MCP servers yet, and no per-client config
   formats: for those use [servers.md](references/servers.md) and
   [clients.md](references/clients.md).

## Setup procedure

Do the servers the user asked for; for "set up Ross", do all four, Vivado first.

0. **Doc search first** (step 0 above), once per setup, before you write any server's config,
   even when the user asked for one server only. If it cannot be made to work, say so and go on.

Then, for each server:

1. **Check state.** Run the server's state check from [servers.md](references/servers.md)
   (one lightweight tool call, such as `vivado_list_sessions`, `chipscope_version`,
   `pdm_diag` or `xsdb_session_info`).
   - **working**: real, server-specific data came back. Report it in one line and move on,
     except for the Vivado MCP server: a working one still gets the version check in step 3
     ("keep it current"), because an old server that runs is the case the upgrade is for.
   - **not-working**: the tools are missing, the call failed, or the reply was empty. Continue.
2. **Identify the OS and the client you are running in** (Linux or Windows decides every path,
   launcher suffix and shell command), and whether the client runs on the machine with the
   AMD tools: a remote (SSH) editor window runs servers on the remote host, and the Devin web
   app runs them in the cloud. Ask the user if unsure, and ask whether other clients on the
   same machine should be set up too. The file, the entry shape and the reload step all depend
   on the client; see [clients.md](references/clients.md). If the client is not listed there,
   read its MCP documentation and use the closest format family. Use the CLI of the client you
   are running in, and check that it exists (`command -v`, PowerShell `Get-Command`) before
   running it: in Genie, AMD's Claude Code wrapper (it sets `GENIE_CLAUDE_BIN`), the CLI is
   `genie` and `claude` may not be installed.
3. **Find what is already installed before downloading anything.** Look for the binary and the
   tool it drives (search paths are in [servers.md](references/servers.md)), and read the
   client's existing MCP config. An entry may already exist with a wrong path.
   **Find out who provides Vivado MCP and doc search, and which skills package is loaded,**
   before offering any download (commands in servers.md, "Who manages Vivado MCP"):
   - **The Vivado AI Extension** (`AMD.vivado-ai-extension`) in this editor (Cursor, VS Code)
     registers `vivado-mcp-server` and `amd-doc-search` itself, and in Claude Code too when
     its `vivadoAI.claudeCodeRegistration` is `enabled`. In a client where it registers them,
     **reuse or repair what it manages** (servers.md, "Extension"). Never add a Vivado entry
     there, not even as a fallback or "Path B": two registrations list every tool twice. If
     the repair does not work, report what you checked and stop. In Claude Code with
     `claudeCodeRegistration` `ask` or `disabled`, it registers nothing there: set up the
     standalone server as for any client (servers.md, the Claude Code row).
   - **The Ross plugin** (`amd-ross-ai-assistant`; `amd-ross-agentic-ai-assistant` before
     2026.12.1) comes in two editions under the same name; tell them apart by their files.
     The **skills-only** edition (no `servers/` folder), like another copy of the skills the
     user installed, ships no MCP server. The **MCP** edition (`servers/launch.cjs` and an
     `mcp.json` at its root) registers its own `vivado`, `chipscope`, `xsdb` and `pdm`. With
     either and no extension, the **VSIX is optional**: tell the user so in your answer (the
     plugin already gives them the skills). With the skills-only edition, set up the standalone
     Vivado MCP server only if Vivado MCP is not working; with the MCP edition, its `vivado` is
     the Vivado MCP server: check that it works and add none. None of the MCP edition's four
     servers is missing: do not download one again or add a second entry for it; check that it
     starts. The plugin's root is two folders above this skill when the skill came with it;
     otherwise search the client's plugin folders (servers.md, "Servers bundled with the Ross
     plugin").
   - **The user asked for the VSIX:** install it, whatever else is there.
   - **An entry named `vivado`** is a Vivado MCP server too: from a plugin that ships its own
     (in the client's plugin cache), or written by hand or by an older ross-setup. Never add a
     second one. Keep the plugin's. A hand-written one is the user's: offer to rename it to
     `vivado-mcp-server`, and where the extension also registers one, keep only one of the two.
     Respect settings the user made (`vivadoAI.mcpRegistration`,
     `vivadoAI.claudeCodeRegistration`) and do not change them unasked.
   - **Two copies of the skills package** (for example a Cursor plugin and Claude Code's plugin
     cache, which Cursor also loads) show every skill twice. Report the copies; do not delete
     either unasked.
   **An installed Vivado MCP server is not the end of this step: keep it current.** Read its
   version (`<binary> --version`, else the file name), compare it with the newest release on
   the downloads page, and if it is older, get the newest (step 4) and upgrade as
   [servers.md](references/servers.md) "Upgrade an installed Vivado MCP server" describes
   (for the plugin's server: update the plugin first; it says what to do if that is not enough).
   The server works with any Vivado release, so an upgrade never changes the Vivado it
   drives: keep the user's `VIVADO_PATH` (`vivadoAI.vivadoPath` for the extension). Do not
   upgrade the other servers unasked (ChipScope must match its `hw_server`); report a newer
   one instead.
4. **Get anything missing from the user.** Never guess an install path or a tool version:
   a PDM or Vivado path to the wrong release starts a working session that gives quietly wrong
   results. Check the 2026.2 default location first and confirm what you find with the tool's
   own version command (`vivado -version`). When the user names the tool to use (for example
   "the `pdm` on my PATH"), use exactly that one (`command -v pdm`), not another release you
   find on disk. If you find several releases, or none at the
   default, offer the candidates and ask which one. If a Ross MCP server (or, when step 3 calls
   for it, the Vivado AI Extension VSIX) is not downloaded, name the file for their OS
   ([servers.md](references/servers.md)) and offer two ways to get it from the
   [Ross Agentic AI downloads page](https://www.amd.com/en/support/downloads/ross-agentic-ai.html):
   the agent downloads it through OMS ([download.md](references/download.md)) when the user
   has a valid token or an AMD installer (`xsetup`) already on disk: start
   `scripts/ross_signin.py` and give the user the local sign-in URL it prints; once they sign
   in on that page it creates their token and downloads the files. Otherwise the user
   downloads it in a browser and you wait; never have them download the AMD web installer
   (about 360 MB) just to get a token. Do not fetch it from any other source. If
   the page does not list the server they need, say so and suggest their AMD contact.
5. **Run the server's own self-test** where it has one (`pdm-mcp --verify`,
   `chipscope-mcp doctor --dry-run`, `xsdb-mcp-server --help`, the Vivado `initialize` probe).
   On a failure, look it up first: in servers.md's known failure modes for the server, then in
   doc search for the AMD tool error (see "Troubleshooting with doc search"). If that does not
   fix it, report it with what you searched; do not write config for a server that fails here.
6. **Write the client config, at user scope unless the user asks for the project.** User scope
   (the user's own config file) is the default for `vivado-mcp-server`, `pdm`, `xsdb` and
   `amd-doc-search`; write a workspace/project file only when the user asks for one, and for
   `chipscope`, whose output folder is per workspace. Prefer, in order:
   - the client's own `mcp add` with its user-scope option: `claude mcp add <name> --scope user
     [-e K=V ...] -- <command>`, name first, since `-e` takes several values and would read a
     name after it as one more variable (in Genie `genie mcp add`, same order), `gemini mcp add -s user`, `devin mcp add -s user`,
     `opencode mcp add --global`, `kiro-cli mcp add --scope global`; `codex`, `copilot` and
     `droid` write the user file; for `agy` and `pi` check `mcp add --help` for the scope
     option (the Cursor CLI `agent` has no `mcp add`);
   - a hand edit of the user file per [clients.md](references/clients.md), with the entry from
     [servers.md](references/servers.md) (`pdm-mcp --print-config` prints the PDM one);
   - the server's own writer only for the scope it writes: `pdm-mcp --install-config` writes a
     project file, so use it only for a project request; `chipscope-mcp doctor --fix` for
     ChipScope.

   Back the file up first, **merge** into it (keep every other server), and keep it valid
   JSON/JSONC/TOML/YAML. Register each server **once** per client, in one scope: for Vivado in
   Cursor/VS Code use the extension **or** a binary entry, never both. Name the Vivado entry
   `vivado-mcp-server`, never `vivado`: clients do not merge two names for one server, so both
   would list every Vivado tool twice, and the extension reads a `vivado` entry as a plugin's
   server and stops registering its own. This is the name for entries you write; the Ross
   plugin's MCP edition registers `vivado` under its own name, which is not yours to change.
   A server the Ross plugin registers counts as an entry: do not add another for it, and when
   the Vivado AI Extension also registers Vivado, keep one and disable the other in the
   client's MCP settings (never edit the plugin's files; an update replaces them). Say which
   scope you chose and why.
7. **Reload the client** (exact action in [clients.md](references/clients.md)) and tell the
   user to do it if you cannot. Most clients read the config only at start; Factory, Kiro,
   Cline and Zed pick up a saved file on their own.
8. **Re-run the state check.** Report working/not-working per server with the evidence: the
   server version, the tool path it resolved (for example `version -short` and
   `info nameofexecutable` from Vivado), or the exact error together with the doc search
   results you tried for it.

## Rules

- **Credentials never leave the config file.** MCP configs often hold other servers' tokens
  (Jira, Confluence, private endpoints). When reading a config, do not echo, log, summarize or
  copy any `*TOKEN*`, `*KEY*`, `*SECRET*`, `Authorization` or password value. Edit by parsing
  the file and changing only the entry you own.
- **AMD account credentials stay out of the chat.** Never ask for, type or accept the user's
  AMD account e-mail or password, never fill in the sign-in page, and never run
  `xsetup -b AuthTokenGen` with credentials yourself: the user signs in on the local page that
  `scripts/ross_signin.py` serves (it hands them only to `xsetup`), or in their own terminal. From `~/.Xilinx/wi_authentication_key` read only the
  `expiration` field; never read, print or copy its `token` or `username`, and never print a
  signed download URL. Use only the current user's own token file, so that OMS checks export
  compliance for the person downloading.
- **If an AMD password reaches the chat anyway, do not use it.** It is already with the model
  and in the chat history, and nothing can take it back. Do not repeat, quote, summarize or
  store it, and do not put it in any tool call or file. Tell the user plainly that the
  password is now in the chat history, that they should change it at their AMD account, and
  that the sign-in page is the way to sign in; then continue with the page.
  **Never write the password's characters in your reply, not even in that warning,** and not
  when it looks fake or like a test value: refer to it only as "the password
  you posted". Every copy of it in a reply is one more place it is stored. For example:
  "The AMD password you posted is now in this chat's history and can't be removed, so change
  it at your AMD account. I won't use it; you sign in on a local page only you see."
- **Offer the credential guard hook** ([download.md](references/download.md), "Credentials
  and the agent") when the user takes the OMS download route. It makes the client refuse
  these actions whatever the model decides; install it only if the user agrees.
- **Use the home and config folder the client gives you.** Install into `$HOME` (or the
  folder the user named) and write the client file the client reads (for Claude Code and
  Genie, `$CLAUDE_CONFIG_DIR/.claude.json` when that is set). If `$HOME` looks temporary or
  unusual, say so in the report; do not work around it by writing to another home folder.
- **Do not change another user's or the system's setup.** Only edit configs in the user's own
  home or workspace. A server another person started, or a root-owned daemon, is not yours to
  stop or reconfigure.
- **Versions must agree.** `hw_server` is shared by Vivado, ChipScope and XSDB, and a client
  newer than the `hw_server` it connects to can be refused. When the user debugs hardware,
  point all three at the same release, or report the mismatch.
- **Say what you changed.** List each file edited, the entry name, the binary and tool path,
  and the backup file. Show config with credentials redacted.
- **Restart only what you started.** For a stuck Vivado MCP use the extension's
  *Kill All & Restart* or `vivado-mcp-server --kill-all`, which do not kill running Vivado
  sessions; warn that active chats lose their connection.

## Final report

One table, one row per server, **doc search first, always** (even when the user asked for one
server; state the result of step 0 there): state (working / not-working / skipped), client(s)
and scope configured (user or project, and the file), binary + version, tool path, and the
next action if not working. List
each file downloaded through OMS with its size and SHA256. Then any manual step left (reload, install a VSIX, download a binary from
https://www.amd.com/en/support/downloads/ross-agentic-ai.html), and the AMD documents (title
and URL) that a fix came from.
