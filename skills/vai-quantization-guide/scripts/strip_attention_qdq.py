#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""Fix MHA attention paths for MX9MHAs*d*m*Adf PDLL pattern matching.

The MX9MHAs*d*m*Adf PDLL pattern expects:
  1. onnx.Gemm ops (not decomposed MatMul+Add) with constant biases
  2. No QDQ between BFP and compute in the attention path
  3. Residual Adds with bf16 Cast boundaries (prevents Reshape folding)

This script applies three fixes to a mixed INT8+MX9 model produced by
mha_pattern_quantize.py + mixed_precision_quantize.py:

  1. Fold MHA Gemm (QKV + O-proj) bias/weight DQL into constant initializers
     — prevents the ONNX-MLIR importer from decomposing Gemm into MatMul+Add
  2. Strip QL/DQL from internal attention activation paths
     — QKV Gemm output → MatMul, attn×V MatMul → O-proj Gemm input,
       O-proj Gemm output → post_reshape
  3. Convert residual Add QL/DQL to bf16 Cast round-trips
     — the Cast after the O-proj post_reshape prevents canonicalization from
       folding the Reshape (which would break the Gemm→Reshape PDLL match)
"""
import argparse
from collections import Counter, defaultdict

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper


def build_maps(graph):
    o2n = {}
    for n in graph.node:
        for o in n.output:
            o2n[o] = n
    i2c = defaultdict(list)
    for n in graph.node:
        for i in n.input:
            i2c[i].append(n)
    return o2n, i2c


def _topo_sort(graph):
    """Reorder graph.node into a valid topological order (Kahn's algorithm).

    Available tensors start from graph inputs and initializers; a node becomes
    ready once all of its (non-empty) inputs are produced.
    """
    available = {i.name for i in graph.initializer}
    available.update(vi.name for vi in graph.input)
    available.add("")

    pending = list(graph.node)
    ordered = []
    while pending:
        ready = [n for n in pending if all(i in available for i in n.input)]
        if not ready:
            # Unresolved inputs: append remainder in current order to avoid a
            # hang rather than dropping nodes.
            ordered.extend(pending)
            break
        for n in ready:
            ordered.append(n)
            for o in n.output:
                available.add(o)
        ready_ids = {id(n) for n in ready}
        pending = [n for n in pending if id(n) not in ready_ids]

    while graph.node:
        graph.node.pop()
    graph.node.extend(ordered)


def walk_fwd_qdq(start, i2c, stop):
    """Walk forward from start tensor, collecting QL/DQL pairs until a stop op."""
    pairs, cur, visited = [], start, set()
    while cur not in visited:
        visited.add(cur)
        cc = i2c.get(cur, [])
        if not cc:
            break
        c = cc[0]
        if c.op_type in stop:
            break
        if c.op_type == "QuantizeLinear":
            dl = i2c.get(c.output[0], [])
            if dl and dl[0].op_type == "DequantizeLinear":
                pairs.append((c.name, dl[0].name, c.input[0], dl[0].output[0]))
                cur = dl[0].output[0]
                continue
        cur = c.output[0]
    return pairs


def fold_dql(graph, dql, imap):
    """Constant-fold a DQL whose input is an initializer."""
    if dql.op_type != "DequantizeLinear":
        return None
    inp, sc = imap.get(dql.input[0]), imap.get(dql.input[1])
    if not inp or not sc:
        return None
    ia = numpy_helper.to_array(inp).astype(np.float32)
    sa = numpy_helper.to_array(sc).astype(np.float32)
    zp = (
        numpy_helper.to_array(imap[dql.input[2]]).astype(np.float32)
        if len(dql.input) > 2 and dql.input[2] in imap
        else np.zeros_like(ia, dtype=np.float32)
    )
    nm = dql.output[0] + "_folded"
    return nm, numpy_helper.from_array(((ia - zp) * sa).astype(np.float32), name=nm)


def fix_model(mp, op, ln_precision="i8", residual_precision="bf16"):
    model = onnx.load(mp)
    g = model.graph
    imap = {i.name: i for i in g.initializer}
    o2n, i2c = build_maps(g)
    rm, ni = set(), []

    # Identify MHA Gemms
    qkv_names = {
        n.name
        for n in g.node
        if n.op_type == "Gemm"
        and any(n.name.endswith(s) for s in ("_qkv0", "_qkv1", "_qkv2"))
    }
    smx = [n for n in g.node if n.op_type == "Softmax"]
    avmm = []
    for s in smx:
        # Walk forward from Softmax output through BFP and Q/DQ to find attn×V MatMul
        cur = s.output[0]
        for _ in range(8):
            cc = i2c.get(cur, [])
            if not cc:
                break
            c = cc[0]
            if c.op_type == "MatMul":
                avmm.append(c)
                break
            if c.op_type in (
                "BFPQuantizeDequantize",
                "QuantizeLinear",
                "DequantizeLinear",
            ):
                cur = c.output[0]
                continue
            break
    oproj_names = set()
    for mm in avmm:
        cur, vis = mm.output[0], set()
        while cur not in vis:
            vis.add(cur)
            cc = i2c.get(cur, [])
            if not cc:
                break
            c = cc[0]
            if c.op_type == "Gemm" and "_qkv" not in c.name:
                oproj_names.add(c.name)
                break
            cur = c.output[0]
    mha_gemm_names = qkv_names | oproj_names
    print(
        f"MHA Gemms: {len(mha_gemm_names)} ({len(qkv_names)} QKV + {len(oproj_names)} Oproj)"
    )

    # Step 1: Fold MHA Gemm bias & weight DQL
    for gm in [n for n in g.node if n.op_type == "Gemm" and n.name in mha_gemm_names]:
        if len(gm.input) >= 3:
            bp = o2n.get(gm.input[2])
            if bp and bp.op_type == "DequantizeLinear":
                r = fold_dql(g, bp, imap)
                if r:
                    ni.append(r[1])
                    imap[r[0]] = r[1]
                    gm.input[2] = r[0]
                    if all(c.name == gm.name for c in i2c.get(bp.output[0], [])):
                        rm.add(bp.name)
        wp = o2n.get(gm.input[1])
        if wp and "BFPQuantizeDequantize" in wp.op_type:
            bp2 = o2n.get(wp.input[0])
            if bp2 and bp2.op_type == "DequantizeLinear":
                r = fold_dql(g, bp2, imap)
                if r:
                    ni.append(r[1])
                    imap[r[0]] = r[1]
                    wp.input[0] = r[0]
                    if all(c.name == wp.name for c in i2c.get(bp2.output[0], [])):
                        rm.add(bp2.name)
        elif wp and wp.op_type == "DequantizeLinear":
            r = fold_dql(g, wp, imap)
            if r:
                ni.append(r[1])
                imap[r[0]] = r[1]
                gm.input[1] = r[0]
                if all(c.name == gm.name for c in i2c.get(wp.output[0], [])):
                    rm.add(wp.name)

    o2n, i2c = build_maps(g)

    # Step 2: Strip attention-path QDQ
    qkv = [n for n in g.node if n.op_type == "Gemm" and n.name in qkv_names]
    oproj = [n for n in g.node if n.op_type == "Gemm" and n.name in oproj_names]
    ap = []
    stop = {
        "BFPQuantizeDequantize",
        "MatMul",
        "Softmax",
        "AMDQuarkBFPQuantizeDequantizeOp",
    }
    for gm in qkv:
        ap.extend(walk_fwd_qdq(gm.output[0], i2c, stop))
    for mm in avmm:
        ap.extend(walk_fwd_qdq(mm.output[0], i2c, {"Gemm"}))
    for gm in oproj:
        ap.extend(
            walk_fwd_qdq(gm.output[0], i2c, {"Reshape", "Add", "BFPQuantizeDequantize"})
        )

    # Also strip Q/DQ between BFP outputs and attention ops (Softmax, MatMul, BFP)
    # and between O-proj OFM BFP and post-Reshape
    mha_bfps = [
        n
        for n in g.node
        if n.op_type == "BFPQuantizeDequantize"
        and n.name not in qkv_names
        and "weight" not in n.name.lower()
        and "ifm" not in n.name
    ]
    for bfp in mha_bfps:
        ap.extend(
            walk_fwd_qdq(
                bfp.output[0],
                i2c,
                {
                    "MatMul",
                    "Softmax",
                    "BFPQuantizeDequantize",
                    "Gemm",
                    "Reshape",
                    "Transpose",
                },
            )
        )

    # Strip Q/DQ between O-proj post_reshape and the residual Add.
    # Only in bf16 residual mode: this removes the O-proj output quantization so
    # the MHA-branch operand reaches the Add as bf16. In i8 mode we KEEP it so
    # the residual Add has i8 on both operands (VINT8 add).
    if residual_precision == "bf16":
        for gm in oproj:
            cur = gm.output[0]
            for _ in range(10):
                cc = i2c.get(cur, [])
                if not cc:
                    break
                c = cc[0]
                if c.op_type == "Reshape":
                    ap.extend(
                        walk_fwd_qdq(
                            c.output[0], i2c, {"Add", "Reshape", "LayerNormalization"}
                        )
                    )
                    break
                cur = c.output[0]

    print(f"Stripping {len(ap)} attention QDQ pairs")

    rw = {}
    for ql, dl, qi, do in ap:
        rw[do] = qi
        rm.add(ql)
        rm.add(dl)

    # Step 3: Convert CARRY-PATH Add output QL/DQL to bf16 Cast.
    # When ln_precision="bf16", also convert ALL layer-path (Add→QL→DQL→LN) QDQ.
    # When ln_precision="i8" (default), layer-path QDQ stays as-is.
    # When residual_precision="i8", the carry-path Add QDQ is KEPT as INT8
    # (VINT8 residual adds) instead of being converted to bf16 Cast.
    add_nodes = [
        n for n in g.node if n.op_type == "Add" and n.name.startswith("node_add")
    ]
    promote_ln = ln_precision == "bf16"
    convert_carry = residual_precision == "bf16"

    # value_info lookup so the QL→Cast conversion can correct the intermediate
    # tensor's dtype (see below); Quark leaves it typed INT8 from the original
    # QuantizeLinear, which fails ORT's type check once it becomes a bf16 Cast.
    vi_map = {v.name: v for v in g.value_info}

    converted = 0
    layer_converted = 0
    for add_n in add_nodes:
        add_out = add_n.output[0]
        ql_nodes = [
            n
            for n in i2c.get(add_out, [])
            if n.op_type == "QuantizeLinear" and n.input[0] == add_out
        ]
        for ql in ql_nodes:
            ql_out = ql.output[0]
            dq_list = [
                n
                for n in i2c.get(ql_out, [])
                if n.op_type == "DequantizeLinear" and n.input[0] == ql_out
            ]
            if not dq_list:
                continue
            dq = dq_list[0]
            dq_consumers = i2c.get(dq.output[0], [])
            feeds_add = any(c.op_type == "Add" for c in dq_consumers)
            feeds_reshape_add = any(
                c.op_type == "Reshape"
                and any(c2.op_type == "Add" for c2 in i2c.get(c.output[0], []))
                for c in dq_consumers
            )
            is_carry = feeds_add or feeds_reshape_add
            feeds_ln = any(c.op_type == "LayerNormalization" for c in dq_consumers)
            is_layer_bf16 = feeds_ln and promote_ln
            convert_this_carry = is_carry and convert_carry
            if not convert_this_carry and not is_layer_bf16:
                continue
            ql.ClearField("input")
            ql.input.append(add_out)
            ql.op_type = "Cast"
            ql.domain = ""
            ql.ClearField("attribute")
            ql.attribute.append(helper.make_attribute("to", TensorProto.BFLOAT16))
            dq.ClearField("input")
            dq.input.append(ql_out)
            dq.op_type = "Cast"
            dq.domain = ""
            dq.ClearField("attribute")
            dq.attribute.append(helper.make_attribute("to", TensorProto.FLOAT))
            # The tensor between the two Casts now carries bf16, not the INT8
            # left over from the original QuantizeLinear output value_info.
            vi = vi_map.get(ql_out)
            if vi is not None:
                vi.type.tensor_type.elem_type = TensorProto.BFLOAT16
            if is_layer_bf16:
                layer_converted += 1
            else:
                converted += 1
    print(f"Converted {converted} carry-path Add output QDQ to bf16 Cast")
    if not convert_carry:
        print("Residual adds kept as INT8 (--residual-precision i8)")
    if promote_ln:
        print(
            f"Converted {layer_converted} layer-path Add→LN QDQ to bf16 Cast "
            f"(--ln-precision bf16)"
        )

    # Apply rewiring
    for n in g.node:
        for i, inp in enumerate(n.input):
            if inp in rw:
                n.input[i] = rw[inp]

    keep = [n for n in g.node if n.name not in rm]
    while g.node:
        g.node.pop()
    g.node.extend(keep)
    g.initializer.extend(ni)

    # Cleanup orphans
    used = set()
    for n in g.node:
        for i in n.input:
            used.add(i)
    for o in g.output:
        used.add(o.name)
    ki = [i for i in g.initializer if i.name in used]
    while g.initializer:
        g.initializer.pop()
    g.initializer.extend(ki)
    no = set()
    for n in g.node:
        for o in n.output:
            no.add(o)
    kv = [v for v in g.value_info if v.name in no or v.name in used]
    while g.value_info:
        g.value_info.pop()
    g.value_info.extend(kv)

    # Topologically re-sort nodes (surgery above can leave them out of order)
    _topo_sort(g)

    ops = Counter(n.op_type for n in g.node)
    print(
        f"Post-fix: Gemm={ops.get('Gemm', 0)} MatMul={ops.get('MatMul', 0)} "
        f"BFP={ops.get('BFPQuantizeDequantize', 0)} "
        f"QL={ops.get('QuantizeLinear', 0)} DQL={ops.get('DequantizeLinear', 0)} "
        f"Cast={ops.get('Cast', 0)}"
    )
    onnx.save(model, op)
    print(f"Saved to {op}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("input", help="Input ONNX model (INT8+MX9 from Quark)")
    p.add_argument("output", help="Output ONNX model (fixed for PDLL matching)")
    p.add_argument(
        "--ln-precision",
        choices=["i8", "bf16"],
        default="i8",
        help="LayerNorm precision: i8 keeps all LNs in INT8, "
        "bf16 converts all Add→LN QDQ to bf16 Cast (default: i8)",
    )
    p.add_argument(
        "--residual-precision",
        choices=["i8", "bf16"],
        default="bf16",
        help="Residual (carry-path) Add precision: bf16 converts carry-path "
        "Add QDQ to bf16 Cast, i8 keeps them as INT8 VINT8 adds (default: bf16)",
    )
    a = p.parse_args()
    fix_model(
        a.input,
        a.output,
        ln_precision=a.ln_precision,
        residual_precision=a.residual_precision,
    )
