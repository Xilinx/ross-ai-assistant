% Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
% SPDX-License-Identifier: MIT
%
% Build fir_dut: DUT (Gateway In -> Digital FIR Filter -> Gateway Out)
% and an unconfigured Hub. Run from a scratch directory. Saves fir_dut.slx
% in pwd. Does not call vmchub_set_param.

model = 'fir_dut';
if bdIsLoaded(model)
    close_system(model, 0);
end
new_system(model);
open_system(model);
load_system('XilinxModelComposer');

dut = [model '/DUT'];
add_block('built-in/Subsystem', dut);
Simulink.SubSystem.deleteContents(dut);

gwIn = [dut '/Gateway In'];
fir = [dut '/Digital FIR Filter'];
gwOut = [dut '/Gateway Out'];
add_block('XilinxModelComposer/HDL/Interfaces/Gateway In', gwIn);
add_block('XilinxModelComposer/HDL/DSP/Non AXI-S/Digital FIR Filter', fir);
add_block('XilinxModelComposer/HDL/Interfaces/Gateway Out', gwOut);
add_line(dut, 'Gateway In/1', 'Digital FIR Filter/1');
add_line(dut, 'Digital FIR Filter/1', 'Gateway Out/1');

set_param(gwIn, 'period', '1/100e6');
set_param(gwIn, 'n_bits', '16');
set_param(gwIn, 'bin_pt', '14');

hub = [model '/Vitis Model Composer Hub'];
add_block('XilinxModelComposer/Utilities/Code Generation/Vitis Model Composer Hub', hub);

save_system(model);
fprintf('created %s period=%s hub=%s\n', model, get_param(gwIn, 'period'), hub);
