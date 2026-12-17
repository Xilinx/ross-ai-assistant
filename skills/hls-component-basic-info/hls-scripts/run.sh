#!/bin/bash
#Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
#SPDX-License-Identifier: MIT

cd ../../hls-scripts
./run_python.sh -m hls_component_basic_info.component_basic_info_print "$1"
