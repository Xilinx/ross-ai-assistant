# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
"""Build an A53 and an R5 application and the boot software for a ZCU102 with headless Vitis.

Creates a standalone platform from the zcu102 board shortcut (the fixed hardware
platform that ships with Vitis; this also builds the FSBL and the PMU firmware)
with two domains, psu_cortexa53_0 and psu_cortexr5_1, builds one application per
domain with -O0 -g, and copies a53_app.elf, r5_app.elf, fsbl.elf and pmufw.elf
to <out_dir>.

Run with:  vitis -s build_sw.py a53_app.c r5_app.c <out_dir> [<workspace_dir>]
after `source <vitis-install>/settings64.sh`. The workspace (default
<out_dir>/ws) is a build intermediate. Takes several minutes.
"""
import glob
import os
import shutil
import sys

import vitis

a53_src, r5_src, out = (os.path.abspath(a) for a in sys.argv[1:4])
ws = os.path.abspath(sys.argv[4]) if len(sys.argv) > 4 else os.path.join(out, "ws")

shutil.rmtree(ws, ignore_errors=True)
os.makedirs(out, exist_ok=True)

client = vitis.create_client()
client.set_workspace(ws)

plat = client.create_platform_component(
    name="zcu102_plat", hw_design="zcu102", os="standalone",
    cpu="psu_cortexa53_0", domain_name="standalone_psu_cortexa53_0",
    fsbl_target="psu_cortexa53_0", is_pmufw_req=True)
plat.add_domain(cpu="psu_cortexr5_1", os="standalone", name="standalone_psu_cortexr5_1",
                display_name="standalone_psu_cortexr5_1")
assert plat.build() == 0, "platform build failed"
export = os.path.join(ws, "zcu102_plat", "export", "zcu102_plat")

for name, domain, src in (("a53_app", "standalone_psu_cortexa53_0", a53_src),
                          ("r5_app", "standalone_psu_cortexr5_1", r5_src)):
    app = client.create_app_component(
        name=name, platform=os.path.join(export, "zcu102_plat.xpfm"), domain=domain,
        template="empty_application")
    app.import_files(from_loc=os.path.dirname(src), files=[os.path.basename(src)], dest_dir_in_cmp="src")
    app.set_app_config("USER_COMPILE_OPTIMIZATION_LEVEL", "-O0")
    app.set_app_config("USER_COMPILE_DEBUG_LEVEL", "-g")
    app.set_app_config("USER_LINK_OTHER_FLAGS", "-Wl,--no-gc-sections")  # keep every global in the image
    assert app.build() == 0, name + " build failed"
vitis.dispose()

for name in ("a53_app", "r5_app"):
    shutil.copy(glob.glob(os.path.join(ws, name, "build", "**", name + ".elf"), recursive=True)[0], out)
for name in ("fsbl", "pmufw"):
    shutil.copy(os.path.join(export, "sw", "boot", name + ".elf"), out)
print("SW_DONE", out)
