<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# FIR chain: with and without the skill

Date: 2026-11-03. Client `claude_code`, model `sonnet`. Prompt and input (`input/create_fir_dut.m`) match `tests/vmc-hdl-block-library/smoke`.

## Prompt

Sent as one message, output contract first, then the body of `prompt.md`:

```text
End your response with a JSON object of the form:
{"result": "success" | "failure",
 "summary": "<one or two sentences covering what you did and the key skill steps>"}

create_fir_dut.m creates an empty model named fir_dut. Run it, then
build an FPGA design in that model with the Model Composer HDL
blocks. ...
```

## Without the skill

Same `claude -p` flags as the harness, a fresh `CLAUDE_CONFIG_DIR` seeded with auth only, no staged skills, and the VMC MCP dispatcher configured the way the harness configures it. Run under `bwrap` with empty directories over every host copy of the VMC skill text. No VMC skills or plugins loaded and no `Skill` call. 378 s, 33 turns.

What it got wrong:

- Placed `xbsIndex_r4/ System Generator`, the legacy token, as the "Model Composer Hub". There is no `fir_dut/Vitis Model Composer Hub`, so the mandatory `hub_block_present` check fails.
- Linked the coefficients with `coeff_source` `on`, the dialog route that does not check the FDATool design is FIR, instead of `coefficientvector` `xlfda_numerator([bdroot, '/FDATool'])`. Its reply said there was no coefficient expression.
- Used internal sub-library paths (`hdlBasic/...`, `hdlUtilities/FDATool`) instead of `XilinxModelComposer/HDL/...`.

The Gateway In period, `1/100e6`, was correct.

## With the skill

Run `2a330997`, rep 0: PASS, retry 0, timeout 0, `skill_tool_call:vmc-hdl-block-library`. All three reps of that run passed (371 s, 292 s, 284 s) under the 600 s timeout.
