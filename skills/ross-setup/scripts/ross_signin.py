#!/usr/bin/env python3
#
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
#
"""One-time local sign-in page that creates an AMD download token and then downloads Ross files.

The ross-setup skill starts this script when oms_download.py has no valid token. It serves a
single page on 127.0.0.1 at an unguessable URL and prints that URL for the agent to hand to the
user. The user signs in on that page with their AMD account. The script passes the e-mail address
and password straight to the AMD installer through a pseudo-terminal:

    <xsetup> -b AuthTokenGen    ->  ~/.Xilinx/wi_authentication_key  (valid 7 days)

("~" is the home xsetup's Java uses, the password-database one on Linux and macOS even when
$HOME is changed; see installer_home()) and then runs the bundled oms_download.py to fetch the
requested files into --out, showing its progress on the page and on stdout.

The credentials never reach the agent: they are not printed, logged or written to disk, this
script drops its references to them once xsetup has read them (Python cannot wipe a string, so
they stay in this process's memory until it is collected or exits; protect_memory() keeps other
processes of the same user, the agent included, from reading that memory on Linux, and turns off
core dumps), and the installer's own echo
of the e-mail address is filtered out of everything this script shows. The page only answers loopback clients, on a random path, with
a per-page form token, and the server stops after the download or after --timeout seconds.

Linux and macOS only (it needs a pseudo-terminal for the installer's password prompt).

Usage:
  python3 ross_signin.py --xsetup <install_dir>/.xinstall/<release>/xsetup \\
      --version 2026.11.1 --out ~/amd-mcp vivado-ai-extension-2026.11.1.vsix [<file> ...]

Writes: the token file (through xsetup) and the downloaded files in --out (through
oms_download.py). Reads nothing else.

Exit status: 0 signed in and downloaded; 1 sign-in failed or abandoned; 2 the download failed;
3 nobody completed the page before --timeout.
"""
import argparse
import html
import http.server
import json
import os
import re
import secrets
import select
import subprocess
import sys
import threading
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
OMS_DOWNLOAD = os.path.join(HERE, "oms_download.py")
MAX_ATTEMPTS = 3
MAX_BODY = 4096
# Time for xsetup to start, reach AMD and answer; it reaches its first prompt in a few seconds.
XSETUP_TIMEOUT = 300
# Keep serving this long after the end so the page can show the final result.
LINGER = 60
PR_SET_DUMPABLE = 4  # <linux/prctl.h>
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
EMAIL_PROMPT = re.compile(r"E-?mail Address:\s*$", re.I)
PASSWORD_PROMPT = re.compile(r"Password:\s*$", re.I)
VALID_UNTIL = re.compile(r"valid until\s+(.+?)\s*$", re.I)


def installer_home():
    """Return the home folder xsetup saves the token under (it writes <home>/.Xilinx/...).

    Same rule as oms_download.installer_home(), kept as a copy so this script runs on its own:
    on Linux and macOS xsetup's Java takes user.home from the password database and ignores
    $HOME (the launcher passes no -Duser.home), so with a changed $HOME expanduser() would point
    the downloader at a folder xsetup never wrote to.
    """
    if os.name == "nt":
        return os.path.expanduser("~")
    import pwd  # Unix only
    try:
        return pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return os.path.expanduser("~")


DEFAULT_TOKEN_FILE = os.path.join(installer_home(), ".Xilinx", "wi_authentication_key")


def protect_memory():
    """Keep this process's memory, which will hold the credentials, away from other processes.

    Python cannot overwrite a string, so the e-mail address and password stay in memory until
    the process exits. On Linux, prctl(PR_SET_DUMPABLE, 0) stops processes of the same user
    (the agent that started this script included) from attaching a debugger or reading
    /proc/<pid>/mem; root is not affected. Everywhere, core dumps are turned off. xsetup and
    oms_download.py are new programs, so the kernel makes them dumpable again; they are not
    weakened, and this process still reads its own /proc/self. Call it before the page starts.
    Returns a short description of what was applied, for the log; it says "core dumps off" only
    when the core limit was set to 0 or the process is non-dumpable (which also stops dumps).
    """
    import resource  # Unix only
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, resource.getrlimit(resource.RLIMIT_CORE)[1]))
        no_core = resource.getrlimit(resource.RLIMIT_CORE)[0] == 0
    except (ValueError, OSError):
        no_core = False
    cores = "core dumps off" if no_core else "core dumps could not be turned off"
    if not sys.platform.startswith("linux"):
        return cores
    import ctypes
    try:
        if ctypes.CDLL(None, use_errno=True).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) == 0:
            return "memory closed to other processes of this user, core dumps off"
    except (OSError, AttributeError):
        pass
    return f"{cores}; prctl failed, so this user's processes can still read this memory"


class State:
    """Shared state between the HTTP handler threads and the worker thread.

    phase: "signin" (form shown), "working" (xsetup or the download is running),
    "done" or "failed". lines is the progress log shown on the page; it never holds
    credentials. exit_code is set once the phase is final.
    """

    def __init__(self, args):
        self.args = args
        self.lock = threading.Lock()
        self.phase = "signin"
        self.lines = []
        self.attempts = 0
        self.error = ""
        self.exit_code = None
        self.finished_at = None
        self.form_token = secrets.token_urlsafe(24)

    def log(self, line, echo=True):
        """Append one progress line for the page and, if echo, print it for the agent."""
        with self.lock:
            self.lines.append(line)
        if echo:
            print(line, flush=True)

    def finish(self, code, error=""):
        """Make the phase final ("done" for code 0, else "failed") and record the exit code."""
        with self.lock:
            self.phase = "done" if code == 0 else "failed"
            self.error = error
            self.exit_code = code
            self.finished_at = time.time()


def run_authtokengen(xsetup, email, password, log):
    """Run '<xsetup> -b AuthTokenGen' and answer its two prompts.

    xsetup reads the password with Java's Console.readPassword, which needs a terminal, so the
    child runs on a pseudo-terminal. Output lines are passed to log() after removing ANSI codes,
    the prompts and any line that contains the e-mail address (the terminal echoes it back).
    Returns (ok, valid_until_or_error_text).
    """
    import fcntl  # Unix only; imported here so --help works everywhere
    import pty
    import struct
    import termios

    master, slave = pty.openpty()
    # Give the pseudo-terminal a normal width (pty.openpty() leaves it at 0x0).
    # JLine-based xsetup (2026.1 / 2026.1.1) truncates "E-mail Address:" to
    # ">...." when TIOCGWINSZ reports 0 columns, so the prompt never matches.
    try:
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
    except OSError:
        pass
    proc = subprocess.Popen([xsetup, "-b", "AuthTokenGen"], stdin=slave, stdout=slave,
                            stderr=slave, start_new_session=True, close_fds=True)
    os.close(slave)
    answers = [(EMAIL_PROMPT, email), (PASSWORD_PROMPT, password)]
    pending, valid_until, last_err = "", None, ""
    deadline = time.time() + XSETUP_TIMEOUT
    email_l = email.lower()

    def show(line):
        nonlocal valid_until, last_err
        line = ANSI.sub("", line).strip()
        if not line or email_l in line.lower() or line.startswith(("|", "+--")):
            return
        m = VALID_UNTIL.search(line)
        if m:
            valid_until = m.group(1)
        if "ERROR" in line or "Invalid" in line:
            last_err = line
        log(f"[xsetup] {line}")

    try:
        while time.time() < deadline:
            ready, _, _ = select.select([master], [], [], 1)
            if not ready:
                if proc.poll() is not None:
                    break
                continue
            try:
                data = os.read(master, 4096)
            except OSError:  # EIO once the child has closed the terminal
                break
            if not data:
                break
            pending += data.decode("utf-8", "replace").replace("\r", "")
            *full, pending = pending.split("\n")
            for line in full:
                show(line)
            # A prompt has no newline after it, so it is still in 'pending'.
            if answers and answers[0][0].search(ANSI.sub("", pending)):
                pending = ""
                os.write(master, answers.pop(0)[1].encode() + b"\n")
        else:
            proc.kill()
            return False, "xsetup did not finish in time"
        if pending:
            show(pending)
        proc.wait(timeout=30)
    finally:
        answers.clear()
        if proc.poll() is None:
            proc.kill()
        os.close(master)
    if valid_until and proc.returncode == 0:
        return True, valid_until
    return False, last_err or f"xsetup exited with status {proc.returncode}"


def run_download(state):
    """Run oms_download.py for the requested files, streaming its output to the page.

    oms_download.py prints no token and redacts the signed part of every URL, so its output is
    safe to show. Returns its exit status.
    """
    a = state.args
    cmd = [sys.executable, OMS_DOWNLOAD, "--version", a.version, "--out", a.out,
           "--token-file", a.token_file, *a.files]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in proc.stdout:
        if line.strip():
            state.log(line.rstrip())
    return proc.wait()


def worker(state, email, password):
    """Sign in with xsetup, then download; runs in its own thread for one form submission."""
    state.log("[signin] running xsetup -b AuthTokenGen")
    ok, info = run_authtokengen(state.args.xsetup, email, password, state.log)
    del email, password
    if not ok:
        with state.lock:
            state.attempts += 1
            last = state.attempts >= MAX_ATTEMPTS
        state.log(f"[signin] failed: {info}")
        if last:
            state.finish(1, f"Sign-in failed {MAX_ATTEMPTS} times: {info}")
        else:
            with state.lock:
                state.phase, state.error = "signin", f"Sign-in failed: {info}"
        return
    state.log(f"[signin] token saved, valid until {info}")
    code = run_download(state)
    if code == 0:
        state.log(f"[done] downloaded into {state.args.out}")
        state.finish(0)
    else:
        state.log(f"[done] download failed, oms_download.py exit status {code}")
        state.finish(2, f"The download failed (oms_download.py exit status {code}); see the log.")


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>AMD sign-in for Ross downloads</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style nonce="{nonce}">
body {{ font-family: system-ui, sans-serif; max-width: 46rem; margin: 2rem auto; padding: 0 1rem; }}
label {{ display: block; margin-top: .8rem; }} input {{ width: 100%; padding: .4rem; }}
button {{ margin-top: 1rem; padding: .5rem 1.2rem; }} .err {{ color: #b00020; }}
pre {{ background: #f4f4f4; padding: .6rem; white-space: pre-wrap; max-height: 24rem; overflow: auto; }}
.note {{ font-size: .9rem; color: #444; }}
</style></head><body>
<h2>AMD sign-in for Ross downloads</h2>
<p>Release <b>{version}</b> into <code>{out}</code>:</p><ul>{files}</ul>
<div id="form" {form_hidden}>
<p class="err" id="err">{error}</p>
<form method="post" action="signin" autocomplete="off">
<input type="hidden" name="form_token" value="{form_token}">
<label>AMD account e-mail address <input name="email" type="email" required></label>
<label>Password <input name="password" type="password" required></label>
<button type="submit">Sign in and download</button>
</form>
<p class="note">This page runs on your own machine (127.0.0.1). Your e-mail address and password
go only to the AMD installer (<code>xsetup -b AuthTokenGen</code>), which sends them to AMD and
saves a token valid for 7 days in <code>{token_file}</code>. They are not
written to disk, logged or shown to the AI agent. The download then uses that token, so AMD checks your
account for this download.</p>
</div>
<h3 id="status">{status}</h3>
<pre id="log">{log}</pre>
<script nonce="{nonce}">
async function poll() {{
  try {{
    const r = await fetch("status", {{cache: "no-store"}});
    const s = await r.json();
    document.getElementById("log").textContent = s.lines.join("\\n");
    document.getElementById("status").textContent = s.status;
    document.getElementById("form").hidden = s.phase !== "signin";
    document.getElementById("err").textContent = s.error;
    if (s.phase === "done" || s.phase === "failed") return;
  }} catch (e) {{ return; }}
  setTimeout(poll, 1000);
}}
poll();
</script></body></html>
"""

STATUS_TEXT = {"signin": "Waiting for sign-in", "working": "Working...",
               "done": "Done. You can close this page.", "failed": "Failed. See the log."}


def make_handler(state, base):
    """Build the request handler class bound to this run's state and secret base path."""

    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "ross-signin"
        sys_version = ""

        def log_message(self, *args):
            # Request lines hold the secret path and nothing useful for the agent.
            pass

        def _allowed(self):
            """Loopback client, a loopback Host name (blocks DNS rebinding) and the secret path."""
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            return (self.client_address[0] in ("127.0.0.1", "::1")
                    and host in ("127.0.0.1", "localhost", "::1")
                    and self.path.split("?")[0].startswith(base))

        def _send(self, code, body, ctype="text/html; charset=utf-8", extra=None):
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            # Not "no-referrer": that makes the browser label this page's own form POST
            # "Origin: null" (Fetch, "append a request Origin header"), which do_POST then
            # rejects as foreign. "same-origin" still keeps the secret path out of any
            # request that leaves this origin.
            self.send_header("Referrer-Policy", "same-origin")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not self._allowed():
                return self._send(404, "not found", "text/plain")
            sub = self.path.split("?")[0][len(base):]
            with state.lock:
                phase, lines, error = state.phase, list(state.lines), state.error
            if sub == "status":
                return self._send(200, json.dumps({"phase": phase, "lines": lines, "error": error,
                                                   "status": STATUS_TEXT[phase]}),
                                  "application/json")
            if sub not in ("", "/"):
                return self._send(404, "not found", "text/plain")
            nonce = secrets.token_urlsafe(16)
            a = state.args
            page = PAGE.format(
                nonce=nonce, version=html.escape(a.version), out=html.escape(a.out),
                token_file=html.escape(a.token_file),
                files="".join(f"<li><code>{html.escape(f)}</code></li>" for f in a.files),
                form_hidden="" if phase == "signin" else "hidden", error=html.escape(error),
                form_token=state.form_token, status=STATUS_TEXT[phase],
                log=html.escape("\n".join(lines)))
            csp = (f"default-src 'none'; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'; "
                   "connect-src 'self'; form-action 'self'; frame-ancestors 'none'")
            self._send(200, page, extra={"Content-Security-Policy": csp})

        def do_POST(self):
            if not self._allowed() or self.path.split("?")[0][len(base):] != "signin":
                return self._send(404, "not found", "text/plain")
            # A same-origin form POST carries this page's own origin, so anything else is
            # foreign. Keep _send's Referrer-Policy at "same-origin": under "no-referrer"
            # the browser sends "Origin: null" here and every sign-in is rejected.
            origin = self.headers.get("Origin")
            if origin and urllib.parse.urlsplit(origin).hostname not in ("127.0.0.1", "localhost", "::1"):
                return self._send(403, "forbidden", "text/plain")
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > MAX_BODY:
                return self._send(413, "request too large", "text/plain")
            form = urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8", "replace"))
            sent_token = (form.get("form_token") or [""])[0]
            email = (form.get("email") or [""])[0].strip()
            password = (form.get("password") or [""])[0]
            form.clear()
            # The form token is only in the page this server rendered, so another site cannot
            # post a sign-in here even if it guesses the port.
            if not secrets.compare_digest(sent_token, state.form_token):
                return self._send(403, "forbidden", "text/plain")
            # Newlines would feed extra answers to xsetup's prompts.
            bad = (not email or not password or "@" not in email
                   or any(c in email + password for c in "\r\n\x00"))
            with state.lock:
                if state.phase == "signin":
                    if bad:
                        state.error = "Enter a valid e-mail address and password."
                    else:
                        state.phase, state.error = "working", ""
                        threading.Thread(target=worker, args=(state, email, password),
                                         daemon=True).start()
            email = password = ""
            self.send_response(303)
            self.send_header("Location", base)
            self.send_header("Content-Length", "0")
            self.end_headers()

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="exact file names as on the downloads page")
    ap.add_argument("--xsetup", required=True,
                    help="AMD installer: <install_dir>/.xinstall/<release>/xsetup or an extracted "
                         "web installer's xsetup")
    ap.add_argument("--version", required=True, help="Ross release the files belong to, e.g. 2026.11.1")
    ap.add_argument("--out", required=True, help="directory to save the files in (created if missing)")
    ap.add_argument("--token-file", default=DEFAULT_TOKEN_FILE,
                    help="token file xsetup writes and oms_download.py reads (default: %(default)s, "
                         "under the home xsetup uses even when $HOME is changed)")
    ap.add_argument("--port", type=int, default=0, help="local port (default: a free one)")
    ap.add_argument("--timeout", type=int, default=900,
                    help="seconds to wait for the user before giving up (default: %(default)s)")
    a = ap.parse_args()
    if os.name == "nt":
        ap.error("needs a pseudo-terminal for xsetup; on Windows the user runs "
                 "'xsetup.bat -b AuthTokenGen' in a terminal instead")
    if not os.access(a.xsetup, os.X_OK):
        ap.error(f"not an executable installer: {a.xsetup}")
    a.out = os.path.abspath(os.path.expanduser(a.out))

    protection = protect_memory()
    state = State(a)
    base = f"/{secrets.token_urlsafe(18)}/"
    server = http.server.ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(state, base))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"[signin] open this page to sign in: http://127.0.0.1:{server.server_address[1]}{base}",
          flush=True)
    print(f"[signin] {protection}", flush=True)

    start = time.time()
    try:
        while True:
            time.sleep(1)
            with state.lock:
                phase, finished_at = state.phase, state.finished_at
            if finished_at and time.time() - finished_at > LINGER:
                break
            if phase == "signin" and time.time() - start > a.timeout:
                state.log("[signin] timed out waiting for the user")
                state.finish(3, "Timed out.")
                break
    except KeyboardInterrupt:
        state.finish(1, "Stopped.")
    server.shutdown()
    sys.exit(state.exit_code)


if __name__ == "__main__":
    main()
