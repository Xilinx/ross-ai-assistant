/* Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
 * SPDX-License-Identifier: MIT */
/* Firmware for the Vitis standalone BSP on a ZynqMP A53 (DDR, BSP MMU table).
 * Three builds from this file differ only in -D options: FW_MODE sets the
 * initial value of mode, FW_SETTLE overrides settle's count. */
#include <stdint.h>

#ifndef FW_MODE
#define FW_MODE 0
#endif
#ifndef FW_SETTLE
#define FW_SETTLE (mode == 1 ? 7 : 8)
#endif

/* UART0 (Cadence): Channel_sts bit 1 REMPTY */
#define UART0_BASE 0xFF000000UL
#define UART_STATUS (UART0_BASE + 0x2C)
#define UART_RX_EMPTY (1U << 1)
#define UART_DATA (UART0_BASE + 0x30)
#define REG(a) (*(volatile uint32_t *)(uintptr_t)(a))

volatile uint32_t mode = FW_MODE;
volatile uint32_t ticks;
volatile uint32_t result;
uint32_t samples[8] = {3, 1, 4, 1, 5, 9, 2, 6};

__attribute__((noinline)) uint32_t checksum(void)
{
    uint32_t s = 0;

    for (int i = 0; i < 8; i++)
        s += samples[i] * samples[i];
    return s;
}

__attribute__((noinline)) void settle(uint32_t n)
{
    for (uint32_t i = n; i != 0; i -= 2)
        ticks++;
}

__attribute__((noinline)) uint32_t read_byte(void)
{
    while (REG(UART_STATUS) & UART_RX_EMPTY)
        ticks++;
    return REG(UART_DATA) & 0xFF;
}

int main(void)
{
    uint32_t r = checksum();

    settle(FW_SETTLE);
    if (mode == 2)
        r += read_byte();
    r += ticks;
    result = r;
    return (int)r;
}
