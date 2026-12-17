#!/usr/bin/env bash
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
#
# run_python.sh <python args...> -- run the HLS helper scripts with a Python
# new enough for them: 3.9+ (hls_common/vitis_comp_getter.py evaluates
# cast(dict[str, Any], ...) at runtime, which fails on 3.7/3.8).
# Tries, in order: python3 on PATH; python3.13 ... python3.9 on PATH (e.g.
# /usr/bin/python3.11 on RHEL 8); the Python bundled with Vitis under
# $XILINX_VITIS or $XILINX_HLS (tps/lnx64/python-3*, which needs its own lib/
# on LD_LIBRARY_PATH). Otherwise prints what to do instead of a SyntaxError.
# (RHEL 8: python3 is 3.6, even after sourcing Vitis settings64.sh.)

new_enough() { "$@" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; }

if command -v python3 >/dev/null 2>&1 && new_enough python3; then
    exec python3 "$@"
fi
for v in 13 12 11 10 9; do
    if command -v "python3.$v" >/dev/null 2>&1 && new_enough "python3.$v"; then
        exec "python3.$v" "$@"
    fi
done

IFS=: read -r -a roots <<< "${XILINX_VITIS:-}:${XILINX_HLS:-}"
for root in "${roots[@]}"; do
    [ -d "$root/tps/lnx64" ] || continue
    for py in $(ls -d "$root"/tps/lnx64/python-3*/bin/python3 2>/dev/null | sort -rV); do
        lib="${py%/bin/python3}/lib"
        if LD_LIBRARY_PATH="$lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" new_enough "$py"; then
            export LD_LIBRARY_PATH="$lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
            exec "$py" "$@"
        fi
    done
done

echo "ERROR: the HLS helper scripts need Python 3.9 or newer, but python3 is" \
     "$(python3 --version 2>&1 || echo 'not found'). Put a newer python3 first on" \
     "PATH, or source Vitis settings64.sh so the Python bundled with Vitis can be used." >&2
exit 1
