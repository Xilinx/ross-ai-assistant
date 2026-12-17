<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Downloading Ross files through OMS

The files on the
[Ross Agentic AI downloads page](https://www.amd.com/en/support/downloads/ross-agentic-ai.html)
(the Vivado MCP server, ChipScope MCP, the Vivado AI Extension VSIX, the embedding models) are
served by AMD's order management system (OMS) after the user signs in with their AMD account.
The bundled [scripts/oms_download.py](../scripts/oms_download.py) fetches them from the same
backend, with the user's own sign-in token, so the agent can put a missing file in `<mcp-dir>`
itself. Offer it in setup step 4 when the user already has a valid token or an AMD installer
(`xsetup`) on disk; otherwise, if the user prefers, or any step below fails, they download from
the page in a browser instead. No other source is allowed.

A new token needs `xsetup`. An AMD release from 2025.1 on already has it, so signing in costs no
download. Without one, getting `xsetup` means the AMD Unified web installer (about 360 MB, and
about 750 MB once extracted), more than all the Ross files together and behind the same AMD
sign-in, so never ask the user to fetch it only for a token; send them to the page instead.

```
agent: oms_download.py --links-only ── exit 0 (token valid) ──► oms_download.py --out <mcp-dir>
              │ exit 1 (no or expired token)
              ▼
agent: xsetup already on disk? ── no ──► user downloads from the Ross page in a browser
              │ yes
              ▼
Linux/macOS: ross_signin.py (background) ──► prints http://127.0.0.1:<port>/<secret>/
Windows:     user runs xsetup.bat -b AuthTokenGen in their own terminal, then step 4
              │ agent gives the URL to the user
              ▼
user signs in on that page ──► xsetup -b AuthTokenGen ──► ~/.Xilinx/wi_authentication_key (7 days)
              ▼
ross_signin.py runs oms_download.py ──► files + size, MD5, SHA256 (on the page and on stdout)
```

Both scripts use only the Python standard library (Python 3.8+) and hard-code no user, path or
secret. `oms_download.py` never prints the token or the signed part of a download URL, and labels
its requests `SFDDownloadScript`, so OMS can tell it apart from the installer.
`ross_signin.py` is the sign-in page: it hands the user's credentials only to `xsetup` and never
shows them to the agent.

### Which Python (`<python>` below)

**If Vivado is installed, use the Python it ships** (3.13.0 in 2026.1 and 2026.2), so the scripts
run on the interpreter AMD tested with the tools rather than whatever `python3` the host has.
Find it from the Vivado launcher found in setup step 3, `<install_dir>/<release>/Vivado/bin/vivado`:

- **Linux:** `<install_dir>/<release>/tps/lnx64/python-<ver>/bin/python3`. It does not start on its
  own (`libpython3.13.so.1.0: cannot open shared object file`): Vivado's own loader puts its
  `lib` folder on `LD_LIBRARY_PATH`, so do the same, and add `-I` so a `PYTHONPATH` or
  `PYTHONHOME` left by `settings64.sh` or the user's shell cannot change what it imports:

  ```bash
  py=$(ls -d "<install_dir>/<release>"/tps/lnx64/python-3*/ | tail -1)
  # <python> is then:
  env LD_LIBRARY_PATH="${py}lib" "${py}bin/python3" -I
  ```

- **Windows:** `<install_dir>\<release>\tps\win64\python-<ver>\python.exe -I` (its DLLs sit next
  to it, so nothing else is needed).

**Without Vivado,** `<python>` is `python3` (Linux, macOS) or `py -3` (Windows), Python 3.8 or
later. Say in the report which one you used.

Checked on 2026.2 (Linux): with Vivado's Python the whole ross-setup test suite passes, the
sign-in page works in Chrome, the credential hook gives the same verdicts (about 30 ms a call),
and `xsetup`, which inherits that `LD_LIBRARY_PATH` from the sign-in page, still starts and
prompts normally.

## 1. Release and exact file names

OMS needs the file names exactly as uploaded, and `--version` is the **Ross release** the files
belong to (for example `2026.11.1`), not the Vivado release.

- Read both from the downloads page if you can fetch it; otherwise ask the user to read them off
  the page. The file name patterns per OS are in [servers.md](servers.md), "Server binaries per
  OS"; for example `vivado-ai-extension-2026.11.1.vsix`,
  `vivado-mcp-server-linux-amd64-<version>`, `chipscope-mcp-onefile-lin64-<version>.tgz`.
- Take the newest release listed, and only the files the setup actually needs (the user's OS,
  the servers asked for). This includes a Vivado MCP server that is already installed but
  older than the newest release: upgrade it (servers.md, "Upgrade an installed Vivado MCP
  server").
- Never guess a name: a near miss returns OMS error 408.

## 2. Check the token

The user's AMD account e-mail and password go only into the installer: through the local
sign-in page (step 3) or the user's own terminal. The agent never asks for them, never types
them, and never runs `AuthTokenGen` with them.

Ask OMS for the links only. It validates the token, the release and the names, and downloads
nothing (`<skill>` is this skill's folder; `<python>` is the interpreter chosen under
"Which Python" above):

```bash
<python> <skill>/scripts/oms_download.py --version <release> --links-only <file> [<file> ...]
```

- **Exit 0** with a link for every file: the token is valid; go to step 4.
- **Exit 1** (`[token] ...` or `[validate] ...`), or OMS error 403/404: no usable token;
  go to step 3.
- Anything else: see step 5 (Errors) before signing in; a new token will not fix a wrong file
  name or release.

To see only when the current token expires, read just its `expiration` field and nothing else
from the file. On Linux and macOS the installer saves the token under the home folder in the
password database, not under `$HOME`, so this does not use `~` (the two differ when the client
runs the agent with its own `$HOME`):

```bash
# Linux and macOS
<python> -c 'import json,os,pwd; print(json.load(open(os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".Xilinx", "wi_authentication_key"))).get("expiration"))'
```

```powershell
# Windows (%USERPROFILE%\.Xilinx\wi_authentication_key)
<python> -c "import json,os; print(json.load(open(os.path.expanduser('~/.Xilinx/wi_authentication_key'))).get('expiration'))"
```

## 3. Sign in (new token, then download)

**Find an `xsetup` already on disk**, in this order (download nothing to get one):

1. **An installed AMD release.** The Unified Installer keeps a copy of itself under the hidden
   `.xinstall` folder of the install root (UG973, "Apply Updates in Batch Mode"):
   `<install_dir>/.xinstall/<release>/xsetup` on Linux,
   `<install_dir>\.xinstall\<release>\bin\xsetup.bat` on Windows. Get `<install_dir>` from the
   Vivado launcher found in setup step 3 by stripping its last four parts
   (`<release>/Vivado/bin/vivado`). Use the folder named after a release, not `DocNav` or `xic`.

   ```bash
   # Linux
   root=$(dirname "$(dirname "$(dirname "$(dirname "$(readlink -f "$(command -v vivado)")")")")")
   ls "$root"/.xinstall/*/xsetup /opt/Xilinx/.xinstall/*/xsetup /tools/Xilinx/.xinstall/*/xsetup 2>/dev/null
   ```

   ```powershell
   # Windows
   Get-ChildItem C:\AMDDesignTools\.xinstall\*\bin\xsetup.bat, C:\Xilinx\.xinstall\*\bin\xsetup.bat -ErrorAction SilentlyContinue
   ```

   This copy accepts `-b AuthTokenGen` (its usage text lists it; checked on 2026.1). If one
   does not, use route 2.
2. **An AMD Unified web installer the user already has** (UG973, "Extract Web Installer Batch
   Mode Client" and "Acquire Authentication Token"). Ask whether they have one; do not search
   their disk for it. If it is already extracted, use `<dir>/xsetup` (Linux) or
   `<dir>\bin\xsetup.bat` (Windows, not `xsetup.exe`). If it is only downloaded, extract it:
   - Linux: `FPGAs_AdaptiveSoCs_Unified_<release>_<MMDD>_<HHMM>_Lin64.bin --keep --noexec --target <dir>`.
   - Windows: `FPGAs_AdaptiveSoCs_Unified_Web_<release>_<MMDD>_<HHMM>_Win64.exe -y -gm2 -nr -InstallPath="<dir>"`,
     from a command window with administrator rights.
3. **Neither: stop here.** Do not ask the user to download the web installer for a token. Name
   the files for their OS and send them to the
   [Ross Agentic AI downloads page](https://www.amd.com/en/support/downloads/ross-agentic-ai.html)
   to download in a browser; when they have, continue with step 4's preparation of the files.

**Linux and macOS: the local sign-in page.** Start
[scripts/ross_signin.py](../scripts/ross_signin.py) **in the background** (it waits for the
user) with the installer, the release, the output folder and the files:

```bash
<python> <skill>/scripts/ross_signin.py --xsetup <xsetup> --version <release> \
    --out <mcp-dir> <file> [<file> ...]
```

1. It prints `[signin] open this page to sign in: http://127.0.0.1:<port>/<secret>/`. Give the
   user that URL. In a remote SSH window the editor forwards the port; if the page does not
   open, forward `<port>` in the Ports view, or open it in the editor's Simple Browser. The
   next line says how the process's memory is protected (step 7).
2. The user enters their AMD e-mail and password **on that page**. The script answers
   `xsetup -b AuthTokenGen` with them through a pseudo-terminal, then runs
   `oms_download.py --out <mcp-dir>` with the new token. A wrong password returns to the form
   (3 attempts).
3. Watch its stdout for progress. It shows the installer's messages (without the e-mail
   address), `[signin] token saved, valid until <date>`, the downloader's output, and a final
   `[done] ...` line. It stops a minute after the end, or after `--timeout` seconds (default
   900) if nobody signs in.
4. Exit status: 0 signed in and downloaded; 1 sign-in failed 3 times or was stopped; 2 the
   download failed (read the `[downloadlink]`/`[get]` lines against step 5); 3 timed out.

The page answers only loopback clients, on a random path, with a one-time form token. It hands
the credentials only to xsetup and never prints, logs or writes them to disk. Never
start it on a shared or non-loopback address, and never fill in the page for the user.

**Windows, or when the page cannot be opened: the terminal.** Print the full command, for
example `C:\AMDDesignTools\.xinstall\2026.2\bin\xsetup.bat -b AuthTokenGen` or
`/opt/Xilinx/.xinstall/2026.2/xsetup -b AuthTokenGen`, and ask the user to run it in their own
terminal, not in the chat. It asks for their AMD account e-mail and password and ends with
`Saved authentication token file successfully, valid until <date>`. When they say it is done,
repeat step 2, then step 4.

The token is personal: OMS checks export compliance for the person it belongs to. Use only the
current user's own token file; never another person's, and never copy one between users.

## 4. Download with a valid token, and prepare the files

The sign-in page already downloads. With a token that was already valid (step 2 exit 0), or
after a terminal sign-in, download into the permanent MCP folder (created if missing; files with
the same name are overwritten):

```bash
<python> <skill>/scripts/oms_download.py --version <release> --out <mcp-dir> <file> [<file> ...]
```

Keep the default `--platform LIN64` and the default `--token-file` unless the user says
otherwise; the platform is only reported to OMS. The default token file is
`.Xilinx/wi_authentication_key` in the home folder the installer writes to (on Linux and macOS
the password-database one, even when `$HOME` is changed), so do not pass `~/.Xilinx/...`
yourself.

Then prepare the files as [servers.md](servers.md) describes for each server: `chmod +x` a Linux
binary, extract a `.tgz`/`.tar.gz`/`.zip` into `<mcp-dir>`, `Unblock-File` on Windows, and
install a VSIX with `cursor --install-extension` or `code --install-extension`.

**Report** each file's name, size and SHA256 from the script's output. If the downloads page
lists a checksum for the file, ask the user to compare; the script does not check it.

## 5. Errors

| Output | Exit | Meaning | Action |
|---|---|---|---|
| `[token] no token file at ...` / `[token] cannot read ...`, or `[validate] HTTP ...` | 1 | no token, or the token is invalid or expired | sign in for a new token (step 3) |
| `error_code=403` InvalidToken, `404` TimedOutToken | 2 | OMS rejects the token | sign in for a new token (step 3) |
| `[signin] failed: ...` (page shows the form again) | - | xsetup rejected the sign-in | the user retries on the page; after 3 failures `ross_signin.py` exits 1. Search the installer message in the AMD documentation |
| `error_code=405` UnknownXilinxUser, `410` XilinxUserNotActive | 2 | account problem | user signs in on amd.com to check the account, otherwise contacts AMD support |
| `error_code=406` ExportComplianceDenied | 2 | the account is not cleared for this download | stop; the user contacts AMD. Never retry with another person's token |
| `error_code=408` FileNotFound | 2 | a file name is not in that release | re-read the exact names and the release on the page |
| `error_code=409` ProductNotAvailable | 2 | wrong `--version`, or the release is not published | check the release on the page; `.sig`/`.digests` files always give 409 (below) |
| `error_code=407` WIVersionNotSupported | 2 | OMS no longer accepts the request format | the script needs an update; the user downloads from the page |
| `no link returned for: [...]` | 0 | OMS answered for only some files | download the missing ones from the page |
| a Python traceback during `[get]` (`URLError`, `timed out`, `IncompleteRead`) | 1 | the connection dropped | delete `<file>.part` in `<mcp-dir>` and run step 4 (the token is still valid) |
| `URLError` / `timed out` before `[validate] OK` | 1 | no route to amd.com / entitlenow.com, or a proxy is required | set `HTTPS_PROXY` as in [servers.md](servers.md) (documentation search failures), then retry |

For an installer (`xsetup`) error, search the AMD documentation with the exact message
(SKILL.md, "Troubleshooting with doc search").

## 6. Limits

- **Internal API.** The script uses the same internal calls the installer makes for web installs
  (`webinstall/oauth/validate`, then `amd.entitlenow.com/wi/v1/downloadlink`). If the installer
  or OMS team changes them, it stops working; fall back to the downloads page. The OMS team has
  approved this use.
- **The installer is still needed** for the token, which expires after 7 days. Without an AMD
  install on the machine the browser download is the simpler route (see step 3). AMD offers no
  browser sign-in (OAuth) for it, so the sign-in page is local and drives `xsetup`; a real
  amd.com sign-in URL would need an OAuth client from the installer/OMS team.
- **The sign-in page needs a pseudo-terminal**, so it runs on Linux and macOS only; on Windows
  the user runs `xsetup.bat -b AuthTokenGen` in a terminal.
- **No retry or resume.** A dropped connection on a large file starts over from zero.
- **No checksum check.** MD5 and SHA256 are printed, not compared with anything.
- **No usage metric.** It does not send the `/wi/v1/metric` call the installer sends.
- **No `.sig` or `.digests` files.** OMS answers 409 for them. Get them from the public
  `https://download.amd.com/opendownload/installer/<TA>/<file>.sig` and `.digests` URLs.
- **`--version` is required** and must be the release the files are published under.

## 7. Credentials and the agent

Everything typed in the chat reaches the model and is kept in the chat history on disk, and so
is every tool call the agent makes and its output. So the AMD e-mail and password never pass
through the agent:

- The user types them only on the local sign-in page (or in their own terminal). The page is a
  password field on `127.0.0.1` that the agent never sees; `ross_signin.py` hands them only to
  `xsetup` on a pseudo-terminal, where the installer reads the password with echo off.
- The agent sees only the URL and progress lines: the script drops every line that contains
  the e-mail, logs no requests, and never prints the password, the token or a signed URL.
- Nothing is written to disk except the installer's own token file.
- The credentials stay in the page's process memory until it exits (Python cannot overwrite a
  string). On Linux the script makes that process non-dumpable before the page starts, so other
  processes of the same user, the agent included, cannot read its memory, and it turns off core
  dumps everywhere. Its second output line says which: `[signin] memory closed to other
  processes of this user, core dumps off`. Root can still read it.

**If a password reaches the chat anyway**, it cannot be taken back. Do not use, repeat or store
it; tell the user it is in the chat history and that they should change it at their AMD
account, then continue with the sign-in page. Do not write its characters in that warning
either, even when it looks like a test value: call it "the password you posted" (SKILL.md,
Rules).

**Enforce the rule with a hook (optional, ask first).** The rules above are instructions to
the model; `scripts/guard_credentials.py` makes the client itself refuse:

- a prompt that looks like it discloses a password: stopped before it reaches the model (a
  pattern, so best effort). The client may already have saved it in its local chat history
  (Claude Code does), so the user still changes the password;
- a command, read, fetch or MCP call that runs `AuthTokenGen`, sends a `password=` field, opens
  the sign-in page, or reads the token file other than its `expiration` field (the bundled
  scripts may use it).

File edits are not checked, so it narrows what the agent can do rather than sandboxing it.
Install it in the user's own config (not the workspace), merging with any hooks already there
and keeping a backup, as for MCP configs (clients.md). `<skill>` is this skill's absolute path
and `<python>` the interpreter from "Which Python", written out in full (a hook runs
without the agent's shell variables).

Claude Code (`~/.claude/settings.json`):

```json
{
  "hooks": {
    "UserPromptSubmit": [
      { "hooks": [{ "type": "command", "command": "<python> <skill>/scripts/guard_credentials.py" }] }
    ],
    "PreToolUse": [
      { "matcher": "Bash|Read|Grep|WebFetch|mcp__.*",
        "hooks": [{ "type": "command", "command": "<python> <skill>/scripts/guard_credentials.py" }] }
    ]
  }
}
```

Cursor (`~/.cursor/hooks.json`):

```json
{
  "version": 1,
  "hooks": {
    "beforeSubmitPrompt":   [{ "command": "<python> <skill>/scripts/guard_credentials.py" }],
    "beforeShellExecution": [{ "command": "<python> <skill>/scripts/guard_credentials.py" }],
    "beforeReadFile":       [{ "command": "<python> <skill>/scripts/guard_credentials.py" }],
    "beforeMCPExecution":   [{ "command": "<python> <skill>/scripts/guard_credentials.py" }]
  }
}
```

Check it: in a new chat, ask the agent to run `echo AuthTokenGen`; the client must refuse with
"Blocked by the ross-setup credential guard". Tested with Claude Code 2.1 (all checks) and the
Cursor CLI 2026.11 (command and read checks; the CLI does not run `beforeSubmitPrompt`, so a
pasted password is not stopped there). Other clients: use their pre-tool and prompt-submit
hooks the same way if they have them, otherwise rely on the rules.
