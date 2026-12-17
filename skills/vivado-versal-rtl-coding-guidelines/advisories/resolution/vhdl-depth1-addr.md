<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# VRDA-S8: VHDL address width that collapses to a null range for depth 1

**Severity:** LOW | **Category:** Coding style | **Detected by:** `scan_rtl.py` rule `s8_vhdl_depth1_addr`

## Root Cause

`ceil(log2(real(DEPTH)))` is 0 when DEPTH is 1, so an address declared as
`(width - 1 downto 0)` becomes `(-1 downto 0)`, a null range. Synthesis then
trims the address entirely; the memory still elaborates, but any logic that
relies on the address port (or a later change to a larger depth through a
generic) behaves unexpectedly. Clamping the width to at least 1 keeps a
real address bit.

## Detection

The scanner flags `ceil(log2(real(X)))`, `clogb2(X-1)` and `log2ceil(X)`
address widths in VHDL when X defaults to 1 or is mapped to 1 somewhere in
the design, and the expression has no `maximum(1, ...)` clamp.

## Before

```vhdl
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use ieee.math_real.all;

entity line_fifo is
  generic (
    DEPTH : positive := 1;
    WIDTH : positive := 16
  );
  port (
    clk  : in  std_logic;
    we   : in  std_logic;
    addr : in  unsigned(integer(ceil(log2(real(DEPTH)))) - 1 downto 0);
    din  : in  std_logic_vector(WIDTH - 1 downto 0);
    dout : out std_logic_vector(WIDTH - 1 downto 0)
  );
end entity;

architecture rtl of line_fifo is
  type mem_t is array (0 to DEPTH - 1) of std_logic_vector(WIDTH - 1 downto 0);
  signal mem : mem_t;
begin
  process (clk)
  begin
    if rising_edge(clk) then
      if we = '1' then
        mem(to_integer(addr)) <= din;
      end if;
      dout <= mem(to_integer(addr));
    end if;
  end process;
end architecture;
```

## After

```vhdl
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use ieee.math_real.all;

entity line_fifo is
  generic (
    DEPTH : positive := 1;
    WIDTH : positive := 16
  );
  port (
    clk  : in  std_logic;
    we   : in  std_logic;
    addr : in  unsigned(maximum(1, integer(ceil(log2(real(DEPTH))))) - 1 downto 0);
    din  : in  std_logic_vector(WIDTH - 1 downto 0);
    dout : out std_logic_vector(WIDTH - 1 downto 0)
  );
end entity;

architecture rtl of line_fifo is
  type mem_t is array (0 to DEPTH - 1) of std_logic_vector(WIDTH - 1 downto 0);
  signal mem : mem_t;
begin
  process (clk)
  begin
    if rising_edge(clk) then
      if we = '1' then
        mem(to_integer(addr)) <= din;
      end if;
      dout <= mem(to_integer(addr));
    end if;
  end process;
end architecture;
```

`maximum` on integers requires VHDL-2008; for VHDL-93 use a small function
that returns 1 when its argument is 0.

## Validation

```tcl
set target {line_fifo}   ;# memory or instance from the finding
foreach p [get_ports -quiet addr*] { puts $p }
set cells [get_cells -hier -quiet -filter "NAME =~ *${target}*"]
puts "Cells for $target: [llength $cells]"
if {[llength $cells]} { report_utilization -cells $cells }
```

Synthesize with DEPTH = 1 and confirm the address port is kept.

## References

- UG901, *Vivado Design Suite User Guide: Synthesis*: RAM HDL coding techniques (VHDL)
