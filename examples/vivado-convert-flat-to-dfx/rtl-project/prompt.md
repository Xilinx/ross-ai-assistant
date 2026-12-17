<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->
# Convert a Flat RTL Project to DFX: Requests

Copy the `rtl-project` folder to a working directory and start your agent
there.

## Step 1: Create the flat project

Run it yourself:

```bash
cd input
vivado -mode batch -source create_project.tcl
```

or ask the agent:

```
Open Vivado in Tcl mode and source input/create_project.tcl.
```

## Step 2: Convert the project

```
Use /vivado-convert-flat-to-dfx to convert input/flat_rtl/flat_rtl.xpr to DFX.
Build the DFX project as a copy in flat_rtl_dfx/ and keep input/flat_rtl/
as my flat copy.
```

The agent lists the candidates and asks which instance(s) to make
reconfigurable. Answer:

```
u_filt, one RP.
```

When the agent explains that setting PR_FLOW is irreversible, confirm:

```
I confirm the one-way conversion. input/flat_rtl/ is my flat copy.
```

## Step 3: Check the result

```
Show me the partition definition, the RM, the DFX configuration and where each
constraint from top.xdc went.
```
