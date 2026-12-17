<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-S1: Counter increment placed after the wrap check instead of in else

**Severity:** MEDIUM | **Category:** Coding style | **Detected by:** `scan_rtl.py` rule `s1_counter_after_if`

## Root Cause

In a clocked process the last assignment wins. Writing the wrap check
first and an unconditional increment after it still behaves like a wrap
counter only because the later assignment overrides the earlier one in
some cycles and not others, and synthesis must build that priority as
extra multiplexing in front of the adder. On Versal this pattern produces
noticeably more LUTs and logic levels than the same counter coded with
`else`.

## Detection

The scanner flags a wrap check (`if cnt = MAX then cnt <= ...; end if;`)
followed directly by `cnt <= cnt + 1;` (VHDL), and the Verilog equivalent.
Confirm the increment is meant to happen only when the counter does not
wrap; as written, the wrap assignment never takes effect.

## Before

```vhdl
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity line_counter is
  generic (MAX_COUNT : natural := 1079);
  port (
    clk  : in  std_logic;
    line : out unsigned(10 downto 0)
  );
end entity;

architecture rtl of line_counter is
  signal cnt : unsigned(10 downto 0) := (others => '0');
begin
  process (clk)
  begin
    if rising_edge(clk) then
      if cnt = MAX_COUNT then
        cnt <= (others => '0');
      end if;
      cnt <= cnt + 1;
    end if;
  end process;
  line <= cnt;
end architecture;
```

## After

```vhdl
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity line_counter is
  generic (MAX_COUNT : natural := 1079);
  port (
    clk  : in  std_logic;
    line : out unsigned(10 downto 0)
  );
end entity;

architecture rtl of line_counter is
  signal cnt : unsigned(10 downto 0) := (others => '0');
begin
  process (clk)
  begin
    if rising_edge(clk) then
      if cnt = MAX_COUNT then
        cnt <= (others => '0');
      else
        cnt <= cnt + 1;
      end if;
    end if;
  end process;
  line <= cnt;
end architecture;
```

## Validation

```tcl
set target {line_counter}   ;# counter signal from the finding
set cells [get_cells -hier -quiet -filter "NAME =~ *${target}*"]
puts "Cells for $target: [llength $cells]"
if {[llength $cells]} { report_utilization -cells $cells }
report_design_analysis -logic_level_distribution
```

Simulate across the wrap point: the Before code never returns to zero at
MAX_COUNT, so confirm the intended sequence first.

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: HDL coding techniques (counters)
