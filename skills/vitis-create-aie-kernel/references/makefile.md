<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Create Kernel Makefile

This reference describes how to create the Makefile required for an AI Engine kernel

## Workflow Steps

1. Create Default Makefile

## Create Default Makefile

* Create the Makefile for a specific part that will be specified by the user. 
* Some example part names are `xcvc1902-vsva2197-2MP-e-S` and `xcve2802-vsvh1760-2MP-e-S`. 
* Assume part name specified by the user is USER_PART.

Create `Makefile` using the template below where KERNEL refers to the name of the AI Engine kernel.

Notes on the template:
* The template has no `DSPLIB_ROOT`. Step 0 (`references/library-overlap.md`) decides: add the library block below only when the user chose to write a custom kernel that reuses Vitis DSP/Solver Library headers. Otherwise, do not add it, and do not leave `DSPLIB_ROOT` references in the Makefile.
* `SHELL` and `.SHELLFLAGS` make a failing `v++` or simulator fail the `make` target even though the output is piped through `tee`.
* The x86 flow builds into `Work_x86` and removes its archive, so `make` (hw, `Work`) and `make x86com` never mask each other.
* `x86simulator` exits 0 on a deadlock (for example when an input file is too short), so the `x86sim` target fails if the log reports one.
* The Vitis tools must be on the `PATH`. A Makefile cannot source `settings64.sh` into the caller's shell, so the compile
  and simulation targets first run `check-env`, which stops with a message when `v++` is missing. Either source the
  Vitis `settings64.sh` before `make`, or pass `VITIS_SETTINGS=<install>/Vitis/<version>/settings64.sh` and the targets source it themselves.
* `clean` also removes `AIESim_FIFO_Guidance.json`, which `make sim` writes after `make all SIM_FIFO=true`.

```
SHELL             := /bin/bash
.SHELLFLAGS       := -o pipefail -c
SIM_FIFO          := false
MY_APP            := KERNEL_app
MY_SOURCES        := ${MY_APP}.cpp KERNEL_graph.h KERNEL.hpp KERNEL.cpp
PART_USE          := USER_PART
CHECK_FIFO        := --aie.evaluate-fifo-depth --aie.Xrouter=disablePathBalancing
VITIS_SETTINGS    ?=
SETUP             := $(if ${VITIS_SETTINGS},source ${VITIS_SETTINGS} &&,)
AIE_OUTPUT := libadf.a
AIE_FLAGS :=	--part=${PART_USE} ${MY_APP}.cpp --aie.output-archive=${AIE_OUTPUT}
AIE_FLAGS :=    ${AIE_FLAGS} --aie.constraints=${MY_APP}.aiecst
AIE_SIM_FLAGS :=    --hang-detect-time=500000 --display-run-interval=1000

ifeq (${SIM_FIFO}, true)
	AIE_FLAGS := ${AIE_FLAGS} ${CHECK_FIFO}
endif

.PHONY: all clean check-env x86com x86sim sim profile trace

all:		${AIE_OUTPUT}

check-env:
	@${SETUP} command -v v++ >/dev/null || { echo "v++ not found: source <Vitis install>/settings64.sh or run make VITIS_SETTINGS=<path>/settings64.sh"; exit 1; }

${AIE_OUTPUT}:	${MY_SOURCES} | check-env
	${SETUP} v++ --compile --config aie.cfg --mode aie --target=hw ${AIE_FLAGS} |& tee log

x86com: check-env
	${SETUP} v++ --compile --config aie.cfg --mode aie --target=x86sim ${AIE_FLAGS} --work_dir=./Work_x86 |& tee log
	rm -f ${AIE_OUTPUT}

sim: check-env
	${SETUP} aiesimulator ${AIE_SIM_FLAGS} |& tee -a log

x86sim: check-env
	${SETUP} x86simulator --pkg-dir=./Work_x86 |& tee -a log
	! grep -q "Detected deadlock" log

profile: check-env
	${SETUP} aiesimulator ${AIE_SIM_FLAGS} --online -wdb -text --profile |& tee -a log

trace: check-env
	${SETUP} aiesimulator ${AIE_SIM_FLAGS} --online -wdb -text |& tee -a log

clean:
	rm -rf log x86simulator_output aiesimulator_output .AIE_SIM_CMD_LINE_OPTIONS .Xil AIESim_FIFO_Guidance.json
	rm -rf Work Work_x86 ${AIE_OUTPUT} *.log *.wcfg *.wdb *.csv sol.db function_wdb_dir trdata.aiesim vfs_work
	rm -rf pl_sample_counts throughput_info.json .Xil ISS_RPC_SERVER_PORT
```

## Variant: kernel reuses DSP Library headers

Only when the user chose this in step 0. Get the library root (the directory that contains `L1/` and `L2/`, for
example `<Vitis_Libraries>/dsp`) from the user or from the `get-vitis-library` skill. Add this block before
`AIE_OUTPUT`, and put `${DSPLIB_OPTS}` first in `AIE_FLAGS` (`AIE_FLAGS := ${DSPLIB_OPTS} --part=${PART_USE} ...`):

```
DSPLIB_ROOT ?=
ifeq ($(strip ${DSPLIB_ROOT}),)
$(error DSPLIB_ROOT is not set. Run: make DSPLIB_ROOT=<Vitis_Libraries>/dsp)
endif
DSPLIB_OPTS := --include=${DSPLIB_ROOT}/L2/include/aie \
               --include=${DSPLIB_ROOT}/L1/include/aie \
               --include=${DSPLIB_ROOT}/L1/src/aie
```

For `clean`, the `ifeq` must not stop it: wrap the block in `ifneq ($(MAKECMDGOALS),clean)` ... `endif`.
