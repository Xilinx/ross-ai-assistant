<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# Custom ops version history

This document lists the changes to the Custom Ops feature throughout VAIML versions.
Each version may deprecate and remove features. Please make sure you adapt your custom
ops in consequence using the migration guidelines.

## Version 6.4.0

### New features

- **PDLL matching:** Custom ops are now preferably matched using PDLL patterns.
  PDLL enables one to create custom ops not only out of ONNX custom ops, but
  also out of *any* ONNX op or group of ops:
  ```
  #include "shared/custom_ops.pdll"

  Pattern match_mul with benefit(0) {
      let mul = op<onnx.Mul>(a: Value<aType: Type>, b: Value<bType: Type>) -> (outType: Type);
      isTopLevel(mul);
      // This creates the `mydomain.mymul` custom op, implemented by the op
      // YAML given as the last argument.
      replace mul with createPythonCustomOp(mul, (a, b), "mydomain.mymul", "custom_mul.yaml");
  }
  ```
  One needs to create a PDLL pattern to match their ops (see the tutorials for
  examples), and pass the PDLL pattern through the compiler option
  `custom_ops_patterns`:
  ```json
  "custom_ops_patterns": {
    "post_frontend_mlir": ["custom_op_mul/custom_mul_match.pdll"]
  }
  ```

- **Multiple outputs.** A custom op can produce more than one output tensor.
  The outputs are available in the `opInterface` parameter of the `getTiling()`
  function:

  ```py
  def getTiling(opInterface: OpInterface, tiling: AieConfig):
    # Unpacking: outputs last
    ifm, wts, ofm1, ofm2 = opInterface
    # Or using an accessor
    ofm2 = opInterface.getResult(1)
  ```

- **Input broadcasting.** A kernel input can be delivered over a broadcast
  L3→L2 DMA channel that fans the same data out to every stamp that uses it,
  so it is read once from DDR instead of once per stamp.

  ```py
  def getTiling(opInterface: OpInterface, tiling: AieConfig):
    # Discovering broadcast channels
    print(tiling)
    # new channels:
    # L3->L2[shim=(col=7, row=0, port=0), mem=(col=3, row=0, port=0), broadcast]

    for stamp in tiling:
        initial_phase = stamp[0]
        l3_l2_channels = initial_phase.get_l3_to_l2_channels()
        # List all broadcast channels
        broadcast_channels = [ch for ch in l3_l2_channels if ch.is_broadcast]
        # Select one channel
        selected_ch = [ch for ch in l3_l2_channels if ch.is_broadcast]
  ```

- **Input / ouput padding:** One can pad the input and output tensors of a
  custom op. The padded data for input should be assumed to be garbage;
  the padded data on the output side will be truncated before the next
  layer is run.

  The functions `setExtendBefore`, `setExtendEnd` are provided to that
  effect:
  ```py
  def getTiling(
      opInterface: tensor_expr.OperatorInfo, tiling: tensor_expr.AieConfig
  ) -> None:
      ifm, wts, ofm = opInterface

      # bf16 DMA bursts are 32-bit granular, so round L_in up to even.
      L_in_onnx = ifm.getShape()[-1]
      ifm.setExtendEnd([0, 0, (-L_in_onnx) % 2])
  ```

### Breaking changes

- **PDLL pattern matching points:**
  The PDLL matching points have been changed, and so replaced:
  * `pre_onnx_mlir` for the input model (replaces `input`)
  * `post_frontend_mlir` for the MLIR after constant propagation, folding and
    shape inference (replaces `input_shape_inferred`).

- **Automatic padding:**
  The `auto_pad` configuration flag in the op YAML that instructed VAIML to pad
  custom ops to allow their tiling is gone. Instead, users are asked to do
  padding manually (see the "New features" subsection above).

### Deprecations

- **PDLL function:** The `createCustomOp` helper function to create a custom op
  in a PDLL pattern is deprecated.
  **Migration:** Replace calls to `createCustomOp` by calls to
  `createPythonCustomOp`.

- **`custom_ops` compiler option:** The `custom_ops` compiler option that was
  used to match ONNX custom ops is replaced by PDLL matching.
  **Migration:** Create a PDLL pattern to match the ONNX custom op that is to
  be matched. For instance:
  ```json
  "custom_ops": {"mydomain.myaddmul": {"op_config": "custom_addmul.yaml"}}
  ```
  is to be replaced by the PDLL patttern `custom_addmul.pdll`:
  ```
  Pattern match_myaddmul with benefit(0) {
      let custom = op<onnx.Custom>(a: Value<aType: Type>, b: Value<bType: Type>, c: Value<cType: Type>) {domain_name = attr<"\"mydomain\"">, function_name = attr<"\"myaddmul\"">} -> (outType: Type);
      isTopLevel(custom);
      replace custom with createPythonCustomOp(custom, (a, b, c), "mydomain.myaddmul", "custom_addmul.yaml");
  }
  ```
  and the compiler option:
  ```json
  "custom_ops_patterns": {
    "post_frontend_mlir": ["custom_addmul.pdll"]
  }
  ```
  This will match the ONNX op `mydomain.myaddmul` and use the same tiling script as
  in version 6.3.0.

- **The early-access `Tiling_4x4` Python tiling is deprecated.** Custom ops still
  using the `Tiling_4x4` tiling should be migrated to the `AieConfig` adapter.
  **The `Tiling_4x4` Python tiling will be removed in the next major version update.**

  **Migration:**
  In the tiling script, replace
  * the `Tiling_4x4` argument type by `AieConfig`,
  * uses of the `tiling` argument by `tiling[0][0]`; if your op was using two
    stamps, you can also use `tiling[1][0]` for the second stamp,
  * uses of `set_ifm_ddr_to_mem`, `set_wts_ddr_to_mem` by
    `set_l3_to_l2_transfer`. The `channel` argument can be obtained by using
    `get_l3_to_l2_channels`, and selecting one channel that targets the
    memory tile where the data is. See the tutorials for examples.
  * uses of `set_ifm_mem_to_core` and `set_wts_mem_to_core` by
    `set_l2_to_l1_transfer`, using `get_l2_to_l1_channels` whose
    `broadcast_on` argument will be resp. `COLUMNS` and `ROWS` to match the
    former IFM/WTS L2 to L1 distribution patterns;
  * uses of `set_ofm_core_to_mem` by `set_l1_to_l2_transfer`, and its
    associated `get_l1_to_l2_channels`;
  * uses of `set_ofm_mem_to_ddr` by `set_l2_to_l3_transfer`, and its
    associated `get_l2_to_l3_channels`.

  **Notice:** the last-tile shifting feature that was available in the
  `Tiling_4x4` overlay is not available in `AieConfig`. It is advised to pad
  the inputs to avoid shifting an otherwise out-of-bounds access.

## Version 6.3.0

This is the initial release of custom ops. Changes introduced in subsequent
versions will appear in this document.
