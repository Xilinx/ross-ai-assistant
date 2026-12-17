<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Manual Hub recipes

`scripts/hub_configure.m` runs everything below in one call. Read this file only when the script cannot be used (no `addpath` possible, or a step the script does not cover). Send the whole recipe as one `evaluate_matlab_code` call, after `open_system(modelName)`, so a failed assert surfaces as a MATLAB error and not as partial state. Do not split Hub API and mask writes across separate calls unless you are only touching one store.

## Standard configuration recipe

**The order matters.** Identify the codegen target on the mask *before* calling `Refresh`, and write the subsystem-scoped values *after* it. Skip the refresh and the subsystem-scoped calls fail with `Specified parameter does not exist for the given subsystem`.

```matlab
modelName = 'MyModel';
hubBlock  = [modelName '/Vitis Model Composer Hub'];
target    = [modelName '/DUT'];          % the codegen subsystem
device    = 'xcvu9p-flga2104-2-i';

% 1. Mask store: identify the codegen target first
set_param(hubBlock, 'SubsystemName', 'DUT', ...
                    'BlockHierPath', target, ...
                    'SubsystemType', 'DUTNode');

% 2. Hub API, model scope: device — set, read back, verify
vmchub_set_param(hubBlock, modelName, 'SelectHardware', device);
actual = vmchub_get_param(hubBlock, modelName, 'SelectHardware');
assert(strcmp(actual, device), ...
    sprintf('SelectHardware not accepted: requested %s, got %s', device, actual));

% 3. Hub API, model scope: target a subsystem, then refresh
vmchub_set_param(hubBlock, modelName, 'SelectSubsystem', 1);
vmchub_set_param(hubBlock, modelName, 'Refresh', 1);

% 4. Hub API, subsystem scope: clocking and export
vmchub_set_param(hubBlock, target, 'FPGAClockPeriod',      '10');   % 10 ns -> 100 MHz
vmchub_set_param(hubBlock, target, 'SimulinkSystemPeriod', '1/100e6');
vmchub_set_param(hubBlock, target, 'ExportType',           'IP Catalog');

save_system(modelName);
```

The design must contain a real code-generation region — a subsystem bounded by `Gateway In` / `Gateway Out` blocks — before the Hub can resolve subsystem-scoped parameters. Against a model with no synthesizable region, every subsystem-scoped call fails no matter which scope you pass.

For whole-model generation, leave `SelectSubsystem` at `0` and set the mask parameters only. `FPGAClockPeriod`, `SimulinkSystemPeriod`, and `ExportType` are **not** reachable at model scope in that configuration; use the Hub GUI for them, or target a subsystem as above.

## SelectHardware format probing

`SelectHardware` accepts several formats depending on device family, and the Hub silently keeps its previous value if the format is wrong. When the user names a device but doesn't give the exact string, probe candidates and confirm via readback:

```matlab
modelName = 'MyModel';
hubBlock  = [modelName '/Vitis Model Composer Hub'];
scope     = modelName;

candidates = { ...
    'xcvu9p-flga2104-2-i', ...        % full part
    'xcvu9p', ...                      % device only
    'Virtex UltraScale+ xcvu9p' ...    % family + device
};

selected = '';
for i = 1:numel(candidates)
    vmchub_set_param(hubBlock, scope, 'SelectHardware', candidates{i});
    if strcmp(vmchub_get_param(hubBlock, scope, 'SelectHardware'), candidates{i})
        selected = candidates{i};
        break
    end
end

if isempty(selected)
    error('No SelectHardware format accepted. Verify device string against UG1483.');
end
fprintf('Hub SelectHardware = %s\n', selected);
```

`hub_configure.m` tries the full part and the device-only form. Pass the family+device string as `Device` yourself if both fail.

## Subsystem-level example

```matlab
target = [modelName '/CodeGenSubsystem'];
vmchub_set_param(hubBlock, target, 'FPGAClockPeriod', '8');   % 125 MHz on this subsystem
```

## Refreshing after design changes

Editing the design invalidates the Hub's cached identification of the codegen subsystem. Every subsequent subsystem-scoped read or write then fails with:

```text
Unable to identify the subsystem because the Simulink design has been modified.
To refresh the Hub block, run the below command:
vmchub_set_param('<model>/Vitis Model Composer Hub', '<model>', 'Refresh', 1)
```

Refresh at model scope, then continue:

```matlab
vmchub_set_param(hubBlock, modelName, 'Refresh', 1);
```

Refresh after any structural edit — adding, deleting, or rewiring blocks — and before reading back subsystem-scoped parameters. It preserves values already written through the Hub API, so it is safe to call liberally; a redundant refresh is much cheaper than diagnosing the error. Model-scope parameters (`SelectHardware`, `SelectSubsystem`) are unaffected by the stale cache.

## Reading current configuration

`hub_configure('<model>', 'Read', true)` does this. By hand: read each parameter at the scope it requires — `SelectHardware` at model scope, the rest at subsystem scope. Refresh first, or a mid-script design edit will make every subsystem-scoped read fail.

```matlab
modelName = 'MyModel';
hubBlock  = [modelName '/Vitis Model Composer Hub'];
target    = [modelName '/DUT'];

vmchub_set_param(hubBlock, modelName, 'Refresh', 1);

cfg = struct();
cfg.SelectHardware       = vmchub_get_param(hubBlock, modelName, 'SelectHardware');
cfg.SelectSubsystem      = vmchub_get_param(hubBlock, modelName, 'SelectSubsystem');
cfg.FPGAClockPeriod      = vmchub_get_param(hubBlock, target,    'FPGAClockPeriod');
cfg.SimulinkSystemPeriod = vmchub_get_param(hubBlock, target,    'SimulinkSystemPeriod');
cfg.ExportType           = vmchub_get_param(hubBlock, target,    'ExportType');

% mask store — separate values, read with get_param
cfg.mask_ExportType      = get_param(hubBlock, 'ExportType');
cfg.mask_CompilationType = get_param(hubBlock, 'CompilationType');
cfg.mask_SubsystemName   = get_param(hubBlock, 'SubsystemName');
disp(cfg);
```
