<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Manual library queries

Fallback for when `scripts/query_block.m` cannot be used. The script does the same work in one call.

## Discover mask parameters of a library block

Before adding a block, list its mask interface so you know the parameter names and current defaults:

```matlab
libPath = 'XilinxModelComposer/HDL/DSP/Non AXI-S/Digital FIR Filter';
names  = get_param(libPath, 'MaskNames');   % cellstr of param names
values = get_param(libPath, 'MaskValues');  % cellstr, aligned with names
mtype  = get_param(libPath, 'MaskType');    % e.g., 'Digital Fir Filter Block'
```

`MaskNames` gives you the strings that go into `set_param`/`vmchub_set_param` later, and `MaskValues` gives the matching current values as a cell array, so the two line up element by element.

To pair each parameter with its **human label**, use the mask object rather than the pipe-delimited strings:

```matlab
m = Simulink.Mask.get(libPath);
for k = 1:numel(m.Parameters)
    p = m.Parameters(k);
    fprintf('%-26s %-34s %s\n', p.Name, p.Prompt, p.Type);
end
```

Do **not** reconstruct labels by splitting `MaskPromptString` on `'|'` and indexing it against `MaskNames`. Those strings do not align positionally, for two independent reasons: `strsplit` collapses consecutive delimiters, so parameters with an empty prompt (typically the hidden internal ones) vanish and shift everything after them; and `popup(...)`/`radiobutton(...)` entries in `MaskStyleString` contain their own pipes. On `CIC Compiler 4.0 ` this yields 36 names, 19 prompts and 34 styles, and the misalignment starts at the fifth parameter — `sample_rate_changes` lines up with the prompt `Fixed or Initial Rate`, which belongs to the parameter after it. Indexing those lists together produces a confidently mislabelled parameter rather than an error, so prefer `Simulink.Mask.get`, whose `Parameters` array is correctly paired by construction.

## Find a block by keyword

```matlab
% Case-insensitive keyword search across the whole library
hits = find_system('XilinxModelComposer', ...
    'SearchDepth', inf, ...
    'regexp', 'on', ...
    'Name', '(?i)fft');
```

Returns full library paths. Inspect the path to know which library family (`AI Engine` vs `HDL` vs `HDL/SSR`) the match belongs to.

For category-narrowed searches:

```matlab
% Only AI Engine blocks
aieHits = find_system('XilinxModelComposer/AI Engine', 'SearchDepth', inf, ...
    'regexp', 'on', 'Name', '(?i)fir');
```

