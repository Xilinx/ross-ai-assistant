####################################################################################
# PDM Version: 2026.1
# PDM Release Date: Tue Jun 16 09:35:58 MDT 2026
# Family   Versal AI Edge Series Gen 2
# Device:  XC2VE3558
# Package: SFVA1440
# Speed Grade: 2
# Temp Grade: E
# Project: power_model
# XDC Generation Date: Fri Nov 13 10:58:27 2026 GMT
# Thermal Constraints to Apply: Force Junction Temp
# Power Rail Consolidation selection: SoC Mode
####################################################################################

set_operating_conditions -design_power_budget 19.88
set_operating_conditions -process Typical
set_operating_conditions -junction_temp 45

# Power Rail generation based on the user setting of
# Generates Power Rail Grouping constraints for each regulator as specified in the Power Supply Design Table, if schematic name is left blank the power rail group name will be used
# If the Power Delivery Supply current is blank a default of 0.1A will be applied, this should be updated to reflect the Power Delivery use on the board.
create_power_rail 1V8_VCCO_SOC_Digital -power_sources {VCCO_503 VCCO_500 VCCO_501 VCCIO_MIPI VCCO_502 VCCIO_PAUX VCCIO_USB3}
set_operating_conditions -supply_current_budget {1V8_VCCO_SOC_Digital 0.1} -voltage { 1V8_VCCO_SOC_Digital 1.8 }

create_power_rail 3V3_VCCO_SOC_Digital -power_sources {VCCIO_USB2 VCCREG_USB2}
set_operating_conditions -supply_current_budget {3V3_VCCO_SOC_Digital 0.1} -voltage { 3V3_VCCO_SOC_Digital 3.3 }

create_power_rail 1V0_Digital -power_sources {VCCO10}
set_operating_conditions -supply_current_budget {1V0_Digital 0.1} -voltage { 1V0_Digital 1 }

create_power_rail 1V1_VCCO_Digital -power_sources {VCCO11}
set_operating_conditions -supply_current_budget {1V1_VCCO_Digital 0.1} -voltage { 1V1_VCCO_Digital 1.1 }

create_power_rail 1V2_VCCO_Digital -power_sources {VCCO12}
set_operating_conditions -supply_current_budget {1V2_VCCO_Digital 0.1} -voltage { 1V2_VCCO_Digital 1.2 }

create_power_rail 0V8_SOC_Digital -power_sources {VCC_MIPI VCC_LPD VCC_FPD VCC_USB2 VCC_PAUX VCC_USB3 VCC_SOC VCC_IO VCC_MMD}
set_operating_conditions -supply_current_budget {0V8_SOC_Digital 0.1} -voltage { 0V8_SOC_Digital 0.8 }

create_power_rail 1V5_SOC_Digital -power_sources {VCCAUX_SMON VCCAUX_LPD VCCAUX VCCAUX_PLL}
set_operating_conditions -supply_current_budget {1V5_SOC_Digital 0.1} -voltage { 1V5_SOC_Digital 1.5 }

create_power_rail 3V3_VCCO_Digital -power_sources {VCCO33}
set_operating_conditions -supply_current_budget {3V3_VCCO_Digital 0.1} -voltage { 3V3_VCCO_Digital 3.3 }

create_power_rail 2V5_VCCO_Digital -power_sources {VCCO25}
set_operating_conditions -supply_current_budget {2V5_VCCO_Digital 0.1} -voltage { 2V5_VCCO_Digital 2.5 }

create_power_rail 1V8_VCCO_Digital -power_sources {VCCO18}
set_operating_conditions -supply_current_budget {1V8_VCCO_Digital 0.1} -voltage { 1V8_VCCO_Digital 1.8 }

create_power_rail 0V8_Digital -power_sources {VCCINT VCCRAM}
set_operating_conditions -supply_current_budget {0V8_Digital 0.1} -voltage { 0V8_Digital 0.8 }

create_power_rail 0V92_Analog -power_sources {VGTYP_AVCC}
set_operating_conditions -supply_current_budget {0V92_Analog 0.1} -voltage { 0V92_Analog 0.92 }

create_power_rail 1V5_Analog -power_sources {VGTYP_AVCCAUX}
set_operating_conditions -supply_current_budget {1V5_Analog 0.1} -voltage { 1V5_Analog 1.5 }

create_power_rail 1V2_Analog -power_sources {VGTYP_AVTT}
set_operating_conditions -supply_current_budget {1V2_Analog 0.1} -voltage { 1V2_Analog 1.2 }

create_power_rail 0V8_AIE_Digital -power_sources {VCC_AIE}
set_operating_conditions -supply_current_budget {0V8_AIE_Digital 0.1} -voltage { 0V8_AIE_Digital 0.8 }

