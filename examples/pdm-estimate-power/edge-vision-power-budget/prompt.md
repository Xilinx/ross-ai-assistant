<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Power estimate from a product brief

Open the folder that contains `input/` as your working folder, then give the assistant this
prompt:

```
Read `input/PRODUCT-BRIEF.md` as the requirements and generate a power estimate for this usecase. I want the interactive dashboard as well.
```

The assistant confirms the exact device, lists the requirements it understood and asks you to
confirm them, then builds the model in PDM. If you would rather not be asked, add this line:

```
Do not ask me questions; use the defaults for anything the brief does not state, and list them in the report.
```
