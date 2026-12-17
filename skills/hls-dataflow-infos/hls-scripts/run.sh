#!/bin/bash
#Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
#SPDX-License-Identifier: MIT

[ $# -eq 1 ] && { [ -f "$1/vitis-comp.json" ] || [ -f "$1/hls_config.cfg" ]; } || { echo "Usage: run.sh <component_location> (folder containing vitis-comp.json or hls_config.cfg)" >&2; exit 2; }
cd ../../hls-scripts
./run_python.sh -m hls_dataflow.dataflow_info_print "$1"
