#!/bin/bash
#Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
#SPDX-License-Identifier: MIT

# Usage: run.sh <component_location> [loop_label]
# Works from any directory: the shared hls-scripts package is found relative to this script,
# and a relative component_location is resolved before changing directory.
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
args=("$@")
if [ "${#args[@]}" -gt 0 ] && [ -d "${args[0]}" ]; then
  args[0]="$(cd "${args[0]}" && pwd)"
fi
cd "$here/../../hls-scripts" || exit 1
python3 -m hls_ii_violation.ii_violation_print "${args[@]}"
