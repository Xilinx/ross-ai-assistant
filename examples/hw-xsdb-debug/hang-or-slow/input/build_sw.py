# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Build three firmware images from firmware.c and the boot software for a ZCU102.

Creates a standalone platform for psu_cortexa53_0 from the zcu102 board shortcut
(the fixed hardware platform that ships with Vitis; this also builds the FSBL and
the PMU firmware), builds firmware.c three times on it with -O0 -g and different
-D options, and copies fw_a.elf, fw_b.elf, fw_c.elf, fsbl.elf and pmufw.elf to
<out_dir>:

  fw_a.elf  FW_MODE=1
  fw_b.elf  FW_MODE=3 FW_SETTLE=4000000000U
  fw_c.elf  FW_MODE=2

Run with:  vitis -s build_sw.py firmware.c <out_dir> [<workspace_dir>]
after `source <vitis-install>/settings64.sh`. The workspace (default
<out_dir>/ws) is a build intermediate. Takes several minutes.
"""
import glob
import os
import shutil
import sys

import vitis

src, out = (os.path.abspath(a) for a in sys.argv[1:3])
ws = os.path.abspath(sys.argv[3]) if len(sys.argv) > 3 else os.path.join(out, "ws")
domain = "standalone_psu_cortexa53_0"
BUILDS = {"fw_a": "-DFW_MODE=1",
          "fw_b": "-DFW_MODE=3 -DFW_SETTLE=4000000000U",
          "fw_c": "-DFW_MODE=2"}

shutil.rmtree(ws, ignore_errors=True)
os.makedirs(out, exist_ok=True)

client = vitis.create_client()
client.set_workspace(ws)

plat = client.create_platform_component(
    name="zcu102_plat", hw_design="zcu102", os="standalone",
    cpu="psu_cortexa53_0", domain_name=domain,
    fsbl_target="psu_cortexa53_0", is_pmufw_req=True)
assert plat.build() == 0, "platform build failed"
export = os.path.join(ws, "zcu102_plat", "export", "zcu102_plat")

for name, defines in BUILDS.items():
    app = client.create_app_component(
        name=name, platform=os.path.join(export, "zcu102_plat.xpfm"), domain=domain,
        template="empty_application")
    app.import_files(from_loc=os.path.dirname(src), files=[os.path.basename(src)], dest_dir_in_cmp="src")
    app.set_app_config("USER_COMPILE_OPTIMIZATION_LEVEL", "-O0")
    app.set_app_config("USER_COMPILE_DEBUG_LEVEL", "-g")
    app.set_app_config("USER_COMPILE_OTHER_FLAGS", defines)
    app.set_app_config("USER_LINK_OTHER_FLAGS", "-Wl,--no-gc-sections")  # keep every global in the image
    assert app.build() == 0, name + " build failed"
vitis.dispose()

for name in BUILDS:
    shutil.copy(glob.glob(os.path.join(ws, name, "build", "**", name + ".elf"), recursive=True)[0], out)
for name in ("fsbl", "pmufw"):
    shutil.copy(os.path.join(export, "sw", "boot", name + ".elf"), out)
print("SW_DONE", out)
