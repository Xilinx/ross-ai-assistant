/* Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
 * SPDX-License-Identifier: MIT */
/* Small bare-metal program for a first XSDB debug session on the QEMU ZCU102 model
 * (Cortex-A53, starts at EL1, MMU off). */
#include <stdint.h>

struct sensor {
    uint32_t id;
    uint16_t gain;
    uint8_t  flags;
    int32_t  offset;
    char     name[8];
};

volatile uint32_t counter;                 /* main loop iterations */
volatile uint32_t seed = 0x1234ABCD;       /* LFSR state, advanced every iteration */
uint32_t table[16] = {2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53};
volatile uint8_t  bytes[8] = {0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88};
volatile uint16_t half = 0xBEEF;
volatile uint64_t big = 0x0123456789ABCDEFull;
struct sensor sensors[3] = {
    {101, 3, 0x5, -40, "temp"},
    {102, 7, 0x2, 12, "volt"},
    {103, 1, 0x0, 0, "curr"},
};
volatile int32_t  state;                   /* 0 init, 1-4 running phases, 9 unlocked */
volatile uint32_t result;                  /* sum of process(0..15) */
volatile uint32_t trigger_fault;           /* set non-zero to make the loop take a data abort */
volatile uint32_t magic;                   /* 0xC0FFEE unlocks state 9 */
volatile uint32_t unlocked_count;
volatile uint32_t fault_esr;
volatile uint64_t fault_far, fault_elr;
volatile uint32_t buffer[32];              /* scratch area for memory items */

__attribute__((noinline)) uint32_t scale(uint32_t v, uint16_t g) { return v * g; }

__attribute__((noinline)) uint32_t calibrate(struct sensor *s, uint32_t raw)
{
    uint32_t scaled = scale(raw, s->gain);
    return scaled + (uint32_t)s->offset;
}

__attribute__((noinline)) uint32_t process(int idx)
{
    uint32_t raw = table[idx];
    return calibrate(&sensors[idx % 3], raw);
}

__attribute__((noinline)) uint32_t lfsr_step(uint32_t x)
{
    uint32_t bit = ((x >> 0) ^ (x >> 10) ^ (x >> 30) ^ (x >> 31)) & 1u;
    return (x >> 1) | (bit << 31);
}

__attribute__((noinline)) void do_fault(void)
{
    /* Beyond the A53's 40-bit physical address range: a data abort (address size
     * fault). */
    volatile uint32_t *p = (volatile uint32_t *)0x0000100000000000ull;
    result = *p;
}

__attribute__((noinline)) void on_unlock(void) { unlocked_count++; }

int main(void)
{
    uint32_t acc = 0;
    for (int i = 0; i < 16; i++)
        acc += process(i);
    result = acc;
    state = 1;
    while (1) {
        counter++;
        seed = lfsr_step(seed);
        if ((counter & 0xff) == 0 && state != 9)
            state = (state % 4) + 1;
        if (trigger_fault)
            do_fault();
        if (magic == 0xC0FFEE && state != 9) {
            state = 9;
            on_unlock();
        }
    }
}
