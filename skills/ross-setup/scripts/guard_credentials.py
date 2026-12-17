#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Client hook that enforces the ross-setup rule "AMD account credentials stay out of the chat".

The skill tells the agent never to handle the user's AMD password; this hook makes the client
refuse the actions that would break that rule, whatever the model decides:

- a prompt that looks like it discloses a password is stopped before it reaches the model
  (best effort: a pattern, not a guarantee). The client may still have saved the prompt in its
  local chat history (Claude Code 2.1 does), so the user must still change the password;
- a tool call that runs 'xsetup -b AuthTokenGen' (the agent would be supplying credentials);
- a tool call that sends a password= form field (posting to the sign-in page itself);
- a tool call that opens the sign-in page served by ross_signin.py (only the user opens it);
- reading ~/.Xilinx/wi_authentication_key, other than its expiration field or through the
  bundled oms_download.py / ross_signin.py (the token and username stay out of the context).

Only actions are checked (shell commands, file reads, fetches, MCP calls). File edits are not,
since docs and code may name AuthTokenGen harmlessly, so an agent that writes a script and
then runs it is out of reach: the hook narrows what the model can do, it does not sandbox it.

Reads one hook event as JSON on stdin and writes nothing to disk. Works as a Claude Code hook
(PreToolUse, UserPromptSubmit: exit code 2 blocks, stderr is the reason) and as a Cursor hook
(beforeSubmitPrompt, beforeShellExecution, beforeReadFile, beforeMCPExecution, preToolUse: a
JSON decision on stdout, and exit code 2 also blocks). Anything else exits 0 with no output, so
the client's own approval rules still apply.
Python 3.8+, standard library only. Setup: references/download.md, "Enforce the credential rule".
"""

import json
import re
import sys

AUTHTOKENGEN = re.compile(r"authtokengen", re.I)
PASSWORD_FIELD = re.compile(r"(?:^|[\s&\"'?{,])password=", re.I)
# ross_signin.py serves http://127.0.0.1:<port>/<secrets.token_urlsafe(18)>/: 24 URL-safe chars.
SIGNIN_URL = re.compile(r"(?:127\.0\.0\.1|localhost):\d+/[A-Za-z0-9_-]{24}(?:/|\b)")
TOKEN_FILE = re.compile(r"wi_authentication_key", re.I)
TOKEN_FILE_OK = re.compile(r"oms_download\.py|ross_signin\.py")
EXPIRATION_ONLY = re.compile(r"""get\(\s*["']expiration["']\s*\)""")
TOKEN_FIELDS = re.compile(r"""["'](?:token|username)["']""")
# A password-like value right after "password"/"passwd"/"pwd" and "is", ":" or "=". The value
# must look like a secret (a digit or a symbol, 6+ chars), so a sentence such as
# "the password is never shown" passes.
PASSWORD_IN_PROMPT = re.compile(
    r"\b(?:pass(?:word|wd)?|pwd)\b\s*(?:is|:|=)\s*[\"'`]?(?P<v>[^\s\"'`]{6,})", re.I)
SECRET_LIKE = re.compile(r"[0-9!@#$%^&*()_+\-=\[\]{};:,.<>/?\\|~]")
# Claude Code and Cursor names of tools that only write files.
EDIT_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit", "StrReplace", "EditNotebook", "Delete"}

PROMPT_REASON = ("This message looks like it contains a password, so it was not sent to the model. "
                 "Your client may still have saved it in its local chat history: if it was a real "
                 "password, change it. AMD account credentials never go in the chat; sign in on "
                 "the local page the ross-setup skill gives you, or in your own terminal.")
TOOL_REASON = ("Blocked by the ross-setup credential guard: {why}. The agent never handles the "
               "AMD account e-mail, password or token; the user signs in on the local page that "
               "scripts/ross_signin.py serves, or in their own terminal. See SKILL.md, Rules.")


def prompt_discloses_password(text):
    """True when text looks like it hands over a password value."""
    return any(SECRET_LIKE.search(m.group("v")) for m in PASSWORD_IN_PROMPT.finditer(text or ""))


def tool_violation(blob):
    """Return why the tool call whose text is blob breaks the rule, or None."""
    if AUTHTOKENGEN.search(blob):
        return "the agent may not run xsetup -b AuthTokenGen"
    if PASSWORD_FIELD.search(blob):
        return "the agent may not submit a password"
    if SIGNIN_URL.search(blob):
        return "only the user opens the sign-in page"
    if TOKEN_FILE.search(blob) and not TOKEN_FILE_OK.search(blob):
        if not EXPIRATION_ONLY.search(blob) or TOKEN_FIELDS.search(blob):
            return "only the expiration field of the token file may be read"
    return None


def _strings(value):
    """Every string inside value (dicts, lists, JSON-encoded strings), as raw text.

    Raw text, not json.dumps, so a quoted get("expiration") is matched as written.
    """
    if isinstance(value, str):
        out = [value]
        if value[:1] in "{[":
            try:
                out += _strings(json.loads(value))
            except ValueError:
                pass
        return out
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def decide(event):
    """Return (blocked, reason, is_prompt) for one hook event dict."""
    name = str(event.get("hook_event_name") or "")
    prompt = event.get("prompt")
    if name in ("UserPromptSubmit", "beforeSubmitPrompt") or (prompt is not None and not name):
        return prompt_discloses_password(str(prompt or "")), PROMPT_REASON, True
    # File edits are not actions on credentials, and docs or code may name AuthTokenGen or
    # password= harmlessly (this skill does); commands, reads, fetches and MCP calls are.
    if str(event.get("tool_name") or "") in EDIT_TOOLS:
        return False, "", False
    # Only what the agent asked to do; session metadata (transcript paths and the like) is
    # left out so it cannot trigger a block.
    parts = [event.get(k) for k in ("tool_input", "command", "file_path", "url", "arguments")]
    why = tool_violation("\n".join(_strings([p for p in parts if p is not None])))
    return bool(why), TOOL_REASON.format(why=why) if why else "", False


def main():
    """Hook entry: read the event, print the decision, exit 2 to block or 0 to allow."""
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    if not isinstance(event, dict):
        return 0
    blocked, reason, is_prompt = decide(event)
    if not blocked:
        # Say nothing: an explicit "allow" could skip the client's own approval prompt, and
        # Claude Code adds a prompt hook's stdout to the conversation.
        return 0
    if is_prompt:
        print(json.dumps({"continue": False, "user_message": reason}))
    else:
        print(json.dumps({"permission": "deny", "user_message": reason, "agent_message": reason}))
    print(reason, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
