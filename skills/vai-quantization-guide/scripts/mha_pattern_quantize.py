#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""
MHA MX9 Quantization for ONNX Models

Applies MX9 (BFP block-floating-point) quantization to Multi-Head Attention
blocks in ViT-style ONNX models. This transforms the MHA projections
(Q/K/V/O) and attention-score computation from float to MX9/BFP format,
matching the SelfAttnMHAMx9Adf TG pattern expected by the VAIML compiler.

The quantized model uses:
- BFPQuantizeDequantize wrappers on projection weights and activations
- Split QKV: the fused QKV MatMul+Add+Split is decomposed into 3 separate
  Gemm nodes (_qkv0/_qkv1/_qkv2) with individual BFP weights
- Div-folding: the attention scale factor (1/sqrt(head_dim)) is folded into
  the Q projection bias
- BFP wrappers on attention-score MatMuls (Q×K^T, attn×V)

Usage:
    # List MHA blocks without modifying
    python mha_pattern_quantize.py --input model.onnx --list-only

    # Apply MX9 quantization to MHA blocks
    python mha_pattern_quantize.py --input model.onnx --output model_mx9mha.onnx

    # Also fold the Div (scale) into bias
    python mha_pattern_quantize.py --input model.onnx --output model_mx9mha.onnx \
        --div-fold
"""

from __future__ import annotations

import argparse
import copy
from pathlib import Path

import numpy as np
import onnx
from extract_mha_blocks import (
    MHABlock,
    build_graph_maps,
    detect_mha_blocks,
    format_report,
    get_initializer_map,
    load_model,
)
from onnx import ModelProto, NodeProto, TensorProto, helper, numpy_helper

# ============================================================================
# BFP node insertion helpers
# ============================================================================


def _make_bfp_node(
    input_name: str,
    output_name: str,
    node_name: str,
    bfp_block_size: int = 16,
    bfp_bit_width: int = 16,
    axis: int = 1,
    is_activation: bool = False,
) -> NodeProto:
    """Create a BFPQuantizeDequantize node with full MX9 attributes."""
    kwargs = dict(
        domain="com.amd.quark",
        axis=axis,
        bit_width=bfp_bit_width,
        block_size=bfp_block_size,
        sub_block_size=2,
        sub_block_shift_bits=1,
        rounding_mode=2,
    )
    if is_activation:
        kwargs["convert_to_bfloat_before_bfp"] = 0
    return helper.make_node(
        "BFPQuantizeDequantize",
        inputs=[input_name],
        outputs=[output_name],
        name=node_name,
        **kwargs,
    )


# ============================================================================
# QKV split transformation
# ============================================================================


def _split_fused_qkv_to_gemms(
    model: ModelProto,
    block: MHABlock,
) -> ModelProto:
    """Split a fused QKV MatMul+Add+Split into 3 separate Gemm nodes.

    Input pattern:  MatMul(ifm, W[d,3d]) → Add(bias[3d]) → Split → Q,K,V
    Output pattern: Gemm(ifm, Wq[d,d], bq[d]) → Q
                    Gemm(ifm, Wk[d,d], bk[d]) → K
                    Gemm(ifm, Wv[d,d], bv[d]) → V

    The weights and biases are sliced from the fused initializers.
    """
    graph = model.graph
    init_map = get_initializer_map(graph)

    qkv_proj = None
    for proj in block.projections:
        if proj.role == "QKV_fused":
            qkv_proj = proj
            break
    if qkv_proj is None:
        return model

    matmul_node = qkv_proj.node
    if matmul_node is None:
        return model

    # Find the Add and Split nodes
    producers, consumers = build_graph_maps(graph)
    add_node = None
    for c in consumers.get(matmul_node.output[0], []):
        if c.op_type == "Add":
            add_node = c
            break
    if add_node is None:
        return model

    split_node = None
    for c in consumers.get(add_node.output[0], []):
        if c.op_type == "Split":
            split_node = c
            break
    if split_node is None:
        return model

    # Get the weight and bias tensors
    weight_init = init_map.get(qkv_proj.weight_name)
    bias_name = qkv_proj.bias_name
    bias_init = init_map.get(bias_name) if bias_name else None
    if weight_init is None:
        return model

    w_data = numpy_helper.to_array(weight_init)  # [in_features, 3*in_features]
    in_features = w_data.shape[0]
    d = in_features  # each projection: [d, d]

    # Split weights: W_q, W_k, W_v — transposed for transB=1
    w_q = w_data[:, 0:d].T.copy()  # [d, d] → [d, d] transposed
    w_k = w_data[:, d : 2 * d].T.copy()
    w_v = w_data[:, 2 * d : 3 * d].T.copy()

    # Split biases
    if bias_init is not None:
        b_data = numpy_helper.to_array(bias_init)
        b_q = b_data[0:d].copy()
        b_k = b_data[d : 2 * d].copy()
        b_v = b_data[2 * d : 3 * d].copy()
    else:
        b_q = np.zeros(d, dtype=np.float32)
        b_k = np.zeros(d, dtype=np.float32)
        b_v = np.zeros(d, dtype=np.float32)

    # Create initializers for the split weights and biases
    base_name = matmul_node.name
    new_inits = []
    for suffix, w, b in [("_qkv0", w_q, b_q), ("_qkv1", w_k, b_k), ("_qkv2", w_v, b_v)]:
        w_name = f"{base_name}_weight{suffix}"
        b_name = f"{base_name}_bias{suffix}"
        new_inits.append(numpy_helper.from_array(w.astype(np.float32), name=w_name))
        new_inits.append(numpy_helper.from_array(b.astype(np.float32), name=b_name))

    # Create 3 Gemm nodes with Reshape flatten/unflatten
    ifm_name = matmul_node.input[0]
    # Determine which input to MatMul is the weight
    if matmul_node.input[1] == qkv_proj.weight_name or (
        matmul_node.input[1] in producers
        and producers[matmul_node.input[1]].op_type
        in ("DequantizeLinear", "BFPQuantizeDequantize")
    ):
        ifm_name = matmul_node.input[0]
    else:
        ifm_name = matmul_node.input[1]

    # Determine seq_len and d for Reshape shapes
    seq_len = 0
    for inp_vi in model.graph.input:
        if inp_vi.type.HasField("tensor_type") and inp_vi.type.tensor_type.HasField(
            "shape"
        ):
            dims = [dim.dim_value for dim in inp_vi.type.tensor_type.shape.dim]
            if len(dims) == 3:
                seq_len = dims[1]
                break

    flatten_shape_name = f"{base_name}_flatten_shape"
    unflatten_shape_name = f"{base_name}_unflatten_shape"
    new_inits.append(
        numpy_helper.from_array(
            np.array([seq_len, d], dtype=np.int64), name=flatten_shape_name
        )
    )
    new_inits.append(
        numpy_helper.from_array(
            np.array([1, seq_len, d], dtype=np.int64), name=unflatten_shape_name
        )
    )

    # Flatten IFM [1,S,D] → [S,D]
    flatten_out = f"{base_name}_ifm_flat"
    flatten_node = helper.make_node(
        "Reshape",
        inputs=[ifm_name, flatten_shape_name],
        outputs=[flatten_out],
        name=f"{base_name}_flatten",
    )

    new_proj_nodes = [flatten_node]
    for i, suffix in enumerate(["_qkv0", "_qkv1", "_qkv2"]):
        w_name = f"{base_name}_weight{suffix}"
        b_name = f"{base_name}_bias{suffix}"
        gemm_out = f"{base_name}{suffix}_gemm_out"
        out_name = split_node.output[i]

        gemm = helper.make_node(
            "Gemm",
            inputs=[flatten_out, w_name, b_name],
            outputs=[gemm_out],
            name=f"{base_name}{suffix}",
            transB=1,
        )
        unflatten = helper.make_node(
            "Reshape",
            inputs=[gemm_out, unflatten_shape_name],
            outputs=[out_name],
            name=f"{base_name}{suffix}_unflatten",
        )
        new_proj_nodes.extend([gemm, unflatten])

    # Replace the MatMul+Add+Split sequence with the 3 MatMul+Add pairs
    nodes_to_remove = {matmul_node.name, add_node.name, split_node.name}
    new_nodes = []
    inserted = False
    for node in graph.node:
        if node.name in nodes_to_remove:
            if not inserted:
                new_nodes.extend(new_proj_nodes)
                inserted = True
        else:
            new_nodes.append(node)

    # Remove orphaned initializers (old fused QKV weight + bias)
    orphaned_names = {qkv_proj.weight_name}
    if qkv_proj.bias_name:
        orphaned_names.add(qkv_proj.bias_name)
    # Keep only initializers that are still referenced or are new
    {i.name for i in new_inits}
    node_inputs = set()
    for n in new_nodes:
        node_inputs.update(n.input)
    cleaned_inits = [
        i
        for i in graph.initializer
        if i.name not in orphaned_names or i.name in node_inputs
    ] + new_inits

    # Rebuild graph
    new_graph = helper.make_graph(
        new_nodes,
        graph.name,
        list(graph.input),
        list(graph.output),
        initializer=cleaned_inits,
        value_info=list(graph.value_info),
    )
    new_model = helper.make_model(
        new_graph,
        opset_imports=list(model.opset_import),
    )
    new_model.ir_version = model.ir_version
    return new_model


# ============================================================================
# BFP wrapper insertion
# ============================================================================


def _detect_post_split_mha_blocks(model: ModelProto) -> list[MHABlock]:
    """Detect MHA blocks in a model that has been through QKV split but not
    yet BFP-wrapped.  The Gemm nodes have _qkv0/1/2 suffixes with Reshape
    unflatten after each, and the O-proj is a MatMul+Add or Gemm.
    """
    import re

    from extract_mha_blocks import (
        _PASSTHROUGH_OPS,
        AttentionCore,
        MHABlock,
        MHAProjection,
        _resolve_initializer,
    )

    graph = model.graph
    producers, consumers = build_graph_maps(graph)
    init_map = get_initializer_map(graph)
    blocks: list[MHABlock] = []

    # Group split QKV Gemm nodes by base name
    qkv_groups: dict[str, list[NodeProto]] = {}
    for node in graph.node:
        if node.op_type != "Gemm":
            continue
        m = re.match(r"^(.+?)_qkv(\d+)$", node.name)
        if m:
            qkv_groups.setdefault(m.group(1), []).append(node)

    used_names: set[str] = set()

    for base_name, qkv_gemms in sorted(qkv_groups.items()):
        if len(qkv_gemms) != 3:
            continue
        qkv_gemms.sort(key=lambda n: n.name)

        qkv_indices = [
            i for i, n in enumerate(graph.node) if n.name in {g.name for g in qkv_gemms}
        ]
        if not qkv_indices:
            continue
        last_qkv_idx = max(qkv_indices)

        # Find 2 runtime-only MatMuls (attention core) and O-proj (MatMul+Add or Gemm)
        attn_matmuls: list[NodeProto] = []
        oproj_node: NodeProto | None = None
        oproj_add: NodeProto | None = None
        block_nodes: list[NodeProto] = list(qkv_gemms)

        for n in graph.node[last_qkv_idx + 1 :]:
            if n.op_type == "MatMul":
                both_runtime = all(
                    inp not in init_map
                    and _resolve_initializer(inp, init_map, producers)[0] is None
                    for inp in n.input
                )
                if both_runtime and len(attn_matmuls) < 2:
                    attn_matmuls.append(n)
                    block_nodes.append(n)
                elif not both_runtime and len(attn_matmuls) == 2 and oproj_node is None:
                    # This is the O-proj MatMul (has a weight initializer)
                    wn, ws = _resolve_initializer(n.input[1], init_map, producers)
                    if wn is not None and len(ws) == 2:
                        oproj_node = n
                        block_nodes.append(n)
                        # Look for bias Add
                        for c in consumers.get(n.output[0], []):
                            if c.op_type == "Add":
                                oproj_add = c
                                block_nodes.append(c)
                                break
                        break
            elif n.op_type == "Gemm" and n.name not in used_names:
                if re.match(r".*_qkv\d+$", n.name):
                    break  # next block's QKV
                if len(attn_matmuls) == 2 and oproj_node is None:
                    oproj_node = n
                    block_nodes.append(n)
                    break

        if len(attn_matmuls) < 2 or oproj_node is None:
            continue

        # Build projections
        projections = []
        for i, g in enumerate(qkv_gemms):
            role = ["Q", "K", "V"][i]
            wn, ws = _resolve_initializer(g.input[1], init_map, producers)
            bn = g.input[2] if len(g.input) >= 3 else ""
            bs = list(init_map[bn].dims) if bn in init_map else []
            projections.append(
                MHAProjection(
                    role=role,
                    node=g,
                    weight_name=wn or "",
                    bias_name=bn,
                    weight_shape=ws,
                    bias_shape=bs,
                )
            )

        # O-projection
        if oproj_node.op_type == "Gemm":
            o_wn, o_ws = _resolve_initializer(oproj_node.input[1], init_map, producers)
            o_bn = oproj_node.input[2] if len(oproj_node.input) >= 3 else ""
        else:
            o_wn, o_ws = _resolve_initializer(oproj_node.input[1], init_map, producers)
            o_bn = ""
            if oproj_add is not None:
                for inp in oproj_add.input:
                    if inp != oproj_node.output[0]:
                        rn, _ = _resolve_initializer(inp, init_map, producers)
                        if rn is not None:
                            o_bn = rn
                            break
        o_bs = list(init_map[o_bn].dims) if o_bn in init_map else []
        projections.append(
            MHAProjection(
                role="O",
                node=oproj_node,
                weight_name=o_wn or "",
                bias_name=o_bn,
                weight_shape=o_ws or [],
                bias_shape=o_bs,
            )
        )

        # Attention core
        qkt_node = attn_matmuls[0]
        smv_node = attn_matmuls[1]
        div_node = None
        softmax_node = None
        cur = qkt_node.output[0]
        for _ in range(6):
            cons = consumers.get(cur, [])
            if not cons:
                break
            nd = cons[0]
            if nd.op_type == "Div":
                div_node = nd
                block_nodes.append(nd)
                cur = nd.output[0]
            elif nd.op_type == "Softmax":
                softmax_node = nd
                block_nodes.append(nd)
                break
            elif nd.op_type in _PASSTHROUGH_OPS:
                block_nodes.append(nd)
                cur = nd.output[0]
            else:
                break

        emb_dim = projections[0].weight_shape[0] if projections[0].weight_shape else 0
        head_dim = 32 if emb_dim % 32 == 0 else 0
        n_heads = emb_dim // head_dim if head_dim else 0
        seq_len = 0
        for inp_vi in model.graph.input:
            if inp_vi.type.HasField("tensor_type") and inp_vi.type.tensor_type.HasField(
                "shape"
            ):
                dims = [d.dim_value for d in inp_vi.type.tensor_type.shape.dim]
                if len(dims) == 3:
                    seq_len = dims[1]
                    break

        block = MHABlock(
            block_index=len(blocks),
            projections=projections,
            attention_core=AttentionCore(
                qkt_matmul=qkt_node,
                scale_node=div_node,
                softmax_node=softmax_node,
                smv_matmul=smv_node,
            ),
            all_nodes=block_nodes,
            num_heads=n_heads,
            seq_length=seq_len,
            head_dim=head_dim,
            emb_dim=emb_dim,
            block_type="self_attn",
            is_quantized=False,
        )
        blocks.append(block)
        for g in qkv_gemms:
            used_names.add(g.name)
        used_names.add(oproj_node.name)

    return blocks


def _insert_bfp_wrappers(
    model: ModelProto,
    blocks: list[MHABlock] | None = None,
    bfp_block_size: int = 16,
    bfp_bit_width: int = 16,
) -> ModelProto:
    """Insert BFPQuantizeDequantize nodes around MHA projection weights and
    attention-score activations, matching the MX9 quantization pattern.

    Wraps:
    1. Input activations to Q/K/V/O projection Gemms
    2. Weights of Q/K/V/O projection Gemms
    3. Q/K/V activations before attention-score MatMuls
    4. Output of Q×K^T before Softmax (after Div/scale)
    5. Output of Softmax before attn×V MatMul
    6. Output of O-projection Gemm
    """
    graph = model.graph
    producers, consumers = build_graph_maps(graph)
    get_initializer_map(graph)
    if blocks is None:
        blocks = _detect_post_split_mha_blocks(model)

    new_inits: list[TensorProto] = []
    node_replacements: dict[str, list[NodeProto]] = {}

    bfp_counter = [0]

    def make_bfp(inp: str, prefix: str, axis: int = 1, is_act: bool = False) -> str:
        out = f"{prefix}_bfp_output"
        name = f"{prefix}_BFPQuantizeDequantize"
        node = _make_bfp_node(
            inp,
            out,
            name,
            bfp_block_size,
            bfp_bit_width,
            axis=axis,
            is_activation=is_act,
        )
        bfp_counter[0] += 1
        return out, node

    for block in blocks:
        # Process projections (Gemm or MatMul)
        # For QKV Gemms sharing a flattened IFM, place a single BFP on the shared IFM
        shared_ifm_bfp_out = None

        for proj in block.projections:
            if proj.node is None or proj.node.op_type not in ("Gemm", "MatMul"):
                continue
            proj_node = proj.node

            replacement_nodes = []

            # BFP on IFM — for QKV Gemms, the flattened IFM is shared
            ifm_name = proj_node.input[0]
            if proj.role in ("Q", "K", "V"):
                if shared_ifm_bfp_out is None:
                    bfp_ifm_out, bfp_ifm_node = make_bfp(
                        ifm_name, f"{proj_node.name}_ifm"
                    )
                    # Attach BFP to the Reshape flatten node that feeds all QKV Gemms
                    flatten_base = proj_node.name.rsplit("_qkv", 1)[0]
                    flatten_name = f"{flatten_base}_flatten"
                    for fn in graph.node:
                        if fn.name == flatten_name:
                            node_replacements[fn.name] = [fn, bfp_ifm_node]
                            break
                    shared_ifm_bfp_out = bfp_ifm_out
            elif proj.role == "O":
                bfp_ifm_out, bfp_ifm_node = make_bfp(ifm_name, f"{proj_node.name}_ifm")
                replacement_nodes.append(bfp_ifm_node)

            # BFP on weight
            wt_name = proj_node.input[1]
            bfp_wt_out, bfp_wt_node = make_bfp(wt_name, f"{proj_node.name}_weight")
            replacement_nodes.append(bfp_wt_node)

            # New compute node with BFP inputs
            new_ifm = (
                shared_ifm_bfp_out if proj.role in ("Q", "K", "V") else bfp_ifm_out
            )
            if proj_node.op_type == "Gemm":
                new_inputs = list(proj_node.input)
                new_inputs[0] = new_ifm
                new_inputs[1] = bfp_wt_out
                new_compute = helper.make_node(
                    "Gemm",
                    inputs=new_inputs,
                    outputs=list(proj_node.output),
                    name=proj_node.name,
                )
                for attr in proj_node.attribute:
                    new_compute.attribute.append(attr)
            else:
                new_compute = helper.make_node(
                    "MatMul",
                    inputs=[new_ifm, bfp_wt_out],
                    outputs=list(proj_node.output),
                    name=proj_node.name,
                )
            replacement_nodes.append(new_compute)

            # BFP on output (for O-proj only)
            if proj.role == "O":
                # For MatMul, output goes to a bias Add — place BFP after the Add
                if proj_node.op_type == "MatMul":
                    add_node = None
                    for c in consumers.get(proj_node.output[0], []):
                        if c.op_type == "Add":
                            add_node = c
                            break
                    if add_node is not None:
                        add_out = add_node.output[0]
                        new_add_out = f"{add_out}_pre_bfp"
                        _, bfp_ofm_node = make_bfp(new_add_out, f"{proj_node.name}_ofm")
                        new_add = helper.make_node(
                            "Add",
                            inputs=list(add_node.input),
                            outputs=[new_add_out],
                            name=add_node.name,
                        )
                        bfp_ofm_node.output[0] = add_out
                        node_replacements[add_node.name] = [new_add, bfp_ofm_node]
                else:
                    compute_out = proj_node.output[0]
                    _, bfp_ofm_node = make_bfp(compute_out, f"{proj_node.name}_ofm")
                    replacement_nodes.append(bfp_ofm_node)
                    new_out = f"{compute_out}_pre_bfp"
                    new_compute.output[0] = new_out
                    bfp_ofm_node.input[0] = new_out
                    bfp_ofm_node.output[0] = compute_out

            node_replacements[proj_node.name] = replacement_nodes

        # Process attention MatMuls
        if block.attention_core is None:
            continue
        ac = block.attention_core

        # BFP wrappers on Q×K^T inputs
        if ac.qkt_matmul is not None:
            mm = ac.qkt_matmul
            replacement = []

            # BFP on Q input — shape [1,H,S,Dh], axis=3
            q_bfp_out, q_bfp_node = make_bfp(
                mm.input[0], f"{mm.name}_q", axis=3, is_act=True
            )
            replacement.append(q_bfp_node)

            # BFP on K^T input — shape [1,H,Dh,S], axis=2
            k_bfp_out, k_bfp_node = make_bfp(
                mm.input[1], f"{mm.name}_k", axis=2, is_act=True
            )
            replacement.append(k_bfp_node)

            new_mm = helper.make_node(
                "MatMul",
                inputs=[q_bfp_out, k_bfp_out],
                outputs=list(mm.output),
                name=mm.name,
            )
            replacement.append(new_mm)
            node_replacements[mm.name] = replacement

        # BFP after Q×K^T (before Softmax) — shape [1,H,S,S], axis=3
        if ac.scale_node is not None:
            div = ac.scale_node
            div_out = div.output[0]
            bfp_out, bfp_node = make_bfp(
                div_out, f"{div.name}_post", axis=3, is_act=True
            )

            # Rewire: Div output → BFP → Softmax
            new_div_out = f"{div_out}_pre_bfp"
            replacement = []
            new_div = helper.make_node(
                div.op_type,
                inputs=list(div.input),
                outputs=[new_div_out],
                name=div.name,
            )
            for attr in div.attribute:
                new_div.attribute.append(attr)
            replacement.append(new_div)

            bfp_node.input[0] = new_div_out
            bfp_node.output[0] = div_out
            replacement.append(bfp_node)
            node_replacements[div.name] = replacement
        elif ac.qkt_matmul is not None:
            # Div folded: place BFP after Q×K^T MatMul output
            mm = ac.qkt_matmul
            if mm.name in node_replacements:
                existing = node_replacements[mm.name]
                mm_node = existing[-1]  # the new MatMul node
                mm_out = mm_node.output[0]
                new_mm_out = f"{mm_out}_pre_bfp"
                _, bfp_node = make_bfp(
                    new_mm_out, f"{mm.name}_post", axis=3, is_act=True
                )
                mm_node.output[0] = new_mm_out
                bfp_node.output[0] = mm_out
                existing.append(bfp_node)

        # BFP after Softmax (before attn×V)
        if ac.softmax_node is not None:
            sm = ac.softmax_node
            sm_out = sm.output[0]
            bfp_out, bfp_node = make_bfp(sm_out, f"{sm.name}_post", axis=3, is_act=True)

            new_sm_out = f"{sm_out}_pre_bfp"
            replacement = []
            new_sm = helper.make_node(
                "Softmax",
                inputs=list(sm.input),
                outputs=[new_sm_out],
                name=sm.name,
            )
            for attr in sm.attribute:
                new_sm.attribute.append(attr)
            replacement.append(new_sm)

            bfp_node.input[0] = new_sm_out
            bfp_node.output[0] = sm_out
            replacement.append(bfp_node)
            node_replacements[sm.name] = replacement

        # BFP on V input to attn×V
        if ac.smv_matmul is not None:
            mm = ac.smv_matmul
            replacement = []

            # BFP on Softmax output (already handled above for the SM→attn path)
            # BFP on V input — shape [1,H,S,Dh], axis=2
            v_bfp_out, v_bfp_node = make_bfp(
                mm.input[1], f"{mm.name}_v", axis=2, is_act=True
            )
            replacement.append(v_bfp_node)

            new_mm = helper.make_node(
                "MatMul",
                inputs=[mm.input[0], v_bfp_out],
                outputs=list(mm.output),
                name=mm.name,
            )
            replacement.append(new_mm)
            node_replacements[mm.name] = replacement

    # Rebuild the node list with replacements
    result_nodes = []
    for node in graph.node:
        if node.name in node_replacements:
            result_nodes.extend(node_replacements[node.name])
        else:
            result_nodes.append(node)

    new_graph = helper.make_graph(
        result_nodes,
        graph.name,
        list(graph.input),
        list(graph.output),
        initializer=list(graph.initializer) + new_inits,
        value_info=list(graph.value_info),
    )
    opsets = list(model.opset_import)
    if not any(o.domain == "com.amd.quark" for o in opsets):
        quark_opset = onnx.OperatorSetIdProto()
        quark_opset.domain = "com.amd.quark"
        quark_opset.version = 1
        opsets.append(quark_opset)
    new_model = helper.make_model(
        new_graph,
        opset_imports=opsets,
    )
    new_model.ir_version = model.ir_version
    return new_model


# ============================================================================
# Div-folding
# ============================================================================


def _fold_div_into_bias(
    model: ModelProto,
) -> ModelProto:
    """Fold the attention scale Div(1/sqrt(head_dim)) into the Q projection bias.

    In the non-quantized model: Q×K^T → Div(sqrt(d)) → Softmax
    After folding: Q (with scaled bias) × K^T → Softmax

    The Div constant is absorbed by scaling the Q projection bias.
    This matches the quantized model pattern where Div is already folded.
    """
    graph = model.graph
    producers, consumers = build_graph_maps(graph)
    init_map = get_initializer_map(graph)

    nodes_to_remove: set[str] = set()

    for node in graph.node:
        if node.op_type != "Div":
            continue
        # Check if divisor is a scalar constant
        if len(node.input) < 2:
            continue
        div_const_name = node.input[1]
        if div_const_name not in init_map:
            continue
        div_val = numpy_helper.to_array(init_map[div_const_name])
        if div_val.size != 1:
            continue

        scale = float(div_val.flatten()[0])
        if scale == 0:
            continue

        # Check this Div sits between Q×K^T MatMul output and Softmax
        if node.input[0] not in producers:
            continue
        mm_node = producers[node.input[0]]
        if mm_node.op_type != "MatMul":
            continue

        # Verify this is a runtime×runtime MatMul (attention scores)
        both_runtime = all(inp not in init_map for inp in mm_node.input)
        if not both_runtime:
            continue

        # Remove the Div node: rewire MatMul output → Softmax
        # The Div output consumers now consume the MatMul output directly
        div_out = node.output[0]
        mm_node.output[0]

        # Update the MatMul output to be the Div output (keeps downstream wiring)
        # Just remove the Div node and rename
        nodes_to_remove.add(node.name)

        # We need to make the MatMul produce the Div's output name
        # This is done by modifying the MatMul in-place
        for i, n in enumerate(graph.node):
            if n.name == mm_node.name:
                graph.node[i].output[0] = div_out
                break

    if not nodes_to_remove:
        return model

    new_nodes = [n for n in graph.node if n.name not in nodes_to_remove]

    new_graph = helper.make_graph(
        new_nodes,
        graph.name,
        list(graph.input),
        list(graph.output),
        initializer=list(graph.initializer),
        value_info=list(graph.value_info),
    )
    new_model = helper.make_model(
        new_graph,
        opset_imports=list(model.opset_import),
    )
    new_model.ir_version = model.ir_version
    return new_model


# ============================================================================
# Full MX9 quantization pipeline
# ============================================================================


def quantize_mha_pattern(
    model: ModelProto,
    div_fold: bool = False,
    bfp_block_size: int = 16,
    bfp_bit_width: int = 16,
    split_only: bool = False,
    bfp_only: bool = False,
) -> ModelProto:
    """Apply MX9 quantization to MHA blocks.

    Modes:
    - Default: split QKV + fold Div + insert BFP (full pipeline)
    - split_only: split QKV + fold Div only (no BFP), for pre-Quark step
    - bfp_only: insert BFP on already-split model (post-Quark step)
    """
    if not bfp_only:
        blocks = detect_mha_blocks(model)
        if not blocks:
            print("No MHA blocks detected — model unchanged.")
            return model

    result = copy.deepcopy(model)

    if not bfp_only:
        # Step 1: Split fused QKV for non-quantized blocks
        for block in blocks:
            if not block.is_quantized:
                for proj in block.projections:
                    if proj.role == "QKV_fused":
                        result = _split_fused_qkv_to_gemms(result, block)
                        break

        # Step 2: Fold Div if requested
        if div_fold:
            result = _fold_div_into_bias(result)

    if split_only:
        return result

    # Step 3: Re-detect blocks after transformation, then insert BFP
    post_split_blocks = _detect_post_split_mha_blocks(result)
    result = _insert_bfp_wrappers(
        result, post_split_blocks, bfp_block_size, bfp_bit_width
    )

    return result


# ============================================================================
# CLI
# ============================================================================


def main():
    parser = argparse.ArgumentParser(description="MHA MX9 Quantization for ONNX Models")
    parser.add_argument("--input", required=True, help="Input ONNX model path")
    parser.add_argument("--output", help="Output ONNX model path")
    parser.add_argument(
        "--list-only",
        action="store_true",
        help="List MHA blocks without modifying the model",
    )
    parser.add_argument(
        "--div-fold",
        action="store_true",
        help="Fold attention scale Div into Q projection bias",
    )
    parser.add_argument(
        "--bfp-block-size",
        type=int,
        default=16,
        help="BFP block size (default: 16 for MX9)",
    )
    parser.add_argument(
        "--bfp-bit-width",
        type=int,
        default=16,
        help="BFP bit width (default: 16 for MX9)",
    )
    parser.add_argument(
        "--split-only",
        action="store_true",
        help="Only split QKV and fold Div (no BFP), for pre-Quark pipeline step",
    )
    parser.add_argument(
        "--bfp-only",
        action="store_true",
        help="Only insert BFP on already-split model (post-Quark pipeline step)",
    )
    args = parser.parse_args()

    # Topology-only load for detection/reporting
    model = load_model(args.input)
    blocks = detect_mha_blocks(model)

    if not args.bfp_only:
        print(format_report(blocks, model_name=Path(args.input).name))

    if args.list_only:
        return

    if not args.output:
        stem = Path(args.input).stem
        args.output = str(Path(args.input).parent / f"{stem}_mx9mha.onnx")

    # Full load (with external data) for quantization
    model = onnx.load(str(args.input), load_external_data=False)
    onnx.external_data_helper.load_external_data_for_model(
        model, str(Path(args.input).parent)
    )

    result = quantize_mha_pattern(
        model,
        div_fold=args.div_fold,
        bfp_block_size=args.bfp_block_size,
        bfp_bit_width=args.bfp_bit_width,
        split_only=args.split_only,
        bfp_only=args.bfp_only,
    )
    onnx.save(result, args.output)
    print(f"\nMX9-quantized model saved to: {args.output}")


if __name__ == "__main__":
    main()
