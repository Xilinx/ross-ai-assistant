/* Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
 * SPDX-License-Identifier: MIT */
/* Application for Cortex-R5 #1 of the system project (Vitis standalone BSP):
 * a few globals and a short call chain before the idle loop. */
#include <stdint.h>

volatile uint32_t r5_counter;
volatile uint32_t r5_result;
volatile uint32_t r5_state;
volatile uint64_t r5_magic = 0x5AA55AA5C0DEC0DEull;
uint32_t r5_table[8] = {1, 1, 2, 3, 5, 8, 13, 21};

__attribute__((noinline)) uint32_t r5_mix(uint32_t v, uint32_t k)
{
    return (v << 3) ^ k;
}

__attribute__((noinline)) uint32_t r5_step(int idx)
{
    return r5_mix(r5_table[idx & 7], (uint32_t)idx);
}

int main(void)
{
    uint32_t acc = 0;

    for (int i = 0; i < 8; i++)
        acc += r5_step(i);
    r5_result = acc;
    r5_state = 1;

    while (1)
        r5_counter++;
}
