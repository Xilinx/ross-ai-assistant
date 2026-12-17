#!/usr/bin/env bash
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
set -euo pipefail

die() {
  printf 'error: %s\n' "$1" >&2
  exit 1
}

if [[ $# -gt 1 ]]; then
  printf 'usage: %s [TOOLKIT_ROOT]\n' "$(basename "${BASH_SOURCE[0]}")" >&2
  die "expected at most one argument, got $#"
fi

# Walk up from this script until a directory contains skills/vmc-setup/SKILL.md.
find_toolkit_root() {
  local dir="$1"
  while [[ "${dir}" != "/" ]]; do
    if [[ -f "${dir}/skills/vmc-setup/SKILL.md" ]]; then
      printf '%s\n' "${dir}"
      return 0
    fi
    dir="$(dirname "${dir}")"
  done
  return 1
}

toolkit_root="${1:-}"
if [[ -z "${toolkit_root}" ]]; then
  toolkit_root="$(find_toolkit_root "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)")" ||
    die "could not find a repo root containing skills/vmc-setup/SKILL.md"
fi

[[ -d "${toolkit_root}" ]] || die "toolkit root does not exist: ${toolkit_root}"
skills_src="${toolkit_root}/skills"
[[ -d "${skills_src}" ]] || die "missing skills directory: ${skills_src}"

skill_dirs=()
while IFS= read -r skill_dir; do
  skill_dirs+=("${skill_dir}")
done < <(find "${skills_src}" -mindepth 1 -maxdepth 1 -type d -name 'vmc-*' | sort)

if [[ ${#skill_dirs[@]} -eq 0 ]]; then
  die "found no skills/vmc-* directories under ${toolkit_root}"
fi

for skill_dir in "${skill_dirs[@]}"; do
  [[ -f "${skill_dir}/SKILL.md" ]] || die "missing SKILL.md in ${skill_dir}"
done

skills_root="${HOME}/.agents/skills"
if ! mkdir -p "${skills_root}" 2>/dev/null; then
  skills_root="${HOME}/.copilot/skills"
  mkdir -p "${skills_root}" || die "cannot create a skills directory under ${HOME}"
fi

for skill_dir in "${skill_dirs[@]}"; do
  target="${skills_root}/$(basename "${skill_dir}")"
  if [[ -e "${target}" && ! -L "${target}" ]]; then
    die "${target} already exists and is not a symlink; move or delete it yourself, then re-run"
  fi
done

for skill_dir in "${skill_dirs[@]}"; do
  link_name="$(basename "${skill_dir}")"
  ln -sfn "${skill_dir}" "${skills_root}/${link_name}"
  printf 'Linked %s -> %s\n' "${skills_root}/${link_name}" "${skill_dir}"
done

printf '\nLinked %d skills into %s\n' "${#skill_dirs[@]}" "${skills_root}"
