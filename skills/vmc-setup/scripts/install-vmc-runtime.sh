#!/usr/bin/env bash
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
set -euo pipefail

die() {
  printf 'error: %s\n' "$1" >&2
  exit 1
}

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
skill_dir="$(cd "${script_dir}/.." && pwd)"

toolkit_root="${1:-}"
if [[ -z "${toolkit_root}" ]]; then
  dir="${script_dir}"
  while [[ "${dir}" != "/" ]]; do
    if [[ -f "${dir}/skills/vmc-setup/SKILL.md" ]]; then
      toolkit_root="${dir}"
      break
    fi
    dir="$(dirname "${dir}")"
  done
fi
[[ -n "${toolkit_root}" ]] || die "could not find a repo root containing skills/vmc-setup/SKILL.md"

runtime_root="${VMC_AGENTIC_TOOLKIT_HOME:-${HOME}/.vmc-agentic-toolkit}"
runtime_root="${runtime_root/#\~\//${HOME}/}"
bin_root="${runtime_root}/bin"

mkdir -p "${bin_root}" "${runtime_root}/logs"

install -m 0755 "${script_dir}/vmc-agent-start" "${bin_root}/vmc-agent-start"
install -m 0755 "${script_dir}/vmc-mcp-dispatch.py" "${bin_root}/vmc-mcp-dispatch.py"
ln -sfn "${bin_root}/vmc-mcp-dispatch.py" "${bin_root}/vmc-mcp-dispatch"

if [[ ! -f "${runtime_root}/profiles.json" ]]; then
  install -m 0644 "${skill_dir}/assets/profiles.template.json" "${runtime_root}/profiles.json"
  printf 'Seeded %s from the template. Update the paths before first use.\n' "${runtime_root}/profiles.json"
else
  printf 'Kept existing %s\n' "${runtime_root}/profiles.json"
fi

if [[ ! -f "${runtime_root}/config.json" ]]; then
  printf '{\n  "version": 1,\n  "toolkitRoot": "%s"\n}\n' "${toolkit_root}" > "${runtime_root}/config.json"
  printf 'Created %s\n' "${runtime_root}/config.json"
fi

if ! command -v uv >/dev/null 2>&1; then
  echo "Warning: uv is not on PATH. vmc-agent-start and vmc-mcp-dispatch.py start with '#!/usr/bin/env -S uv run --script' and need it. Install uv (https://docs.astral.sh/uv/) before using them." >&2
fi

cat <<EOF

Installed VMC runtime helpers:
  ${bin_root}/vmc-agent-start
  ${bin_root}/vmc-mcp-dispatch.py

Next steps:
  1. Edit ${runtime_root}/profiles.json with your MATLAB, VMC, and SATK paths.
  2. Do not add addpath or satk_initialize to MATLAB startup.m. Remove those
     lines if they are already there. SATK-2026.11.a or later with the
     Agentic Toolkit Installer does not need them for session-mode=auto.
  3. Point your Codex MCP config at:
       ${bin_root}/vmc-mcp-dispatch.py
     Or register the same dispatcher in Claude Code with:
       claude mcp add-json vmc-agentic-toolkit '{"command":"${bin_root}/vmc-mcp-dispatch.py","args":[]}' -s user
  4. Start a session with:
       ${bin_root}/vmc-agent-start <profile>
EOF
