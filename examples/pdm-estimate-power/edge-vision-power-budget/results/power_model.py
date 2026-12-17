# power_model.py - rebuilds the estimate step by step; run it under the PDM launcher.
# Every line below ran, in this order, against the live model.
import os
_dir = globals().get('REPLAY_DIR', os.getcwd())
prj = new_project(os.path.join(_dir, 'replay'), part='XC2VE3558-SFVA1440-2MP-E-S')
prj.process = 'Typical'
prj.junction_temp_override = 'Force Tj'
prj.junction_temperature = 45.0
prj.get_block('ps').get_resource('pmc_config').set_values({'FPMC_IRO_CLK': {'load': '50.00 %'}})
prj.get_block('ps').get_resource('lpd_r52_config').set_values({'Cluster %d' % i: {'active_blocks': '1'} for i in range(5)})
prj.get_block('ps').get_resource('fpd_a78_config').set_values({'Cluster %d' % i: {'active_blocks': '1'} for i in range(4)})
prj.get_block('ps').get_resource('lpd_r52_config').set_values({'Cluster %d' % i: {'clock_freq': 875.0, 'load': 0.5} for i in range(5)})
prj.get_block('ps').get_resource('lpd_interconnect').set_values({'Interconnect': {'clock_freq': 875.0, 'load': 0.5}})
prj.get_block('ps').get_resource('fpd_a78_config').set_values({'Cluster %d' % i: {'clock_freq': 1875.0, 'load': 'Mid - 50%', 'a78_clock_gate': '0'} for i in range(4)})
prj.get_block('ps').get_resource('fpd_interconnect').set_values({'Interconnect': {'clock_freq': 937.5, 'load': 0.5}})
prj.get_block('ps').get_resource('asu').set_values({'ASU': {'clock_freq': 500.0, 'load': 0.5}})
prj.get_block('ps').get_resource('asu').set_values({'ASU': {'clock_gate': '0'}})
prj.get_block('ps').get_resource('pmc_bank500_config').set_values({'I3C': {'used': '1'}, 'SPI': {'used': '1'}, 'UART': {'used': '1'}})
prj.get_block('noc_ddrmc5').get_resource('frequency').set_values({'Frequency (MHz)': {'value': 1000.0}})
DDR = {'dram_type': 'Component_x16', 'standard': 'LPDDR5', 'ecc': 'Disabled', 'channels': 1, 'data_width': 32, 'data_rate': 8533, 'read_bandwidth': 6000, 'write_bandwidth': 4000, 'data_pattern': 'Typical', 'access_pattern': 'Sequential', 'endpoints': ['ISP', 'PL', 'VCU', 'MMI'], 'crypto_selection': 'NOCRYPTO', 'countermeasure': 'DISCOUNTER'}
for i in range(4):
    prj.get_ip_handler('DDRMC5E').create('ddrmc_%d' % i, DDR)
prj.get_ip_handler('ISP').create('isp_0', {'tile0': {'core0': {'core_type': 'LIMO', 'num_of_sensors': 1, 'resolution': 4, 'frame_rate': 60}, 'core1': {'core_type': 'Disable'}, 'add_mipi_rx_interface': True}})
prj.get_block('vcu').get_resource('vcu_config').set_values({'Encoder': {'powered_state': 'Powered-On'}})
prj.get_block('vcu').get_resource('vcu_config').set_values({'Encoder': {'mode': 'Encoder Enabled'}, 'Decoder': {'mode': 'Decoder Enabled'}})
prj.get_block('vcu').get_resource('vcu_config').set_values({'Encoder': {'freq': '950', 'resolution': '3840x2160', 'color_format': '4:4:4', 'color_depth': '12 bpc'}, 'Decoder': {'freq': '1050', 'resolution': '3840x2160', 'color_format': '4:4:4', 'color_depth': '12 bpc'}})
prj.get_ip_handler('MMI').create('mmi_0', {'gpu': {'slice0': {'clock_freq': 525.0, 'power_gate_switch': False, 'load': 0.5}, 'slice1': {'clock_freq': 525.0, 'power_gate_switch': False, 'load': 0.5}}, 'gt1': {'peripheral': 'PCIe0 x2, 10GbE x1', 'pcie0_speed': 'GEN 5 (32 GT/s)'}, 'gt2': {'peripheral': 'USB, DP x2', 'dp_controller_config': 'Normal', 'usb_config': 'USB Host'}})
prj.get_clock_handler().create('clk_100', {'freq': 100.0, 'source': 'Internal'})
prj.get_clock_handler().create('clk_400', {'freq': 400.0, 'source': 'Internal'})
lg = prj.get_block('logic').get_resource('logic_config')
lg.set_values({'pl_ctrl_100': {'clock_freq': '100.000 MHz (clk_100)', 'luts_as_logic': 35000, 'registers': 60000},
               'pl_datapath_400': {'clock_freq': '400.000 MHz (clk_400)', 'luts_as_logic': 50000, 'registers': 100000},
               'pl_lutram_400': {'clock_freq': '400.000 MHz (clk_400)', 'luts_as_dram': 9000}})
prj.get_block('dsp').get_resource('dsp_config').set_values({'pl_dsp58_400': {'dsp58_slices': 100, 'clock_freq': '400.000 MHz (clk_400)'}})
prj.get_block('io').get_resource('io_config').set_values({'pl_gpio_irq': {'io_type': 'HD', 'io_standard': 'LVCMOS 1.8V 4mA', 'bidir_pins': 32, 'clock_freq': '100.000 MHz (clk_100)'}})
print('TOTAL', prj.total_power)
