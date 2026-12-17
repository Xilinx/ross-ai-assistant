/* Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
 * SPDX-License-Identifier: MIT */
/* entry, stack, and an EL1 vector table that records the exception in globals then parks in fault_spin */
.section .text.start
.global _start
_start:
  ldr x0, =stack_top
  mov sp, x0
  ldr x0, =vectors
  msr vbar_el1, x0
  isb
  bl main
1: b 1b

.balign 2048
vectors:
.rept 16
  b exc_entry
  .balign 128
.endr
exc_entry:
  mrs x1, esr_el1
  ldr x0, =fault_esr
  str w1, [x0]
  mrs x1, far_el1
  ldr x0, =fault_far
  str x1, [x0]
  mrs x1, elr_el1
  ldr x0, =fault_elr
  str x1, [x0]
.global fault_spin
fault_spin:
  b fault_spin
