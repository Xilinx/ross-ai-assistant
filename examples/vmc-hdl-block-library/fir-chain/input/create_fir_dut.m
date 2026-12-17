% Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
% SPDX-License-Identifier: MIT
%
% Create an empty model named fir_dut. Saves fir_dut.slx in pwd.
% Does not add Gateway, FIR, or Hub blocks; that is the agent's job.

model = 'fir_dut';
if bdIsLoaded(model)
    close_system(model, 0);
end
new_system(model);
open_system(model);
save_system(model);
fprintf('created empty model %s\n', model);
