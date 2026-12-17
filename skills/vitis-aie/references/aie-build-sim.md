<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# AIE Component: Create, Compile (Vitis Python API)

Ground truth for the Python API flow, for both build targets (`x86sim`, `hw`). Works for any
AIE-capable Versal part (AI Core / AI Edge / Gen2, Premium VP2502/VP2802, RF); the examples below use the
vck190 part (`xcvc1902-vsva2197-2MP-e-S`) — substitute the part for your silicon.

## Create — `client.create_aie_component`

```python
comp = client.create_aie_component(name="my_aie", part="xcvc1902-vsva2197-2MP-e-S",
                                   template="empty")
# or platform="/path/to/platform.xpfm" instead of part=
# template="empty" (default; "empty_aie_component" is equivalent) or "installed_aie_examples/<name>"
```
- Requires `name` **and exactly one of `part` or `platform`** (errors if both
  omitted). Standalone create/compile is **part-based**; use `platform` only
  when targeting/integrating a specific platform.
- vck190 part = `xcvc1902-vsva2197-2MP-e-S`. Pick the part for the AIE silicon
  (Versal AI Core / AI Edge / Gen2, Premium VP2502/VP2802, RF).

## Add sources

Layout of the shipped examples, which is also the layout to expect from user sources:

| Path | Contents |
|------|----------|
| `src/project.cpp` | top: graph instance + `main()` (`init`/`run`/`end`) — the `top_level_file` |
| `src/project.h` | the `adf::graph` (kernels, PLIO/GMIO, connections) |
| `src/kernels.h`, `src/kernels/*.cc`, `src/kernels/include.h` | kernel declarations/implementations |
| `data/` | PLIO stimulus files (graph paths like `"data/input.txt"`) |

Import the design root with `import_files(from_loc="<design>")` (keeps `src/` and `data/`), then
`update_top_level_file("src/project.cpp")`. A file list also works:

```python
comp.import_files(from_loc="<dir>", files=["my_aie.h","my_aie.cpp",
                                           "my_aie_graph.h","my_aie_app.cpp"],
                  dest_dir_in_cmp="src")   # files= lands flat, in dest_dir_in_cmp (or the root)
comp.import_files(from_loc="<dir>", files=["input.txt"], dest_dir_in_cmp="data")   # stimulus goes to data/
comp.update_top_level_file(top_level_file="src/my_aie_app.cpp")   # the graph/app top, where it landed
# comp.change_cfg_file(cfg_file="<absolute path>/aie.cfg")  # build with the user's aie.cfg (2026.2; 2026.1: see gotcha 1)
```

## Compile

| build target | `comp.build(...)` | output |
|--------------|-------------------|--------|
| `x86sim` (default) | `comp.build(target="x86sim")` | `libadf.a` (functional) |
| `hw` | `comp.build(target="hw")` | `libadf.a` (cycle-accurate) |

`comp.build(target=...)` accepts only `x86sim` or `hw`, and returns `0`/SUCCESS on success.
This skill stops at `libadf.a`: simulation (`x86simulator` / `aiesimulator`) is not part of it.
Tell the user a simulation run is a separate step after a build (`aiesimulator` needs a `hw` build).

## Gotchas

1. **The AIE component ships its own cfg (`aiecompiler.cfg`), and only one is allowed.**
   `add_cfg_file` of a second fails with *"Multiple cfg files are not allowed"*. To build with the
   user's `aie.cfg`, swap it in: on 2026.2, `comp.change_cfg_file(cfg_file="<absolute path>/aie.cfg")`
   (copies it into the component); on 2026.1, copy it into the component folder, then
   `comp.remove_cfg_file(cfg_file="aiecompiler.cfg")` and `comp.add_cfg_file(cfg_file="aie.cfg")`
   (path relative to the component; an absolute path makes the build fail with "No rule to make
   target").
2. **Unconnected graph ports fail compile** — the top-level app must connect each graph
   `input_port`/`output_port` to a PLIO or GMIO.
3. **`__X86SIM__` / `__AIESIM__`** macros guard the app's `main()`; the standard
   `init()/run(n)/end()` testbench works for both.
4. If the hw build fails with bad_alloc in elfgen, limit parallel ELF generation: add Xelfgen=-j2 to the component's compiler options.
   `client.get_config_file("<ws>/<name>/aiecompiler.cfg").add_values(section="aie", key="Xelfgen", values=["-j2"])` (or the cfg you swapped in, gotcha 1), then rebuild.
