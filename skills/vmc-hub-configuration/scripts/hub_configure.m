function out = hub_configure(model, varargin)
%HUB_CONFIGURE Configure the Vitis Model Composer Hub in the one order that works.
%
%   hub_configure('fir_dut', 'Device', 'xcvu9p-flga2104-2-i', 'Subsystem', 'DUT', ...
%                 'FreqMHz', 100, 'ExportType', 'IP Catalog')
%   hub_configure('fir_dut', 'Read', true)      % read the current configuration only
%   json = hub_configure(...)                   % returns the JSON instead of printing
%
%   Run it from the agent as:
%     addpath('<SKILL_DIR>/scripts'); hub_configure('fir_dut', 'Device', '...', ...)
%
%   Options: Device (required to configure), Subsystem (default 'DUT'), FreqMHz
%   (default 100), ExportType (default 'IP Catalog'), HubBlock (default: the Hub
%   found in the model), Save (default true), Read (default false).
%
%   Order (it is the only order that works): open the model; mask store
%   (SubsystemName, BlockHierPath, SubsystemType); SelectHardware set and read
%   back, trying device-only and family+device if the exact string is not kept;
%   SelectSubsystem and Refresh at model scope; FPGAClockPeriod,
%   SimulinkSystemPeriod, ExportType at subsystem scope; save_system.
%
%   One JSON object comes back: verdict (CONFIGURED, READ, FAILED,
%   PRECONDITION_FAILED), first_failure (verbatim MATLAB message and the
%   statement that raised it), executed (the exact statements that ran, in
%   order, ready to paste), readback, next, contract_next, answer. Nothing is
%   written when the verdict is PRECONDITION_FAILED. It never runs code generation.

% Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
% SPDX-License-Identifier: MIT

result = struct('verdict', 'FAILED', 'first_failure', '', 'executed', {{}}, ...
    'readback', struct(), 'next', '', ...
    'contract_next', ['Paste executed, in order, as the MATLAB you ran. The answer field is a ' ...
    'draft; reuse its facts.'], ...
    'answer', struct('result', 'failure', 'summary', ''));
executed = {};
stmt = '';
try
    p = inputParser;
    p.addParameter('Device', '');
    p.addParameter('Subsystem', 'DUT');
    p.addParameter('FreqMHz', 100);
    p.addParameter('ExportType', 'IP Catalog');
    p.addParameter('HubBlock', '');
    p.addParameter('Save', true);
    p.addParameter('Read', false);
    p.parse(varargin{:});
    o = p.Results;
    model = char(model);

    % ---- preconditions: nothing is written until all of these hold ----
    pre = '';
    if exist('vmchub_set_param', 'file') == 0
        pre = ['vmchub_set_param is not on the MATLAB path: this session has no VMC loaded. ' ...
            'Ask the user to restart MATLAB from their VMC-aware shell. Do not call xmcStart.'];
    end
    if isempty(pre)
        stmt = sprintf('open_system(%s);', q(model));
        executed{end+1} = stmt; eval(stmt);
    end
    hub = char(o.HubBlock);
    if isempty(pre) && isempty(hub)
        hubs = find_system(model, 'SearchDepth', 1, 'RegExp', 'on', 'ReferenceBlock', 'Vitis Model Composer Hub$');
        if isempty(hubs)
            hubs = find_system(model, 'SearchDepth', 1, 'RegExp', 'on', 'Name', '^Vitis Model Composer Hub');
        end
        if isempty(hubs)
            pre = ['no Vitis Model Composer Hub block at the root of ' model '. Add one with ' ...
                'model_edit first (see "Adding a Hub block" in SKILL.md).'];
        else
            hub = hubs{1};
        end
    end
    target = [model '/' char(o.Subsystem)];
    if isempty(pre) && ~o.Read
        if isempty(o.Device)
            pre = 'no Device given. Pass the part, for example ''Device'', ''xcvu9p-flga2104-2-i''.';
        elseif isempty(find_system(model, 'SearchDepth', 1, 'Name', char(o.Subsystem)))
            pre = ['subsystem ' target ' does not exist.'];
        elseif isempty(find_system(target, 'SearchDepth', 1, 'RegExp', 'on', 'ReferenceBlock', 'Gateway In$'))
            pre = [target ' has no Gateway In block, so there is no code-generation region for the ' ...
                'Hub to target. Add Gateway In and Gateway Out inside it first.'];
        end
    end
    if ~isempty(pre)
        result.verdict = 'PRECONDITION_FAILED';
        result.first_failure = pre;
        result.executed = executed;
        result.next = 'Nothing was configured. Fix the precondition and run hub_configure again.';
        result.answer.summary = ['Hub not configured: ' pre];
        emit(result); if nargout, out = jsonencode(result); end
        return
    end

    cfg = struct('Device', char(o.Device));
    if ~o.Read
        periodNs = 1000 / o.FreqMHz;
        cfg.FPGAClockPeriod = num2str(periodNs, '%g');
        cfg.SimulinkSystemPeriod = sprintf('1/%ge6', o.FreqMHz);

        % 1. mask store: identify the codegen target first
        stmt = sprintf('set_param(%s, ''SubsystemName'', %s, ''BlockHierPath'', %s, ''SubsystemType'', ''DUTNode'');', ...
            q(hub), q(char(o.Subsystem)), q(target));
        executed{end+1} = stmt; eval(stmt);

        % 2. Hub API, model scope: device. Set, read back, probe other formats.
        part = char(o.Device);
        devOnly = regexp(part, '^[a-z0-9]+', 'match', 'once');
        candidates = unique({part, devOnly}, 'stable');
        selected = '';
        rejected = {};
        for i = 1:numel(candidates)
            try
                stmt = sprintf('vmchub_set_param(%s, %s, ''SelectHardware'', %s);', q(hub), q(model), q(candidates{i}));
                executed{end+1} = stmt; eval(stmt);
                stmt = sprintf('vmchub_get_param(%s, %s, ''SelectHardware'')', q(hub), q(model));
                executed{end+1} = stmt; actual = eval(stmt);
                if strcmp(actual, candidates{i})
                    selected = candidates{i};
                    break
                end
                rejected{end+1} = [candidates{i} ' (read back as ''' char(actual) ''')']; %#ok<AGROW>
            catch perr
                rejected{end+1} = [candidates{i} ' (' strtok(perr.message, newline) ')']; %#ok<AGROW>
            end
        end
        if isempty(selected)
            stmt = '';
            error('SelectHardware not accepted. Tried: %s. Confirm the device string in UG1483 or the project docs, and that this Vivado install and license include the device.', ...
                strjoin(rejected, '; '));
        end

        % 3. Hub API, model scope: target a subsystem, then refresh
        stmt = sprintf('vmchub_set_param(%s, %s, ''SelectSubsystem'', 1);', q(hub), q(model));
        executed{end+1} = stmt; eval(stmt);
        stmt = sprintf('vmchub_set_param(%s, %s, ''Refresh'', 1);', q(hub), q(model));
        executed{end+1} = stmt; eval(stmt);

        % 4. Hub API, subsystem scope: clocking and export
        stmt = sprintf('vmchub_set_param(%s, %s, ''FPGAClockPeriod'', %s);', q(hub), q(target), q(cfg.FPGAClockPeriod));
        executed{end+1} = stmt; eval(stmt);
        stmt = sprintf('vmchub_set_param(%s, %s, ''SimulinkSystemPeriod'', %s);', q(hub), q(target), q(cfg.SimulinkSystemPeriod));
        executed{end+1} = stmt; eval(stmt);
        stmt = sprintf('vmchub_set_param(%s, %s, ''ExportType'', %s);', q(hub), q(target), q(char(o.ExportType)));
        executed{end+1} = stmt; eval(stmt);
        cfg.SelectedHardware = selected;
    else
        stmt = sprintf('vmchub_set_param(%s, %s, ''Refresh'', 1);', q(hub), q(model));
        executed{end+1} = stmt; eval(stmt);
    end

    % ---- readback (each parameter at the scope it requires) ----
    rb = struct();
    rb.SelectHardware = rd(hub, model, 'SelectHardware');
    rb.SelectSubsystem = rd(hub, model, 'SelectSubsystem');
    rb.FPGAClockPeriod = rd(hub, target, 'FPGAClockPeriod');
    rb.SimulinkSystemPeriod = rd(hub, target, 'SimulinkSystemPeriod');
    rb.ExportType = rd(hub, target, 'ExportType');
    rb.mask_SubsystemName = get_param(hub, 'SubsystemName');
    rb.mask_BlockHierPath = get_param(hub, 'BlockHierPath');
    rb.mask_ExportType = get_param(hub, 'ExportType');
    rb.mask_CompilationType = get_param(hub, 'CompilationType');
    result.readback = rb;

    if o.Read
        result.verdict = 'READ';
        result.executed = executed;
        result.next = 'Report readback. Hub-API and mask copies of ExportType are separate stores.';
        result.answer = struct('result', 'success', 'summary', sprintf( ...
            'Hub on %s: SelectHardware %s, FPGAClockPeriod %s, ExportType %s.', ...
            model, val(rb.SelectHardware), val(rb.FPGAClockPeriod), val(rb.ExportType)));
    else
        stmt = '';
        if ~strcmp(rb.SelectHardware, cfg.SelectedHardware)
            error('SelectHardware readback %s does not match %s', val(rb.SelectHardware), cfg.SelectedHardware);
        end
        if o.Save
            stmt = sprintf('save_system(%s);', q(model));
            executed{end+1} = stmt; eval(stmt);
        end
        result.verdict = 'CONFIGURED';
        result.executed = executed;
        result.next = ['Done. Do not run code generation unless asked. Paste executed as the MATLAB ' ...
            'you ran. ExportType was set in the Hub API; the mask copy is a separate store.'];
        note = '';
        if ~strcmp(cfg.SelectedHardware, part)
            note = sprintf(' The part string %s was not kept; %s was accepted.', part, cfg.SelectedHardware);
        end
        result.answer = struct('result', 'success', 'summary', sprintf( ...
            ['Configured the Hub on %s/%s for %s at %g MHz, ExportType %s. Mask target was set before ' ...
            'vmchub_set_param. Refresh ran at model scope before FPGAClockPeriod. SelectHardware readback ' ...
            'matched the request.%s'], model, char(o.Subsystem), cfg.SelectedHardware, o.FreqMHz, ...
            char(o.ExportType), note));
    end
catch err
    result.verdict = 'FAILED';
    result.executed = executed;
    where = '';
    if ~isempty(stmt), where = [' (at: ' stmt ')']; end
    result.first_failure = [err.message where];
    result.next = hint(err.message);
    result.answer.summary = ['Hub configuration failed: ' result.first_failure];
end
emit(result);
if nargout, out = jsonencode(result); end
end

function emit(result)
disp(jsonencode(result));
end

function s = q(str)
s = ['''' strrep(char(str), '''', '''''') ''''];
end

function v = rd(hub, scope, name)
try
    v = vmchub_get_param(hub, scope, name);
catch err
    v = ['<unreadable: ' strtok(err.message, newline) '>'];
end
end

function s = val(v)
if isnumeric(v), s = num2str(v); else, s = char(v); end
end

function h = hint(msg)
if contains(msg, 'does not exist for the given subsystem')
    h = ['Stale cache, wrong scope, or a mask-only parameter. Run again (it refreshes first); if ' ...
        'it repeats, confirm the subsystem is bounded by Gateway In and Gateway Out.'];
elseif contains(msg, 'does not have a parameter named')
    h = 'That name is a Hub API parameter, not a mask parameter. Use vmchub_set_param, not set_param.';
elseif contains(msg, 'SelectHardware')
    h = 'Confirm the exact device string (UG1483 or the project docs) and pass it as Device.';
elseif contains(msg, 'Undefined function')
    h = 'VMC is not loaded in this MATLAB session. Ask the user to restart MATLAB from their VMC-aware shell.';
else
    h = 'Read first_failure, fix the one cause it names, and run hub_configure again.';
end
end
