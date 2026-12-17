function out = hdl_check(model)
%HDL_CHECK Verdict from evidence for a Vitis Model Composer HDL model.
%
%   hdl_check('MyModel')            prints one JSON object
%   json = hdl_check('MyModel')     returns it as a char vector
%
%   Run it after wiring the chain, instead of writing the checks by hand:
%     addpath('<SKILL_DIR>/scripts'); hdl_check('MyModel')
%
%   It changes nothing. A clean MATLAB exit is not a pass: the verdict comes
%   from the checks.
%     PASS          every required check holds
%     FAIL          a required check failed; first_failure names it, next says
%                   how to repair it
%     INCONCLUSIVE  the model could not be inspected (first_failure has the
%                   MATLAB error)
%
%   Fields: verdict, first_failure, next, contract_next, checks, facts, answer.
%   facts lists each block's path and library ReferenceBlock, the Gateway In
%   parameters, and the FIR coefficientvector, so a reply can quote them.

% Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
% SPDX-License-Identifier: MIT

result = struct('verdict', 'INCONCLUSIVE', 'first_failure', '', 'next', '', ...
    'contract_next', ['End your reply with the JSON object the task asks for. ' ...
    'The answer field is a draft; reuse its facts.'], ...
    'checks', {{}}, 'facts', struct(), 'answer', struct('result', 'failure', 'summary', ''));
try
    result = inspect_model(char(model), result);
catch err
    result.first_failure = ['hdl_check could not inspect the model: ' err.message];
    result.next = ['Fix the MATLAB error in first_failure (is the model name right and ' ...
        'is the model on the path?) and run hdl_check again.'];
    result.answer.summary = result.first_failure;
end

json = jsonencode(result);
if nargout > 0
    out = json;
else
    disp(json);
end
end

function result = inspect_model(model, result)
if ~bdIsLoaded(model)
    load_system(model);
end

gwIn  = pick(model, '/Gateway In$',  '^Gateway In');
gwOut = pick(model, '/Gateway Out$', '^Gateway Out');
hub   = pick(model, 'Vitis Model Composer Hub$', '^Vitis Model Composer Hub');
fir   = pick(model, '/Digital FIR Filter$', '^Digital FIR Filter');
fda   = pick(model, '/FDATool$', '^FDATool');

checks = {};
firstFix = '';

% Gateway boundary.
checks{end+1} = check('gateway_in', ~isempty(gwIn), ...
    sprintf('%d Gateway In block(s)', numel(gwIn)), true);
checks{end+1} = check('gateway_out', ~isempty(gwOut), ...
    sprintf('%d Gateway Out block(s)', numel(gwOut)), true);
gwParents = unique(cellfun(@(b) get_param(b, 'Parent'), [gwIn(:); gwOut(:)], ...
    'UniformOutput', false));
checks{end+1} = check('codegen_region', ~isempty(gwParents) && ~any(strcmp(gwParents, model)), ...
    ['gateways sit in: ' strjoin(gwParents(:)', ', ')], false);

% FIR coefficient links and FDATool placement.
coeffs = cell(numel(fir), 1);
linked = false(numel(fir), 1);
canonical = false(numel(fir), 1);
for i = 1:numel(fir)
    coeffs{i} = get_param(fir{i}, 'coefficientvector');
    linked(i) = contains(coeffs{i}, 'xlfda_numerator');
    canonical(i) = strcmp(strrep(coeffs{i}, ' ', ''), "xlfda_numerator([bdroot,'/FDATool'])");
end
rootFda = [model '/FDATool'];
atRoot = any(strcmp(fda, rootFda));
nested = fda(~strcmp(fda, rootFda));
if any(linked) || ~isempty(fda)
    if atRoot && isempty(nested)
        checks{end+1} = check('fdatool_at_root', true, ['FDATool at ' rootFda], true);
    elseif ~isempty(nested)
        checks{end+1} = check('fdatool_at_root', false, ...
            ['FDATool is inside a subsystem: ' nested{1}], true);
        firstFix = sprintf(['Copy it to the model root with add_block(''%s'', ''%s''), ' ...
            'delete_block(''%s''), and run hdl_check again. The FIR link expression only ' ...
            'resolves <model>/FDATool.'], nested{1}, rootFda, nested{1});
    else
        checks{end+1} = check('fdatool_at_root', false, ...
            'a FIR links to FDATool but no FDATool block exists', true);
        firstFix = sprintf(['Add one at the root: add_block(''XilinxModelComposer/HDL/Tools/FDATool'', ' ...
            '''%s''), then run hdl_check again.'], rootFda);
    end
    if any(linked)
        bad = linked & ~canonical;
        checks{end+1} = check('fir_link_expression', ~any(bad), ...
            ternary(any(bad), ['non-standard link: ' coeffs{find(bad, 1)}], ...
            'xlfda_numerator([bdroot, ''/FDATool''])'), true);
        if any(bad) && isempty(firstFix)
            firstFix = sprintf(['Set coefficientvector on the FIR to ' ...
                '"xlfda_numerator([bdroot, ''/FDATool''])" and run hdl_check again.']);
        end
    end
    if atRoot
        [ok, detail] = fdatool_is_fir(rootFda);
        checks{end+1} = check('fdatool_design_is_fir', ok, detail, true);
        if ~ok && isempty(firstFix)
            firstFix = ['Redesign the FDATool block as a direct-form FIR; ' ...
                'xlfda_numerator would drop or reject any other design.'];
        end
    end
end

% Hub: mandatory, at the root, outside the codegen subsystem.
hubRoot = ~isempty(hub) && all(strcmp(cellfun(@(b) get_param(b, 'Parent'), hub, ...
    'UniformOutput', false), model));
checks{end+1} = check('hub_at_root', hubRoot, ...
    ternary(isempty(hub), 'no Vitis Model Composer Hub block', ['Hub at ' strjoin(hub(:)', ', ')]), true);
if ~hubRoot && isempty(firstFix)
    firstFix = ['Add the Hub at the model root, outside the DUT: model_edit add_block with ReferenceBlock ' ...
        '''XilinxModelComposer/Utilities/Code Generation/Vitis Model Composer Hub''. ' ...
        'Configure it with vmc-hub-configuration.'];
end

% Required checks decide the verdict.
required = cellfun(@(c) c.required, checks);
passed = cellfun(@(c) c.ok, checks);
failedReq = find(required & ~passed, 1);
if isempty(failedReq)
    result.verdict = 'PASS';
    result.first_failure = '';
    result.next = ['Report the facts. The Hub is unconfigured until vmc-hub-configuration ' ...
        'runs; do not run code generation unless asked.'];
else
    result.verdict = 'FAIL';
    result.first_failure = [checks{failedReq}.name ': ' checks{failedReq}.detail];
    result.next = firstFix;
    if isempty(result.next)
        result.next = 'Repair the first failing check, then run hdl_check again.';
    end
end
result.checks = cellfun(@(c) rmfield(c, 'required'), checks, 'UniformOutput', false);

% Facts the reply can quote.
facts = struct();
facts.model = model;
facts.blocks = [describe(gwIn, 'gateway_in'); describe(gwOut, 'gateway_out'); ...
    describe(fir, 'fir'); describe(fda, 'fdatool'); describe(hub, 'hub')];
gw = struct('path', {}, 'period', {}, 'n_bits', {}, 'bin_pt', {}, 'arith_type', {});
for i = 1:numel(gwIn)
    gw(end+1) = struct('path', gwIn{i}, 'period', get_param(gwIn{i}, 'period'), ...
        'n_bits', get_param(gwIn{i}, 'n_bits'), 'bin_pt', get_param(gwIn{i}, 'bin_pt'), ...
        'arith_type', get_param(gwIn{i}, 'arith_type')); %#ok<AGROW>
end
facts.gateway_in = gw;
facts.fir_coefficientvector = coeffs;
result.facts = facts;

periods = strjoin(arrayfun(@(g) g.period, gw, 'UniformOutput', false), ', ');
result.answer.result = ternary(strcmp(result.verdict, 'PASS'), 'success', 'failure');
result.answer.summary = sprintf(['%s. Gateway In period %s. FIR coefficientvector %s. ' ...
    'FDATool: %s. Hub: %s.'], result.verdict, periods, ...
    strjoin(coeffs(:)', '; '), orNone(fda), orNone(hub));
end

function s = orNone(c)
if isempty(c), s = 'none'; else, s = strjoin(c(:)', ', '); end
end

function blocks = pick(model, refPattern, namePattern)
% Blocks matched by library ReferenceBlock or, failing that, by name.
byRef = find_system(model, 'FollowLinks', 'on', 'LookUnderMasks', 'none', ...
    'RegExp', 'on', 'ReferenceBlock', refPattern);
byName = find_system(model, 'FollowLinks', 'on', 'LookUnderMasks', 'none', ...
    'RegExp', 'on', 'Name', namePattern);
blocks = unique([byRef(:); byName(:)]);
blocks = blocks(~strcmp(blocks, model));
end

function c = check(name, ok, detail, required)
c = struct('name', name, 'ok', logical(ok), 'detail', char(detail), 'required', required);
end

function d = describe(blocks, kind)
d = struct('kind', {}, 'path', {}, 'reference', {});
for i = 1:numel(blocks)
    ref = '';
    try, ref = get_param(blocks{i}, 'ReferenceBlock'); catch, end %#ok<NOCOM>
    d(end+1) = struct('kind', kind, 'path', blocks{i}, 'reference', ref); %#ok<AGROW>
end
d = d(:);
end

function [ok, detail] = fdatool_is_fir(fdaPath)
try
    f = get_param(xlFindFDAToolBlock(fdaPath), 'UserData');
    filt = f.current_filt;
    ok = isfir(filt) && ~iscascade(filt) && ~issos(filt);
    if ok
        detail = 'FDATool holds a direct-form FIR';
    else
        detail = sprintf('FDATool holds a %s, not a direct-form FIR', class(filt));
    end
catch err
    ok = false;
    detail = ['could not read the FDATool design: ' err.message];
end
end

function v = ternary(cond, a, b)
if cond, v = a; else, v = b; end
end
