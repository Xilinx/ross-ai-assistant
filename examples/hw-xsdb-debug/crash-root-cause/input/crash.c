/* Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
 * SPDX-License-Identifier: MIT */
/* Bare-metal sensor loop for the Vitis standalone BSP on a ZynqMP A53 (DDR, BSP MMU table). */
#include <stdint.h>

struct sensor {
    uint32_t id;
    uint16_t gain;
    uint8_t  flags;
    int32_t  offset;
    char     name[8];
};

volatile uint32_t buffer[32];
volatile uint64_t big = 0x0123456789ABCDEFull;
uint32_t table[16] = {2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53};
struct sensor sensors[3] = {
    {101, 3, 5, -40, "temp"},
    {102, 7, 2, 12, "volt"},
    {103, 1, 0, 0, "curr"},
};
volatile uint32_t counter;
volatile uint32_t result;
volatile uint32_t reload_requested;
volatile uint32_t state;

/* Address of the sensor front end's calibration block. */
#define CALIB_BLOCK_ADDR 0x120000000ULL

__attribute__((noinline)) uint32_t scale(uint32_t v, uint16_t g)
{
    return v * g;
}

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

__attribute__((noinline)) void load_calibration(void)
{
    volatile uint32_t *p = (volatile uint32_t *)(uintptr_t)CALIB_BLOCK_ADDR;
    result = *p;
}

int main(void)
{
    uint32_t acc = 0;

    for (int i = 0; i < 16; i++)
        acc += process(i);
    result = acc;
    state = 1;

    while (1) {
        counter++;
        if (reload_requested)
            load_calibration();
    }
}
