% Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
% SPDX-License-Identifier: MIT
%
% Create an empty model named aie_chain. Saves aie_chain.slx in pwd.
% Does not add the FFT; that is the agent's job.

model = 'aie_chain';
if bdIsLoaded(model)
    close_system(model, 0);
end
new_system(model);
open_system(model);
save_system(model);
fprintf('created empty model %s\n', model);
