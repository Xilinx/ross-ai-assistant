function out = query_block(mode, arg, varargin)
%QUERY_BLOCK Read-only queries of the installed XilinxModelComposer library.
%
%   query_block('params', 'CIC Compiler')   mask parameters of one block
%   query_block('find',   'fft')            blocks whose name matches a keyword
%   query_block('exists', 'XilinxModelComposer/HDL/DSP/AXI-S/DDS Compiler 6.0')
%   query_block('version')                  installed Model Composer release
%   json = query_block(...)                 returns the JSON instead of printing
%
%   Run it from the agent as:
%     addpath('<SKILL_DIR>/scripts'); query_block('params', 'CIC Compiler')
%
%   Options (name/value, find and params): 'Deep', true descends into
%   sublibraries and masked internals (about 4x the blocks, noticeably slower).
%
%   One JSON object comes back: verdict (FOUND, AMBIGUOUS, NOT_FOUND, ERROR),
%   first_failure, results, next, contract_next, answer. Library paths keep a
%   trailing space exactly as the library has it (path_literal wraps the path
%   in square brackets so the space is visible). It changes nothing and never
%   uses model_query_params on a library entry.

% Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
% SPDX-License-Identifier: MIT

result = struct('verdict', 'ERROR', 'mode', '', 'first_failure', '', 'results', {{}}, ...
    'next', '', 'contract_next', ['End your reply with the JSON object the task asks for. ' ...
    'The answer field is a draft; reuse its facts.'], ...
    'answer', struct('result', 'failure', 'summary', ''));
try
    if nargin < 1, error('query_block needs a mode: params, find, exists, or version'); end
    if nargin < 2, arg = ''; end
    opts = struct('Deep', false);
    for k = 1:2:numel(varargin)
        opts.(varargin{k}) = varargin{k+1};
    end
    result.mode = mode;
    switch lower(mode)
        case 'version'
            result = do_version(result);
        case 'find'
            result = do_find(result, char(arg), opts);
        case 'exists'
            result = do_exists(result, char(arg), opts);
        case 'params'
            result = do_params(result, char(arg), opts);
        otherwise
            error('unknown mode "%s": use params, find, exists, or version', mode);
    end
catch err
    result.verdict = 'ERROR';
    result.first_failure = err.message;
    result.next = 'Fix the MATLAB error in first_failure and run query_block again.';
    result.answer.summary = ['query_block failed: ' err.message];
end

json = jsonencode(result);
if nargout > 0
    out = json;
else
    disp(json);
end
end

function result = do_version(result)
rel = xmcGetProductVersion();
result.verdict = 'FOUND';
result.results = {struct('version', rel)};
result.next = 'Report the version. Do not use ver(''XilinxModelComposer''); it returns nothing.';
result.answer = struct('result', 'success', 'summary', ['Model Composer ' char(rel) ' is installed.']);
end

function result = do_find(result, keyword, opts)
if isempty(keyword), error('find needs a keyword'); end
[paths, names] = library_blocks(opts);
hit = ~cellfun(@isempty, regexp(names, ['(?i)' keyword], 'once'));
result.results = describe(paths(hit), names(hit));
if isempty(result.results)
    result.verdict = 'NOT_FOUND';
    result.first_failure = ['no library block name matches "' keyword '"'];
    result.next = ['Try a shorter keyword, or run again with ''Deep'', true. If the block may ' ...
        'be new, check the installed release with query_block(''version'').'];
    result.answer = struct('result', 'failure', 'summary', result.first_failure);
else
    result.verdict = 'FOUND';
    result.next = ['Use path exactly as given, including any trailing space (path_literal shows ' ...
        'it). Next: query_block(''params'', <path>) for its mask parameters.'];
    result.answer = struct('result', 'success', 'summary', sprintf('%d block(s) match "%s". First: %s', ...
        numel(result.results), keyword, result.results{1}.path_literal));
end
end

function result = do_exists(result, candidate, opts)
paths = library_blocks(opts);
if any(strcmp(paths, candidate))
    result.verdict = 'FOUND';
    result.results = describe({candidate}, {get_param(candidate, 'Name')});
    result.next = 'The path exists exactly as given. Use it unchanged.';
    result.answer = struct('result', 'success', 'summary', ['Exists: ' result.results{1}.path_literal]);
    return
end
near = paths(strcmp(strtrim(paths), strtrim(candidate)));
if ~isempty(near)
    result.verdict = 'FOUND';
    result.results = describe(near, get_param(near, 'Name'));
    result.first_failure = 'the path as given does not match; it exists with different trailing whitespace';
    result.next = 'Use path from results exactly, trailing space included. Do not strtrim it.';
    result.answer = struct('result', 'success', 'summary', ['Exact path: ' result.results{1}.path_literal]);
else
    result.verdict = 'NOT_FOUND';
    result.first_failure = ['no library block at ' candidate];
    result.next = 'Search by keyword with query_block(''find'', <keyword>); the library may have been reorganized.';
    result.answer = struct('result', 'failure', 'summary', result.first_failure);
end
end

function result = do_params(result, arg, opts)
if isempty(arg), error('params needs a block name or library path'); end
[paths, names] = library_blocks(opts);
if startsWith(arg, 'XilinxModelComposer/')
    sel = find(strcmp(paths, arg));
    if isempty(sel), sel = find(strcmp(strtrim(paths), strtrim(arg))); end
else
    sel = find(strcmpi(strtrim(names), strtrim(arg)));          % exact name, any case
    if isempty(sel)
        sel = find(~cellfun(@isempty, regexp(names, ['(?i)' arg], 'once')));
    end
end
if isempty(sel)
    result.verdict = 'NOT_FOUND';
    result.first_failure = ['no library block matches "' arg '"'];
    result.next = 'Search with query_block(''find'', <keyword>) and retry with a path from the results.';
    result.answer = struct('result', 'failure', 'summary', result.first_failure);
    return
end
if numel(sel) > 1
    result.verdict = 'AMBIGUOUS';
    result.results = describe(paths(sel(1:min(end, 25))), names(sel(1:min(end, 25))));
    result.first_failure = sprintf('%d blocks match "%s"', numel(sel), arg);
    result.next = 'Pick one and run query_block(''params'', <path>) with its exact path.';
    result.answer = struct('result', 'failure', 'summary', result.first_failure);
    return
end

libPath = paths{sel};
m = Simulink.Mask.get(libPath);
if isempty(m)
    error('%s has no mask, so it has no mask parameters', libPath);
end
params = struct('name', {}, 'prompt', {}, 'type', {}, 'default', {});
for k = 1:min(numel(m.Parameters), 80)
    p = m.Parameters(k);
    params(end+1) = struct('name', p.Name, 'prompt', p.Prompt, 'type', p.Type, ...
        'default', p.Value); %#ok<AGROW>
end
item = describe({libPath}, {get_param(libPath, 'Name')});
item = item{1};
item.mask_type = get_param(libPath, 'MaskType');
item.parameter_count = numel(m.Parameters);
item.parameters = params;
result.verdict = 'FOUND';
result.results = {item};
result.next = ['Use path exactly as given, trailing space included, and these parameter names in ' ...
    'set_param. Do not call model_query_params on a library path.'];
result.answer = struct('result', 'success', 'summary', sprintf( ...
    '%s takes %d mask parameters (MaskType %s); first: %s.', item.path_literal, ...
    item.parameter_count, item.mask_type, strjoin({params(1:min(end, 6)).name}, ', ')));
end

function [paths, names] = library_blocks(opts)
if ~bdIsLoaded('XilinxModelComposer')
    % The library's GUI init prints benign warnings with long stack traces; drop the traces.
    bt = warning('off', 'backtrace');
    restore = onCleanup(@() warning(bt));
    load_system('XilinxModelComposer');
end
if opts.Deep
    paths = find_system('XilinxModelComposer', 'SearchDepth', inf, 'Type', 'Block', ...
        'FollowLinks', 'on', 'LookUnderMasks', 'all');
else
    paths = find_system('XilinxModelComposer', 'SearchDepth', inf, 'Type', 'Block');
end
paths = paths(:);
if isempty(paths)
    names = {};
else
    names = get_param(paths, 'Name');     % keeps any trailing space
    names = names(:);
end
end

function items = describe(paths, names)
items = cell(numel(paths), 1);
for i = 1:numel(paths)
    mt = '';
    try, mt = get_param(paths{i}, 'MaskType'); catch, end %#ok<NOCOM>
    items{i} = struct('path', paths{i}, 'path_literal', ['[' paths{i} ']'], ...
        'name', names{i}, 'trailing_space', endsWith(paths{i}, ' '), ...
        'family', family_of(paths{i}), 'mask_type', mt);
end
end

function f = family_of(p)
if startsWith(p, 'XilinxModelComposer/AI Engine'), f = 'AI Engine';
elseif startsWith(p, 'XilinxModelComposer/HDL/SSR'), f = 'HDL/SSR';
elseif startsWith(p, 'XilinxModelComposer/HDL'), f = 'HDL';
elseif startsWith(p, 'XilinxModelComposer/Utilities'), f = 'Utilities';
else, f = 'other';
end
end
