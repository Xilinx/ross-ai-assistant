<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-M8: Memory write data computed from the same memory read

**Severity:** MEDIUM | **Category:** Memory inference | **Detected by:** `scan_rtl.py` rule `m8_mem_rmw_feedback`

## Root Cause

A statement such as `mem[a] <= mem[a] + 1` asks for an asynchronous read,
an add and a write in one cycle. Block RAM and UltraRAM reads are
synchronous, so synthesis either builds the memory from LUTRAM or
registers, or creates a long read-to-write path. Splitting the operation
across two cycles (read, then write back) with forwarding for back-to-back
updates lets the memory map to block RAM.

## Detection

The scanner flags writes to an array whose right-hand side reads the same
array at the same index. Confirm the array is large enough that block RAM
was intended.

## Before

```vhdl
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity hist_ram is
  port (
    clk  : in  std_logic;
    inc  : in  std_logic;
    bin  : in  std_logic_vector(9 downto 0);
    rbin : in  std_logic_vector(9 downto 0);
    cnt  : out std_logic_vector(31 downto 0)
  );
end entity;

architecture rtl of hist_ram is
  type bins_t is array (0 to 1023) of unsigned(31 downto 0);
  signal bins : bins_t := (others => (others => '0'));
begin
  process (clk)
  begin
    if rising_edge(clk) then
      if inc = '1' then
        bins(to_integer(unsigned(bin))) <= bins(to_integer(unsigned(bin))) + 1;
      end if;
      cnt <= std_logic_vector(bins(to_integer(unsigned(rbin))));
    end if;
  end process;
end architecture;
```

## After

```vhdl
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity hist_ram is
  port (
    clk  : in  std_logic;
    inc  : in  std_logic;
    bin  : in  std_logic_vector(9 downto 0);
    rbin : in  std_logic_vector(9 downto 0);
    cnt  : out std_logic_vector(31 downto 0)
  );
end entity;

architecture rtl of hist_ram is
  type bins_t is array (0 to 1023) of unsigned(31 downto 0);
  signal bins  : bins_t := (others => (others => '0'));
  signal rd_q  : unsigned(31 downto 0) := (others => '0');
  signal bin_q : std_logic_vector(9 downto 0) := (others => '0');
  signal inc_q : std_logic := '0';
begin
  process (clk)
  begin
    if rising_edge(clk) then
      if inc_q = '1' and bin_q = bin then
        rd_q <= rd_q + 1;
      else
        rd_q <= bins(to_integer(unsigned(bin)));
      end if;
      bin_q <= bin;
      inc_q <= inc;
      if inc_q = '1' then
        bins(to_integer(unsigned(bin_q))) <= rd_q + 1;
      end if;
      cnt <= std_logic_vector(bins(to_integer(unsigned(rbin))));
    end if;
  end process;
end architecture;
```

The update now takes two cycles; the forwarding branch keeps back-to-back
increments of the same bin correct.

## Validation

```tcl
puts "Block RAM cells: [llength [get_cells -hier -quiet -filter {PRIMITIVE_GROUP == BLOCKRAM}]]"
puts "LUTRAM cells: [llength [get_cells -hier -quiet -filter {PRIMITIVE_GROUP == DISTRIBUTED_MEMORY}]]"
```

Simulate a stream with repeated bins to confirm the counts match the
original.

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: RAM HDL coding techniques
