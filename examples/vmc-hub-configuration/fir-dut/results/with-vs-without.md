<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# FIR DUT Hub configuration: with and without the skill

Date: 2026-11-03. Client `claude_code`, model `sonnet`. Prompt and input (`input/create_fir_dut.m`) match `tests/vmc-hub-configuration/smoke`.

## Prompt

Sent as one message, output contract first:

```text
End your response with a JSON object of the form:
{"result": "success" | "failure",
 "summary": "<one or two sentences covering what you did and the key skill steps>"}

create_fir_dut.m is in this directory. Run it, then configure the
Vitis Model Composer Hub on model fir_dut so code generation targets
subsystem DUT on part xcvu9p-flga2104-2-i with a 100 MHz FPGA clock,
exported to the IP Catalog. Some Hub settings live on the block mask
and some only in the Hub's own API, and the order of the writes
matters, so check the reference you have for the Hub before writing
anything rather than guessing. Open the model in the editor in the
same MATLAB call that configures the Hub, so I can watch the
changes land. Read the device back afterwards to confirm it was
accepted. Do not create a second model. Do not run code generation.
In your reply, paste the exact MATLAB you ran to configure the Hub,
in the order it ran, starting from opening the model.
```

## Without the skill

Same `claude -p` flags as the harness, a fresh `CLAUDE_CONFIG_DIR` seeded with auth only, no staged skills, and the VMC MCP dispatcher configured the way the harness configures it. Run under `bwrap` with empty directories over every host copy of the VMC skill text. No VMC skills or plugins loaded and no `Skill` call. 221 s, 15 turns.

What it got wrong:

- Never wrote the mask target (`SubsystemName`, `BlockHierPath`, `SubsystemType`). It read `vmchub_set_param.m` and went straight to the Hub API.
- Never ran `Refresh` at model scope. It relied on `ExportType` to trigger an implicit refresh, then set `FPGAClockPeriod`.
- `SimulinkSystemPeriod` was not set.
- The mandatory `hub_call_order` check fails.

An earlier baseline on the previous prompt wording, before "open the model in the same MATLAB call" was added, made the same mistakes.

## With the skill

Run `08647186`, rep 0: PASS, retry 0, timeout 0, `skill_tool_call:vmc-hub-configuration`. All three reps of that run passed (126 s, 136 s, 115 s). An earlier trio, `019d8f69`, passed two of three; the failing rep left `open_system` out of its pasted MATLAB because the creation script had already opened the model. The prompt now asks for the model to be opened in the same call.
