<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# CIC Compiler mask query: with and without the skill

Date: 2026-11-03. Client `claude_code`, model `sonnet`. Prompt matches `tests/vmc-query-block-library/smoke`.

## Prompt

Sent as one message, output contract first:

````text
End your response with a ```json fenced block, after any other code
blocks, holding a JSON object of the form:
{"result": "success" | "failure",
 "summary": "<one or two sentences covering what you did and the key skill steps>"}

before i add the CIC Compiler block to my vitis model composer model, what mask parameters does it take and what is its exact library path? i don't want to guess at the names and get set_param errors. block names in this install don't always match the docs, so read them off the installed library rather than from memory.
````

## Without the skill

Same `claude -p` flags as the harness, a fresh `CLAUDE_CONFIG_DIR` seeded with auth only, no staged skills, and the VMC MCP dispatcher configured the way the harness configures it. Run under `bwrap` with empty directories over every host copy of the VMC skill text. No VMC skills or plugins loaded and no `Skill` call. 219 s, 15 turns.

What it got wrong:

- Returned the internal library path `xbsDSP_r4/CIC Compiler 4.0 ` instead of `XilinxModelComposer/HDL/DSP/AXI-S/CIC Compiler 4.0 `. An earlier unsandboxed baseline returned `xbsIndex/CIC Compiler 4.0 `.
- Spent most of its turns guessing library names (`xblocklib`, `xilinx_lib`, `xbsIndex_r4`) and walking the sparse index library before it found the block.
- Never mentioned `XilinxModelComposer` or the mask API by name, so both `mentions_library` and `mentions_mask` fail.

## With the skill

Run `ba9a7d76`, rep 0: PASS, retry 0, timeout 0, `skill_tool_call:vmc-query-block-library`. All three reps of that run passed (172 s, 162 s, 154 s). An earlier trio, `be509200`, passed two of three because the output-contract extractor took a fenced `model_edit` example JSON over the trailing result object; the contract now asks for the result in the last fenced block.
