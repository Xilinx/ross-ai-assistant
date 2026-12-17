#!/usr/bin/env bash
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
#
# vmc-setup-check.sh: one read-only call for the vmc-setup discovery and verify
# phases. Prints one capped JSON object on stdout and always exits 0 so the
# caller reads the verdict, not the exit code.
#
# Usage:
#   vmc-setup-check.sh --satk-only   Phase 1b only. For a read-only or
#                                    non-interactive check. Never proposes
#                                    install or registration commands.
#   vmc-setup-check.sh               Phases 1a to 1d: SATK prerequisite, agent
#                                    platform, existing VMC plugin or skills.
#   vmc-setup-check.sh --verify      Phase 4: confirm the VMC plugin or skill
#                                    symlinks are in place.
#
# Fields: verdict, first_failure (verbatim), evidence (paths), next (exact next
# step), contract_next, answer (a draft the caller may reuse), plus the facts.
# It installs, registers, symlinks, and writes nothing.

set -u

MODE=discover
case "${1:-}" in
  --satk-only) MODE=satk-only ;;
  --verify) MODE=verify ;;
  "") ;;
  *) echo "{\"verdict\":\"USAGE\",\"first_failure\":\"unknown option $1\",\"next\":\"run with --satk-only, no argument, or --verify\"}"; exit 0 ;;
esac

jstr() {
  local s=$1
  s=${s//\\/\\\\}
  s=${s//\"/\\\"}
  s=${s//$'\n'/\\n}
  s=${s//$'\r'/}
  s=${s//$'\t'/\\t}
  printf '"%s"' "${s:0:400}"
}

run_timeout() {
  if command -v timeout >/dev/null 2>&1; then timeout 20 "$@"; else "$@"; fi
}

# Homes that can hold the SATK install. A job may point HOME at a private
# workspace while SATK stays in the account's real home.
homes=("${HOME:-}")
account_home=$(getent passwd "$(id -u)" 2>/dev/null | cut -d: -f6)
if [ -n "$account_home" ] && [ "$account_home" != "${HOME:-}" ]; then
  homes+=("$account_home")
fi

# 1a. Platform (informational).
os=$(uname -s 2>/dev/null)
arch=$(uname -m 2>/dev/null)

# 1b. SATK prerequisite: server binary, version, state file, recorded toolbox.
server=""
checked=()
candidates=()
[ -n "${MATLAB_MCP_CORE_SERVER_BIN:-}" ] && candidates+=("$MATLAB_MCP_CORE_SERVER_BIN")
for h in "${homes[@]}"; do
  candidates+=(
    "$h/.MathWorks/AgenticToolkits/v1/bin/matlab-mcp-server"
    "$h/.matlab/agentic-toolkits/bin/matlab-mcp-server"
    "$h/.local/bin/matlab-mcp-server"
    "$h/.matlab/agentic-toolkits/bin/matlab-mcp-core-server"
    "$h/.local/bin/matlab-mcp-core-server"
  )
done
for c in "${candidates[@]}"; do
  checked+=("$c")
  if [ -z "$server" ] && [ -f "$c" ] && [ -x "$c" ]; then server=$c; fi
done

version=""
if [ -n "$server" ]; then
  version=$(run_timeout "$server" --version 2>/dev/null | head -n 1)
fi

state=""
for h in "${homes[@]}"; do
  for rel in .MathWorks/AgenticToolkits/v1/state.yaml \
             .matlab/agentic-toolkits/config.json \
             .simulink-agentic-toolkit/config.json; do
    if [ -z "$state" ] && [ -f "$h/$rel" ]; then state="$h/$rel"; fi
  done
done

toolbox_ok="unknown"
toolbox_missing=""
case "$state" in
  */AgenticToolkits/v1/state.yaml)
    root=$(dirname "$state")
    toolbox_ok="true"
    while IFS= read -r rel; do
      [ -n "$rel" ] || continue
      if [ ! -e "$root/$rel" ]; then toolbox_ok="false"; toolbox_missing=$rel; break; fi
    done < <(sed -n 's/^[[:space:]]*path:[[:space:]]*\(mltbx\/[^[:space:]]*\)[[:space:]]*$/\1/p' "$state")
    ;;
esac

satk_ok="true"
first_failure=""
if [ -z "$server" ]; then
  satk_ok="false"
  first_failure="matlab-mcp-server was not found. Checked: ${checked[*]:0:6}"
elif [ -z "$version" ]; then
  satk_ok="false"
  first_failure="$server --version printed nothing"
elif [ -z "$state" ]; then
  satk_ok="false"
  first_failure="SATK state file was not found under ${homes[*]}. Looked for .MathWorks/AgenticToolkits/v1/state.yaml, .matlab/agentic-toolkits/config.json, .simulink-agentic-toolkit/config.json"
elif [ "$toolbox_ok" = "false" ]; then
  satk_ok="false"
  first_failure="SATK toolbox $toolbox_missing is recorded in $state but missing on disk"
fi

evidence=()
[ -n "$server" ] && evidence+=("$server")
[ -n "$state" ] && evidence+=("$state")

# 1c / 1d. Agent platform and existing VMC plugin or skills (not in --satk-only).
agent="none"
agents_found=()
plugin_registered="false"
plugin_detail=""
if [ "$MODE" != "satk-only" ]; then
  if [ -n "${CLAUDECODE:-}" ]; then agents_found+=(claude_code)
  elif command -v claude >/dev/null 2>&1; then agents_found+=(claude_code); fi
  { [ -n "${CURSOR_TRACE_ID:-}" ] || [ -n "${CURSOR_TRACE:-}" ] || command -v cursor >/dev/null 2>&1; } && agents_found+=(cursor)
  command -v codex >/dev/null 2>&1 && agents_found+=(codex)
  command -v amp >/dev/null 2>&1 && agents_found+=(amp)
  command -v gemini >/dev/null 2>&1 && agents_found+=(gemini)
  case ${#agents_found[@]} in
    0) agent="none" ;;
    1) agent=${agents_found[0]} ;;
    *) if [ -n "${CLAUDECODE:-}" ]; then agent=claude_code; else agent="ambiguous"; fi ;;
  esac

  if [ "$agent" = "claude_code" ] && command -v claude >/dev/null 2>&1; then
    listing=$(run_timeout claude plugin list 2>&1)
    has_vmc=$(printf '%s\n' "$listing" | grep -c 'vitis-model-composer@vmc-agentic-toolkit')
    has_toolkit=$(printf '%s\n' "$listing" | grep -c '^[^a-z]*toolkit@vmc-agentic-toolkit')
    if [ "$has_vmc" -gt 0 ] && [ "$has_toolkit" -gt 0 ]; then
      plugin_registered="true"
      plugin_detail="vitis-model-composer@vmc-agentic-toolkit and toolkit@vmc-agentic-toolkit are registered"
    elif [ "$has_vmc" -gt 0 ] || [ "$has_toolkit" -gt 0 ]; then
      plugin_detail="only one of vitis-model-composer@vmc-agentic-toolkit and toolkit@vmc-agentic-toolkit is registered"
    else
      plugin_detail="no vmc-agentic-toolkit plugin is registered"
    fi
  else
    links=()
    for h in "${homes[@]}"; do
      for d in "$h"/.agents/skills/vmc-* "$h"/.copilot/skills/vmc-*; do
        [ -e "$d" ] && links+=("$d")
      done
    done
    if [ ${#links[@]} -gt 0 ]; then
      plugin_registered="true"
      plugin_detail="${#links[@]} vmc-* skill links found, for example ${links[0]}"
      evidence+=("${links[0]}")
    else
      plugin_detail="no vmc-* skill links under ~/.agents/skills or ~/.copilot/skills"
    fi
  fi
fi

# Toolkit root: three levels above this script when it sits in skills/vmc-setup/scripts.
script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd)
toolkit_root=$(cd "$script_dir/../../.." 2>/dev/null && pwd)
[ -d "$toolkit_root/skills" ] || toolkit_root="<TOOLKIT_ROOT>"

# Verdict, next step, draft answer.
contract_next="End your reply with the JSON object the task asks for. The answer field is a draft; reuse its facts."
verdict=""
next=""
summary=""

if [ "$satk_ok" != "true" ]; then
  verdict="SATK_MISSING"
  next="Stop. Report the first_failure. Do not install SATK from this skill. Ask the user to install SATK with the Agentic Toolkit Installer (SATK-2026.11.a or later), then re-run setup."
  summary="SATK prerequisite failed: $first_failure"
  result="failure"
elif [ "$MODE" = "satk-only" ]; then
  verdict="SATK_READY"
  next="Report the matlab-mcp-server path and version and the SATK state file. Do not install, register, or symlink anything. Do not open platform guidance files."
  summary="Reported matlab-mcp-server $version at $server and the SATK state file $state. Nothing was installed, registered, or symlinked. addpath and satk_initialize are not required in startup.m."
  result="success"
elif [ "$MODE" = "verify" ]; then
  if [ "$plugin_registered" = "true" ]; then
    verdict="VERIFIED"
    next="Tell the user to start a new agent session and ask it to list the vitis-model-composer skills."
    summary="SATK is present and $plugin_detail."
    result="success"
  else
    verdict="NOT_VERIFIED"
    first_failure=$plugin_detail
    next="Confirm the plugin or skill links from the Phase 3 step for this agent, then re-run with --verify. Check that SATK works first by asking the agent which MATLAB version is running."
    summary="SATK is present but verification failed: $plugin_detail"
    result="failure"
  fi
else
  if [ "$plugin_registered" = "true" ]; then verdict="PLUGIN_PRESENT"; else verdict="PLUGIN_MISSING"; fi
  case "$agent" in
    claude_code)
      next="Present the Phase 2 plan. Then read reference/claude-code-setup-guidance.md and register the plugin from $toolkit_root. Do not run any registration step before the user approves the plan." ;;
    ambiguous)
      next="Ask the user which agent platform to set up: ${agents_found[*]}." ;;
    none)
      next="No supported agent CLI was found on PATH. Ask the user which platform to set up." ;;
    *)
      next="Present the Phase 2 plan. Then read reference/${agent}-setup-guidance.md and run $toolkit_root/skills/vmc-setup/scripts/install-global-skills.sh after approval." ;;
  esac
  summary="SATK is present (matlab-mcp-server $version). Agent: $agent. $plugin_detail."
  result="success"
fi

ev_json=""
for e in "${evidence[@]:0:8}"; do
  [ -n "$ev_json" ] && ev_json+=","
  ev_json+=$(jstr "$e")
done

printf '{'
printf '"verdict":%s,' "$(jstr "$verdict")"
printf '"mode":%s,' "$(jstr "$MODE")"
printf '"first_failure":%s,' "$(jstr "$first_failure")"
printf '"platform":{"os":%s,"arch":%s},' "$(jstr "$os")" "$(jstr "$arch")"
printf '"satk":{"ok":%s,"server":%s,"version":%s,"state_file":%s,"toolbox_ok":%s},' \
  "$satk_ok" "$(jstr "$server")" "$(jstr "$version")" "$(jstr "$state")" "$(jstr "$toolbox_ok")"
if [ "$MODE" != "satk-only" ]; then
  printf '"agent":{"selected":%s,"detected":%s,"plugin_registered":%s,"detail":%s},' \
    "$(jstr "$agent")" "$(jstr "${agents_found[*]:-}")" "$plugin_registered" "$(jstr "$plugin_detail")"
fi
if [ "$MODE" != "satk-only" ]; then
  # Only the optional startup-profile wrappers need uv (shebang: uv run --script).
  printf '"uv":{"path":%s},' "$(jstr "$(command -v uv 2>/dev/null || true)")"
fi
printf '"evidence":[%s],' "$ev_json"
printf '"next":%s,' "$(jstr "$next")"
printf '"contract_next":%s,' "$(jstr "$contract_next")"
printf '"answer":{"result":%s,"summary":%s}' "$(jstr "$result")" "$(jstr "$summary")"
printf '}\n'
exit 0
