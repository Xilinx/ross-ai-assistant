---
name: vai-flag-configuration
description: Deprecated old name of vai-compiler-options. Kept so that /vai-flag-configuration
  keeps working until then. Prints one line about the new name, then runs vai-compiler-options
  with the same arguments. Use when an existing caller still invokes the deprecated
  flag-configuration command.
license: Apache-2.0 WITH LLVM-exception
compatibility: Requires VitisAI 6.4+; requires skills vai-compiler-options
metadata:
  author: VAIML team
  version: "6.4.0"
  stage: beta
---
<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# vai-flag-configuration

`vai-flag-configuration` is the old name of `vai-compiler-options`. It is
`/vai-flag-configuration` working.

1. Print exactly this line:
   `/vai-flag-configuration` is deprecated; it is now `/vai-compiler-options`. Running that with the same arguments.
2. Invoke the `vai-compiler-options` skill with these arguments, unchanged: $ARGUMENTS
3. Then follow `vai-compiler-options`. This skill does nothing else.
