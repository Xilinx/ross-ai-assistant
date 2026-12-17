# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
# Build demo.elf with the Vitis aarch64 bare-metal GCC. After
# `source <vitis-install>/settings64.sh` the compiler is on PATH:
#   make
GCC ?= aarch64-none-elf-gcc
demo.elf: start.S main.c link.ld
	$(GCC) -g -O0 -mgeneral-regs-only -nostdlib -ffreestanding -T link.ld start.S main.c -o $@
