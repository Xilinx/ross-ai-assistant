<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

# addsub

A custom op with **two outputs**. Two inputs `x` and `y` of shape `[2, 64]`
give:

```
sum  = x + y
diff = x - y
```

## The model and the pattern

The model has a standard ONNX `Add` and `Sub` of the same inputs:

```
sum = Add(x, y)
diff = Sub(x, y)
```

The PDLL pattern
`custom_op_addsub/custom_addsub_match.pdll` matches
both ops and fuses them into one custom op, `mydomain.addsub`:

```
let add = op<onnx.Add>(x: Value<xType: Type>, y: Value<yType: Type>) -> (sumType: Type);
let sub = op<onnx.Sub>(x, y) -> (diffType: Type);
rewrite add with {
    let custom = createPythonCustomOpWithResultTypes(add, (x, y), (sumType, diffType), "mydomain.addsub", "custom_addsub.yaml");
    replace add with custom.0;
    replace sub with custom.1;
};
```

`createPythonCustomOpWithResultTypes` is `createPythonCustomOp` with the
custom op's result types given explicitly, here one per fused op. Result 0
replaces the `Add` and result 1 the `Sub`. The custom op is created right after
its last input, so this works whichever of the `Add` and the `Sub` comes first.
Since the model only has standard ops, onnxruntime needs no custom op
registration.

## The tiling

`custom_op_addsub/custom_addsub_tiling.py` unpacks
the inputs and the outputs, in the order of the PDLL pattern:

```py
x, y = opInterface.operandInfo
sum_out, diff_out = opInterface.resultInfo
```

A core has a single output channel, so the outputs are split by column:

- the cores of columns 0 and 1 compute `x + y`, the cores of columns 2 and 3
  compute `x - y`; the kernel picks the operation from its column;
- each half covers all the elements and fills its own L2 buffer;
- each L2 buffer is written to its own output, on its own L2 -> DDR channel:

```py
for channel, buf, out in zip(l2_l3, out_l2, (sum_out, diff_out)):
    stamp.set_l2_to_l3_transfer(channel, buf.Reshape([N]), out.getTensorVar().Reshape([N]))
```

Every output of a custom op gets its own DDR buffer, data type and port.

## Running it

Run from this directory, with the TA virtual environment active:

```
python run.py
```

This compiles the model for x86sim (`vitisai_config.json`), runs it, and
checks `sum` and `diff` against NumPy. The inputs are small integers, which
bfloat16 represents exactly, so the check is exact.
