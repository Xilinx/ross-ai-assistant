#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT

"""
MHA Block Extraction and Reporting for ONNX Models (Self-Attention MX9)

Detects Multi-Head Attention (MHA) blocks in ViT-style ONNX models — both
non-quantized (MatMul+Add+Split pattern) and MX9-quantized (separate Gemm
nodes with BFP wrappers).  Extracts MHA sub-models and generates mini-models
with a configurable number of blocks for testing.

The detection is compatible with the SelfAttnMHAMx9Adf and CrossAttnMHAMx9Adf
Templated Graph definitions used by the VAIML compiler.

Usage:
    # List all detected MHA blocks
    python extract_mha_blocks.py --input model.onnx

    # JSON output
    python extract_mha_blocks.py --input model.onnx --format json

    # Extract a mini-model with N encoder blocks
    python extract_mha_blocks.py --input model.onnx --extract-blocks 2 \
        --output model_2blocks.onnx
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import onnx
from onnx import ModelProto, NodeProto, TensorProto, helper, numpy_helper

# ============================================================================
# Data structures
# ============================================================================


@dataclass
class MHAProjection:
    """A single Q/K/V/O linear projection inside an MHA block."""

    role: str  # "Q", "K", "V", "QKV_fused", or "O"
    node: NodeProto | None = None
    weight_name: str = ""
    bias_name: str = ""
    weight_shape: list[int] = field(default_factory=list)
    bias_shape: list[int] = field(default_factory=list)
    is_bfp: bool = False  # wrapped in BFPQuantizeDequantize
    is_qdq: bool = False  # wrapped in QuantizeLinear/DequantizeLinear


@dataclass
class AttentionCore:
    """The runtime-tensor attention computation (Q×K^T, scale, Softmax, attn×V)."""

    qkt_matmul: NodeProto | None = None
    scale_node: NodeProto | None = None  # Div node
    softmax_node: NodeProto | None = None
    smv_matmul: NodeProto | None = None
    has_bfp_wrappers: bool = False


@dataclass
class MHABlock:
    """A complete Multi-Head Attention block."""

    block_index: int
    projections: list[MHAProjection] = field(default_factory=list)
    attention_core: AttentionCore | None = None
    all_nodes: list[NodeProto] = field(default_factory=list)
    num_heads: int = 0
    seq_length: int = 0
    head_dim: int = 0
    emb_dim: int = 0
    block_type: str = "self_attn"  # "self_attn" or "cross_attn"
    is_quantized: bool = False  # True when MX9/BFP wrappers are present

    @property
    def inner_dim(self) -> int:
        return self.head_dim

    @property
    def tg_compatible(self) -> bool:
        """Check basic TG compatibility (SelfAttnMHAMx9Adf constraints)."""
        return self.head_dim > 0 and self.num_heads > 0 and self.seq_length > 0


# ============================================================================
# Graph utilities
# ============================================================================


def load_model(path: str | Path) -> ModelProto:
    return onnx.load(str(path), load_external_data=False)


def build_graph_maps(graph: onnx.GraphProto):
    producers: dict[str, NodeProto] = {}
    consumers: dict[str, list[NodeProto]] = {}
    for node in graph.node:
        for out in node.output:
            producers[out] = node
        for inp in node.input:
            if inp:
                consumers.setdefault(inp, []).append(node)
    return producers, consumers


def get_initializer_map(graph: onnx.GraphProto) -> dict[str, TensorProto]:
    return {init.name: init for init in graph.initializer}


def _resolve_initializer(
    tensor_name: str,
    init_map: dict[str, TensorProto],
    producers: dict[str, NodeProto],
    max_hops: int = 4,
) -> tuple[str | None, list[int]]:
    """Walk backward through DQ/BFP to find the root initializer."""
    if tensor_name in init_map:
        return tensor_name, list(init_map[tensor_name].dims)
    current = tensor_name
    for _ in range(max_hops):
        if current not in producers:
            return None, []
        prod = producers[current]
        if prod.op_type in ("DequantizeLinear", "BFPQuantizeDequantize"):
            upstream = prod.input[0]
            if upstream in init_map:
                return upstream, list(init_map[upstream].dims)
            current = upstream
            continue
        return None, []
    return None, []


# ============================================================================
# MHA pattern detection
# ============================================================================

# Pass-through ops that may sit between structural elements
_PASSTHROUGH_OPS = frozenset(
    {
        "QuantizeLinear",
        "DequantizeLinear",
        "BFPQuantizeDequantize",
        "Reshape",
        "Cast",
    }
)


def _follow_forward(
    tensor_name: str,
    consumers: dict[str, list[NodeProto]],
    target_ops: frozenset[str],
    max_hops: int = 6,
) -> NodeProto | None:
    """Follow a single-consumer chain of pass-through ops to find a target op."""
    current = tensor_name
    for _ in range(max_hops):
        cons = consumers.get(current, [])
        if len(cons) != 1:
            return None
        node = cons[0]
        if node.op_type in target_ops:
            return node
        if node.op_type in _PASSTHROUGH_OPS:
            current = node.output[0]
            continue
        return None
    return None


def _detect_non_quantized_mha_blocks(
    model: ModelProto,
) -> list[MHABlock]:
    """Detect MHA blocks in a non-quantized ViT model.

    Pattern: MatMul(weight 2D→fused QKV) → Add(bias) → Split(3) →
             [Reshape→Transpose]×3 → MatMul(Q×K^T) → Div → Softmax →
             MatMul(attn×V) → Transpose → Reshape → MatMul(O-proj weight) →
             Add(O-proj bias)
    """
    graph = model.graph
    producers, consumers = build_graph_maps(graph)
    init_map = get_initializer_map(graph)
    blocks: list[MHABlock] = []
    used_nodes: set[str] = set()

    for node in graph.node:
        if node.op_type != "MatMul" or node.name in used_nodes:
            continue

        # Check for weight initializer (2D) — the QKV in-projection
        weight_name, w_shape = _resolve_initializer(node.input[1], init_map, producers)
        if weight_name is None or len(w_shape) != 2:
            weight_name, w_shape = _resolve_initializer(
                node.input[0], init_map, producers
            )
            if weight_name is None or len(w_shape) != 2:
                continue

        # Must be a fused QKV projection: out_features = 3 * in_features
        in_features, out_features = w_shape
        if out_features != 3 * in_features:
            continue

        # Look for Add (bias) after the MatMul
        add_node = None
        matmul_out = node.output[0]
        for c in consumers.get(matmul_out, []):
            if c.op_type == "Add":
                add_node = c
                break
        if add_node is None:
            continue

        # Look for Split after Add
        split_node = None
        for c in consumers.get(add_node.output[0], []):
            if c.op_type == "Split":
                split_node = c
                break
        if split_node is None:
            continue

        # Found a QKV projection. Now trace through to find attention core.
        # Split outputs → Reshape → Transpose for Q, K, V
        if len(split_node.output) != 3:
            continue

        # Find the two attention MatMuls (Q×K^T and attn×V)
        # They are MatMul nodes where BOTH inputs are runtime tensors
        attn_matmuls = []
        block_nodes = [node, add_node, split_node]

        # Trace each split output through Reshape→Transpose
        transpose_outputs = []
        for split_out in split_node.output:
            cur = split_out
            for _ in range(4):
                cons = consumers.get(cur, [])
                if not cons:
                    break
                n = cons[0]
                if n.op_type in ("Reshape", "Transpose"):
                    block_nodes.append(n)
                    cur = n.output[0]
                else:
                    break
            transpose_outputs.append(cur)

        # Find Q×K^T: MatMul whose inputs come from transpose outputs
        qkt_node = None
        div_node = None
        softmax_node = None
        smv_node = None

        # Walk forward from transpose outputs to find MatMuls
        for t_out in transpose_outputs:
            for c in consumers.get(t_out, []):
                if c.op_type == "MatMul" and c.name not in used_nodes:
                    both_runtime = True
                    for inp in c.input:
                        if inp in init_map:
                            both_runtime = False
                            break
                        rn, _ = _resolve_initializer(inp, init_map, producers)
                        if rn is not None:
                            both_runtime = False
                            break
                    if both_runtime:
                        attn_matmuls.append(c)

        if len(attn_matmuls) < 2:
            # May also appear via Transpose outputs consumed by the same MatMul chain
            # Try alternate scan: find all MatMuls reachable from split outputs
            # that have no weight initializer
            for n2 in graph.node:
                if n2.op_type == "MatMul" and n2 not in attn_matmuls:
                    both_runtime = all(
                        inp not in init_map
                        and _resolve_initializer(inp, init_map, producers)[0] is None
                        for inp in n2.input
                    )
                    if not both_runtime:
                        continue
                    # Check if this MatMul is downstream of the split
                    # Simple heuristic: check node ordering
                    pass

        # Identify Q×K^T and attn×V by topology
        for mm in attn_matmuls:
            block_nodes.append(mm)
            mm_out = mm.output[0]
            # Q×K^T is followed by Div→Softmax
            for c in consumers.get(mm_out, []):
                if c.op_type == "Div":
                    div_node = c
                    qkt_node = mm
                    block_nodes.append(c)
                    for c2 in consumers.get(c.output[0], []):
                        if c2.op_type == "Softmax":
                            softmax_node = c2
                            block_nodes.append(c2)
                            break
                    break
                if c.op_type == "Softmax":
                    softmax_node = c
                    qkt_node = mm
                    block_nodes.append(c)
                    break

        # attn×V is the other runtime MatMul
        for mm in attn_matmuls:
            if mm is not qkt_node:
                smv_node = mm
                break

        if qkt_node is None or smv_node is None:
            continue

        # Find output projection: MatMul+Add after the attention core
        # Trace forward from smv_node through Transpose→Reshape
        cur = smv_node.output[0]
        for _ in range(4):
            cons = consumers.get(cur, [])
            if not cons:
                break
            n = cons[0]
            if n.op_type in ("Transpose", "Reshape"):
                block_nodes.append(n)
                cur = n.output[0]
            else:
                break

        # Now look for the O-proj MatMul
        oproj_matmul = None
        oproj_add = None
        for c in consumers.get(cur, []):
            if c.op_type == "MatMul":
                wn, ws = _resolve_initializer(c.input[1], init_map, producers)
                if wn is not None and len(ws) == 2:
                    oproj_matmul = c
                    block_nodes.append(c)
                    # Find bias Add
                    for c2 in consumers.get(c.output[0], []):
                        if c2.op_type == "Add":
                            oproj_add = c2
                            block_nodes.append(c2)
                            break
                    break

        if oproj_matmul is None:
            continue

        # Build the MHABlock
        bias_name_qkv = ""
        bias_shape_qkv: list[int] = []
        for inp in add_node.input:
            if inp != node.output[0]:
                bn, bs = _resolve_initializer(inp, init_map, producers)
                if bn is not None:
                    bias_name_qkv = bn
                    bias_shape_qkv = bs
                    break

        qkv_proj = MHAProjection(
            role="QKV_fused",
            node=node,
            weight_name=weight_name,
            bias_name=bias_name_qkv,
            weight_shape=w_shape,
            bias_shape=bias_shape_qkv,
        )

        o_weight_name, o_w_shape = _resolve_initializer(
            oproj_matmul.input[1], init_map, producers
        )
        o_bias_name = ""
        o_bias_shape: list[int] = []
        if oproj_add is not None:
            for inp in oproj_add.input:
                if inp != oproj_matmul.output[0]:
                    bn, bs = _resolve_initializer(inp, init_map, producers)
                    if bn is not None:
                        o_bias_name = bn
                        o_bias_shape = bs
                        break

        o_proj = MHAProjection(
            role="O",
            node=oproj_matmul,
            weight_name=o_weight_name or "",
            bias_name=o_bias_name,
            weight_shape=o_w_shape or [],
            bias_shape=o_bias_shape,
        )

        # Derive geometry from weight shapes
        emb_dim = in_features
        out_features // (
            3
            * (
                emb_dim // (out_features // emb_dim // 3 + 1)
                if out_features // emb_dim == 3
                else 1
            )
        )
        # Simpler: look at the Reshape target shape after Split
        head_dim = 0
        n_heads = 0
        for split_out in split_node.output:
            for c in consumers.get(split_out, []):
                if c.op_type == "Reshape":
                    shape_inp = c.input[1]
                    if shape_inp in init_map:
                        shape_val = numpy_helper.to_array(init_map[shape_inp])
                        if len(shape_val) == 4:
                            # [batch, seq, num_heads, head_dim]
                            n_heads = int(shape_val[2]) if shape_val[2] > 0 else 0
                            head_dim = int(shape_val[3]) if shape_val[3] > 0 else 0
                        elif len(shape_val) == 3:
                            pass
                    break
            if head_dim > 0:
                break

        # Fallback: derive from weight shape
        if head_dim == 0 and n_heads == 0:
            # out_features = 3 * emb_dim, emb_dim = num_heads * head_dim
            # Common configs: emb=512 h=16 d=32, emb=256 h=8 d=32
            if emb_dim % 32 == 0:
                head_dim = 32
                n_heads = emb_dim // 32

        # Get seq_length from input shape
        seq_len = 0
        for inp_vi in model.graph.input:
            if inp_vi.type.HasField("tensor_type") and inp_vi.type.tensor_type.HasField(
                "shape"
            ):
                dims = [d.dim_value for d in inp_vi.type.tensor_type.shape.dim]
                if len(dims) == 3:
                    seq_len = dims[1]
                    break

        attn_core = AttentionCore(
            qkt_matmul=qkt_node,
            scale_node=div_node,
            softmax_node=softmax_node,
            smv_matmul=smv_node,
            has_bfp_wrappers=False,
        )

        block = MHABlock(
            block_index=len(blocks),
            projections=[qkv_proj, o_proj],
            attention_core=attn_core,
            all_nodes=block_nodes,
            num_heads=n_heads,
            seq_length=seq_len,
            head_dim=head_dim,
            emb_dim=emb_dim,
            block_type="self_attn",
            is_quantized=False,
        )
        blocks.append(block)
        for n in block_nodes:
            used_nodes.add(n.name)

    return blocks


def _detect_quantized_mha_blocks(
    model: ModelProto,
) -> list[MHABlock]:
    """Detect MHA blocks in an MX9-quantized ViT model.

    Pattern: BFP → Gemm(qkv0) + Gemm(qkv1) + Gemm(qkv2) → Reshape →
             [Reshape→Transpose]×3 → BFP → MatMul(Q×K^T) → BFP → Softmax →
             BFP → MatMul(attn×V) → Transpose → Reshape → BFP → Gemm(O-proj)
             → BFP

    The QKV is split into 3 separate Gemm nodes (_qkv0/_qkv1/_qkv2) each with
    an individual BFP-quantized weight.  The fused QKV MatMul+Add+Split from
    the non-quantized model has been decomposed by the quantizer.
    """
    graph = model.graph
    producers, consumers = build_graph_maps(graph)
    init_map = get_initializer_map(graph)
    blocks: list[MHABlock] = []
    used_gemm_names: set[str] = set()

    # Group Gemm nodes by their base name (e.g. "node_MatMul_1" for qkv0/1/2)
    gemm_groups: dict[str, list[NodeProto]] = defaultdict(list)
    standalone_gemms: list[NodeProto] = []

    for node in graph.node:
        if node.op_type != "Gemm":
            continue
        m = re.match(r"^(.+?)_qkv(\d+)$", node.name)
        if m:
            gemm_groups[m.group(1)].append(node)
        else:
            standalone_gemms.append(node)

    # Each group of 3 qkv Gemms forms the in-projection of one MHA block
    for base_name, qkv_gemms in sorted(gemm_groups.items()):
        if len(qkv_gemms) != 3:
            continue
        qkv_gemms.sort(key=lambda n: n.name)

        # Find the output projection Gemm: the next standalone Gemm that
        # appears after the attention core
        # Heuristic: look at graph ordering — the O-proj Gemm appears after
        # the attention MatMuls that follow the qkv Gemms
        qkv_indices = []
        for i, n in enumerate(graph.node):
            if n.name in {g.name for g in qkv_gemms}:
                qkv_indices.append(i)
        if not qkv_indices:
            continue
        last_qkv_idx = max(qkv_indices)

        # Find attention MatMuls (runtime×runtime) between qkv and o-proj
        attn_matmuls = []
        oproj_gemm = None
        block_nodes: list[NodeProto] = list(qkv_gemms)

        for n in graph.node[last_qkv_idx + 1 :]:
            if n.op_type == "MatMul":
                both_runtime = all(
                    inp not in init_map
                    and _resolve_initializer(inp, init_map, producers)[0] is None
                    for inp in n.input
                )
                if both_runtime:
                    attn_matmuls.append(n)
                    block_nodes.append(n)
                    if len(attn_matmuls) == 2:
                        break
            elif n.op_type == "Gemm" and n.name not in used_gemm_names:
                # Check if this is O-proj (comes after 2 attn MatMuls)
                if len(attn_matmuls) == 2:
                    oproj_gemm = n
                    block_nodes.append(n)
                    break
                # Could also be the next block's qkv
                if re.match(r"^(.+?)_qkv\d+$", n.name):
                    break

        if len(attn_matmuls) < 2:
            continue

        # If we haven't found oproj yet, look for the next standalone Gemm
        if oproj_gemm is None:
            attn2_idx = next(
                (i for i, n in enumerate(graph.node) if n is attn_matmuls[-1]),
                len(graph.node),
            )
            for n in graph.node[attn2_idx + 1 :]:
                if n.op_type == "Gemm" and n.name not in used_gemm_names:
                    if not re.match(r"^(.+?)_qkv\d+$", n.name):
                        oproj_gemm = n
                        block_nodes.append(n)
                        break
                    break

        if oproj_gemm is None:
            continue

        # Build projections
        projections = []
        for i, g in enumerate(qkv_gemms):
            role = ["Q", "K", "V"][i]
            wn, ws = _resolve_initializer(g.input[1], init_map, producers)
            bn = g.input[2] if len(g.input) >= 3 else ""
            bs = list(init_map[bn].dims) if bn in init_map else []
            # Check for BFP wrapper on weight input
            is_bfp = False
            if g.input[1] in producers:
                prod = producers[g.input[1]]
                if prod.op_type == "BFPQuantizeDequantize":
                    is_bfp = True
            projections.append(
                MHAProjection(
                    role=role,
                    node=g,
                    weight_name=wn or "",
                    bias_name=bn,
                    weight_shape=ws,
                    bias_shape=bs,
                    is_bfp=is_bfp,
                )
            )

        # O-projection
        o_wn, o_ws = _resolve_initializer(oproj_gemm.input[1], init_map, producers)
        o_bn = oproj_gemm.input[2] if len(oproj_gemm.input) >= 3 else ""
        o_bs = list(init_map[o_bn].dims) if o_bn in init_map else []
        o_is_bfp = False
        if oproj_gemm.input[1] in producers:
            prod = producers[oproj_gemm.input[1]]
            if prod.op_type == "BFPQuantizeDequantize":
                o_is_bfp = True
        projections.append(
            MHAProjection(
                role="O",
                node=oproj_gemm,
                weight_name=o_wn or "",
                bias_name=o_bn,
                weight_shape=o_ws or [],
                bias_shape=o_bs,
                is_bfp=o_is_bfp,
            )
        )

        # Identify attention core nodes
        qkt_node = attn_matmuls[0]
        smv_node = attn_matmuls[1]

        # Look for Div and Softmax between qkt and smv
        div_node = None
        softmax_node = None
        cur = qkt_node.output[0]
        for _ in range(6):
            cons = consumers.get(cur, [])
            if not cons:
                break
            n = cons[0]
            if n.op_type == "Div":
                div_node = n
                block_nodes.append(n)
                cur = n.output[0]
            elif n.op_type == "Softmax":
                softmax_node = n
                block_nodes.append(n)
                cur = n.output[0]
                break
            elif n.op_type in _PASSTHROUGH_OPS:
                block_nodes.append(n)
                cur = n.output[0]
            else:
                break

        # Check for BFP wrappers around attention
        has_bfp = any(n.op_type == "BFPQuantizeDequantize" for n in block_nodes)
        # Also check if ifm to first qkv is BFP
        if qkv_gemms[0].input[0] in producers:
            if producers[qkv_gemms[0].input[0]].op_type == "BFPQuantizeDequantize":
                has_bfp = True

        attn_core = AttentionCore(
            qkt_matmul=qkt_node,
            scale_node=div_node,
            softmax_node=softmax_node,
            smv_matmul=smv_node,
            has_bfp_wrappers=has_bfp,
        )

        # Derive geometry
        emb_dim = 0
        head_dim = 0
        n_heads = 0
        if projections[0].weight_shape:
            emb_dim = projections[0].weight_shape[0]
            # Each qkv projection has weight [emb_dim, emb_dim] in quantized model
            # Derive head_dim from reshape shapes
            for g in qkv_gemms:
                g_out = g.output[0]
                for c in consumers.get(g_out, []):
                    if c.op_type == "Reshape":
                        shape_inp = c.input[1]
                        if shape_inp in init_map:
                            shape_val = numpy_helper.to_array(init_map[shape_inp])
                            if len(shape_val) >= 3:
                                # After reshape to [batch, seq, emb_dim]
                                # then further reshape to [batch, seq, heads, head_dim]
                                pass
                        break

        if emb_dim > 0 and head_dim == 0:
            # Derive from common ViT configs
            if emb_dim % 32 == 0:
                head_dim = 32
                n_heads = emb_dim // 32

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
            attention_core=attn_core,
            all_nodes=block_nodes,
            num_heads=n_heads,
            seq_length=seq_len,
            head_dim=head_dim,
            emb_dim=emb_dim,
            block_type="self_attn",
            is_quantized=True,
        )
        blocks.append(block)
        for g in qkv_gemms:
            used_gemm_names.add(g.name)
        if oproj_gemm:
            used_gemm_names.add(oproj_gemm.name)

    return blocks


def detect_mha_blocks(model: ModelProto) -> list[MHABlock]:
    """Detect all MHA blocks in an ONNX model (quantized or non-quantized).

    Auto-detects the model variant:
    - If the model contains BFPQuantizeDequantize nodes and split qkv Gemms,
      uses the quantized detection path.
    - Otherwise uses the non-quantized detection path.
    """
    op_types = {n.op_type for n in model.graph.node}
    has_bfp = "BFPQuantizeDequantize" in op_types

    # Check for split qkv Gemm pattern (quantized MX9)
    has_qkv_gemms = any(
        re.match(r".*_qkv\d+$", n.name) for n in model.graph.node if n.op_type == "Gemm"
    )

    if has_bfp and has_qkv_gemms:
        return _detect_quantized_mha_blocks(model)
    else:
        return _detect_non_quantized_mha_blocks(model)


# ============================================================================
# Reporting
# ============================================================================


def _shape_str(shape: list[int]) -> str:
    return "x".join(str(d) for d in shape)


def format_report(blocks: list[MHABlock], model_name: str = "") -> str:
    lines: list[str] = []
    sep = "=" * 80

    lines.append(sep)
    lines.append("MHA BLOCK EXTRACTION REPORT")
    lines.append(sep)
    if model_name:
        lines.append(f"Model: {model_name}")
    lines.append(f"Total MHA blocks detected: {len(blocks)}")
    if blocks:
        b0 = blocks[0]
        lines.append(f"Quantized (MX9/BFP): {'Yes' if b0.is_quantized else 'No'}")
        lines.append(
            f"Geometry: emb_dim={b0.emb_dim}, num_heads={b0.num_heads}, "
            f"head_dim={b0.head_dim}, seq_length={b0.seq_length}"
        )
        lines.append(f"TG compatible: {'Yes' if b0.tg_compatible else 'No'}")

    lines.append("")
    lines.append(sep)
    lines.append("DETAILED BLOCK LIST")
    lines.append(sep)

    for block in blocks:
        lines.append(f"\nBlock {block.block_index} ({block.block_type}):")
        lines.append(f"  Quantized: {'Yes' if block.is_quantized else 'No'}")
        lines.append("  Projections:")
        for proj in block.projections:
            quant = ""
            if proj.is_bfp:
                quant = " [BFP/MX9]"
            elif proj.is_qdq:
                quant = " [INT8/QDQ]"
            lines.append(
                f"    {proj.role}: weight={_shape_str(proj.weight_shape)} "
                f"bias={_shape_str(proj.bias_shape)}{quant}"
            )
            if proj.weight_name:
                lines.append(f"      weight_init: {proj.weight_name}")
        if block.attention_core:
            ac = block.attention_core
            lines.append("  Attention Core:")
            lines.append(f"    Q×K^T: {ac.qkt_matmul.name if ac.qkt_matmul else 'N/A'}")
            lines.append(f"    Scale: {ac.scale_node.name if ac.scale_node else 'N/A'}")
            lines.append(
                f"    Softmax: {ac.softmax_node.name if ac.softmax_node else 'N/A'}"
            )
            lines.append(
                f"    attn×V: {ac.smv_matmul.name if ac.smv_matmul else 'N/A'}"
            )
            lines.append(f"    BFP wrappers: {'Yes' if ac.has_bfp_wrappers else 'No'}")

    # TG compatibility summary
    lines.append("")
    lines.append(sep)
    lines.append("TG COMPATIBILITY (SelfAttnMHAMx9Adf)")
    lines.append(sep)
    for block in blocks:
        status = "PASS" if block.tg_compatible else "FAIL"
        lines.append(
            f"  Block {block.block_index}: {status} "
            f"(heads={block.num_heads}, seq={block.seq_length}, "
            f"inner_dim={block.inner_dim})"
        )

    return "\n".join(lines)


def to_json(blocks: list[MHABlock]) -> list[dict]:
    result = []
    for block in blocks:
        bd: dict = {
            "block_index": block.block_index,
            "block_type": block.block_type,
            "is_quantized": block.is_quantized,
            "num_heads": block.num_heads,
            "seq_length": block.seq_length,
            "head_dim": block.head_dim,
            "emb_dim": block.emb_dim,
            "tg_compatible": block.tg_compatible,
            "projections": [],
        }
        for proj in block.projections:
            bd["projections"].append(
                {
                    "role": proj.role,
                    "node_name": proj.node.name if proj.node else "",
                    "weight_name": proj.weight_name,
                    "bias_name": proj.bias_name,
                    "weight_shape": proj.weight_shape,
                    "bias_shape": proj.bias_shape,
                    "is_bfp": proj.is_bfp,
                    "is_qdq": proj.is_qdq,
                }
            )
        if block.attention_core:
            ac = block.attention_core
            bd["attention_core"] = {
                "qkt_matmul": ac.qkt_matmul.name if ac.qkt_matmul else None,
                "scale_node": ac.scale_node.name if ac.scale_node else None,
                "softmax_node": ac.softmax_node.name if ac.softmax_node else None,
                "smv_matmul": ac.smv_matmul.name if ac.smv_matmul else None,
                "has_bfp_wrappers": ac.has_bfp_wrappers,
            }
        result.append(bd)
    return result


# ============================================================================
# Mini-model extraction
# ============================================================================


def extract_mini_model(
    model: ModelProto,
    num_blocks: int,
    blocks: list[MHABlock] | None = None,
) -> ModelProto:
    """Extract a mini-model with the first `num_blocks` encoder blocks.

    An encoder block = one MHA block + one MLP block (FFN).  This function
    identifies the nodes belonging to the first N blocks plus surrounding
    infrastructure (LayerNorm, residual Adds, positional embedding Add) and
    creates a sub-model.

    For correct extraction, we use a simpler approach: find the graph cut-point
    after the Nth MLP block's residual Add, then include all nodes from the
    start of the graph up to and including that residual Add, plus the final
    LayerNorm if present.
    """
    if blocks is None:
        blocks = detect_mha_blocks(model)

    if num_blocks > len(blocks):
        num_blocks = len(blocks)

    graph = model.graph
    producers, consumers = build_graph_maps(graph)
    init_map = get_initializer_map(graph)

    # Strategy: identify the residual Add after each MLP block's output.
    # In ViT, each encoder block is:
    #   MHA → residual_add_1 → LayerNorm → MLP → residual_add_2
    # We want to cut after residual_add_2 of the Nth block.

    # Find all Add nodes that are residual connections (both inputs are runtime)
    # The last projection node in each MHA block connects to a residual Add
    last_mha_node = blocks[num_blocks - 1].all_nodes[-1]
    last_mha_idx = next(
        (i for i, n in enumerate(graph.node) if n.name == last_mha_node.name),
        len(graph.node),
    )

    # Scan forward from the last MHA node to find the MLP block's residual Add
    # Pattern: MHA_residual_Add → LayerNorm → MLP_up → Gelu → MLP_down → MLP_residual_Add
    cut_idx = last_mha_idx
    residual_adds_found = 0
    for i in range(last_mha_idx + 1, len(graph.node)):
        n = graph.node[i]
        # After the MHA block we need: residual Add, LN, MLP(up+act+down), residual Add
        # Count 2 more Add nodes (1st = MHA residual, then skip LN+MLP, 2nd = MLP residual)
        if n.op_type == "Add":
            # Check if this is a residual Add (no initializer input, or broadcast position embedding)
            has_init = any(inp in init_map for inp in n.input)
            if not has_init:
                residual_adds_found += 1
                if residual_adds_found >= 2:
                    cut_idx = i
                    break

    # Include one more LayerNorm if present right after
    if cut_idx + 1 < len(graph.node):
        if graph.node[cut_idx + 1].op_type == "LayerNormalization":
            cut_idx += 1

    # Collect all nodes up to cut_idx
    included_nodes = list(graph.node[: cut_idx + 1])

    # Determine output tensor: the output of the last included node
    output_tensor = included_nodes[-1].output[0]

    # Determine which initializers are used
    used_inits = set()
    for n in included_nodes:
        for inp in n.input:
            if inp in init_map:
                used_inits.add(inp)

    new_initializers = [init for init in graph.initializer if init.name in used_inits]

    # Build output value_info
    # Try to get shape from value_info or from the model's input shape
    output_shape = None
    vi_map = {vi.name: vi for vi in graph.value_info}
    if output_tensor in vi_map:
        vi = vi_map[output_tensor]
        if vi.type.HasField("tensor_type") and vi.type.tensor_type.HasField("shape"):
            output_shape = [d.dim_value for d in vi.type.tensor_type.shape.dim]

    if output_shape is None:
        # Use same shape as input (ViT encoder preserves shape)
        for inp_vi in graph.input:
            if inp_vi.type.HasField("tensor_type") and inp_vi.type.tensor_type.HasField(
                "shape"
            ):
                output_shape = [d.dim_value for d in inp_vi.type.tensor_type.shape.dim]
                break

    output_vi = helper.make_tensor_value_info(
        output_tensor,
        TensorProto.FLOAT,
        output_shape or [1, 256, 512],
    )

    # Preserve relevant value_info entries
    new_value_info = []
    included_tensors = set()
    for n in included_nodes:
        for out in n.output:
            included_tensors.add(out)
    for vi in graph.value_info:
        if vi.name in included_tensors:
            new_value_info.append(vi)

    new_graph = helper.make_graph(
        included_nodes,
        f"{graph.name}_{num_blocks}blocks",
        list(graph.input),
        [output_vi],
        initializer=new_initializers,
        value_info=new_value_info,
    )

    new_model = helper.make_model(
        new_graph,
        opset_imports=list(model.opset_import),
    )
    new_model.ir_version = model.ir_version
    return new_model


# ============================================================================
# CLI
# ============================================================================


def main():
    parser = argparse.ArgumentParser(description="MHA Block Extraction and Reporting")
    parser.add_argument("--input", required=True, help="Input ONNX model path")
    parser.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format (default: text)",
    )
    parser.add_argument(
        "--extract-blocks",
        type=int,
        default=0,
        help="Extract a mini-model with N encoder blocks",
    )
    parser.add_argument("--output", help="Output ONNX model path (for extraction)")
    args = parser.parse_args()

    model = load_model(args.input)
    blocks = detect_mha_blocks(model)

    if args.format == "json":
        print(json.dumps(to_json(blocks), indent=2))
    else:
        print(format_report(blocks, model_name=Path(args.input).name))

    if args.extract_blocks > 0:
        if not args.output:
            stem = Path(args.input).stem
            args.output = str(
                Path(args.input).parent / f"{stem}_{args.extract_blocks}blocks.onnx"
            )
        mini = extract_mini_model(model, args.extract_blocks, blocks)
        onnx.save(mini, args.output)
        print(f"\nMini-model saved to: {args.output}")
        print(f"  Blocks: {args.extract_blocks}")
        print(f"  Nodes: {len(mini.graph.node)}")


if __name__ == "__main__":
    main()
