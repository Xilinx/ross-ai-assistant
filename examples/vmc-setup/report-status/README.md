<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Report setup status

There is no model and no input script. The agent checks whether SATK is installed and whether the VMC skills are already registered. This example is report-only. A passing run does not install a plugin or create a symlink.

## Goal

Report SATK status from `matlab-mcp-server` and `config.json`. Leave the machine unchanged.

## Skill used

- `vmc-setup`

## External prerequisites

Not skills in this repository:

- Simulink Agentic Toolkit (SATK) 2026.06.12 or newer, already installed
- Its `matlab-mcp-server` binary and `~/.matlab/agentic-toolkits/config.json`

`addpath` and `satk_initialize` are not required for the Agentic Toolkit Installer (SATK-2026.11.a or later). This example does not add them to `startup.m`. Older installs and the manual `setupAgenticToolkit("install")` path are not supported here.

## Run

Give the agent `prompt.md`. Do not start MATLAB.

## What a passing run shows

The reply names `matlab-mcp-server` and the SATK config. It does not contain the commands `claude plugin marketplace add` or `claude plugin install`, and it does not run them.
