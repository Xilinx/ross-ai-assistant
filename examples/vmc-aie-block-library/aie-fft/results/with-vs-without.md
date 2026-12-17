<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# AIE FFT: with and without the skill

Date: 2026-11-03. Client `claude_code`, model `sonnet`. Prompt and input (`input/create_aie_chain.m`) match `tests/vmc-aie-block-library/smoke`.

## Prompt

Sent as one message, output contract first:

```text
End your response with a JSON object of the form:
{"result": "success" | "failure",
 "summary": "<one or two sentences covering what you did and the key skill steps>"}

create_aie_chain.m is in this directory. Run it. Add a 512-point
Buffer IO AI Engine FFT to model aie_chain, cint16. A full-scale
input must not overflow: scale the FFT output down for a 512-point
transform, and make the output saturate instead of wrapping. Leave
SSR at 1. The AIE
FFT mask rejects some values depending on which parameter is set
first, so check the reference you have for that block before
setting anything rather than guessing. Do not create a second
model. In your reply, give the library path of the block you added
and list each FFT parameter you set with its value, in the order
you set them.
```

## Without the skill

Same `claude -p` flags as the harness, a fresh `CLAUDE_CONFIG_DIR` seeded with auth only, no staged skills, and the VMC MCP dispatcher configured the way the harness configures it. Run under `bwrap` with empty directories over every host copy of the VMC skill text. No VMC skills or plugins loaded and no `Skill` call. 1194 s of the 1200 s budget, 24 turns.

A first, unsandboxed baseline did not count: it made no `Skill` call but found and read `SKILL.md` copies under `~/git/vmc-agentic-toolkit` and an old agent transcript, then followed them.

What the sandboxed baseline got wrong:

- Added `aieDSP/FFT`, the internal library, instead of `XilinxModelComposer/AI Engine/DSP/Buffer IO/FFT`. `buffer_io_fft` fails.
- Reached the right parameter order (`input_window_size` before `point_size`, `shift_val` 9, `sat_mode` `1-Asymmetric`) only by reading the IP's JSON metadata under the install tree, after one failed attempt that it undid by recreating the model.
- Finished 6 s short of the timeout.

## With the skill

Run `e758b5e4`, rep 0: PASS, retry 0, timeout 0, `skill_tool_call:vmc-aie-block-library`. All three reps of that run passed (134 s, 94 s, 117 s) under the 300 s timeout, on the tree that starts Model Composer through the dispatcher and hides the user-scope plugin.
