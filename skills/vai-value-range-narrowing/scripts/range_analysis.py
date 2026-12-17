# ruff: noqa: E721
# Exact type checks exclude bool from integer shape and range proofs.
# Copyright (C) 2026 Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

"""Integer ONNX range facts. Proofs never include proposed user assumptions."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np
import onnx
from dataflow import DataflowGraph, Node
from float_bounds import FLOAT_TYPES, to_integer
from float_bounds import transfer as float_transfer
from lattice import Interval, ValueFact
from onnx import TensorProto as T
from onnx import helper, numpy_helper
from shape_facts import infer_shapes_without_input_defaults

INT_TYPES: dict[int, tuple[int, int]] = {
    T.BOOL: (0, 1),
    T.INT8: (-128, 127),
    T.UINT8: (0, 255),
    T.INT16: (-32768, 32767),
    T.UINT16: (0, 65535),
    T.INT32: (-(2**31), 2**31 - 1),
    T.UINT32: (0, 2**32 - 1),
    T.INT64: (-(2**63), 2**63 - 1),
    T.UINT64: (0, 2**64 - 1),
}
I32 = Interval(*INT_TYPES[T.INT32])
# These operations preserve every source element, so a universal output
# constraint also constrains their data input. Selection is deliberately absent.
VIEWS = {"Identity", "Reshape", "Squeeze", "Unsqueeze", "Flatten", "Transpose"}
SELECTIONS = {"Slice", "Gather", "GatherElements", "GatherND", "Expand", "Tile"}
COMPARE = {"Equal", "Less", "LessOrEqual", "Greater", "GreaterOrEqual"}
LOGICAL = {"And", "Or", "Xor", "Not"}
ARITHMETIC = {"Add", "Sub", "Mul", "Div", "Mod", "Neg", "Abs", "Sign"}
REDUCTIONS = {"ReduceSum", "ReduceProd", "ReduceMin", "ReduceMax", "ReduceMean"}


def fact(iv: Any) -> Any:
    return ValueFact.top().with_interval(iv)


def bounds(dtype: Any) -> Any:
    return Interval(*INT_TYPES[dtype]) if dtype in INT_TYPES else Interval.top()


def fits(iv: Any, limit: Any = I32) -> Any:
    return not iv.is_bottom and iv.le(limit)


def hull(intervals: Any) -> Any:
    result = Interval.bottom()
    for iv in intervals:
        result = result.join(iv)
    return result if intervals else Interval.top()


def multiply(a: Any, b: Any) -> Any:
    if a.is_bottom or b.is_bottom:
        return Interval.bottom()
    if a.lo == a.hi == 0 or b.lo == b.hi == 0:
        return Interval.point(0)
    products = [x * y for x in (a.lo, a.hi) for y in (b.lo, b.hi)]
    if any(isinstance(x, float) and math.isnan(x) for x in products):
        return Interval.top()
    return Interval(min(products), max(products))


def divide_integer(a: Any, b: Any) -> Any:
    """Truncate toward zero without a lossy intermediate float."""
    return (1 if (a >= 0) == (b >= 0) else -1) * (abs(a) // abs(b))


def ceil_div(a: Any, b: Any) -> Any:
    if not isinstance(a, int):
        return a / (1 if b > 0 else -1)
    return -((-a) // b)


def interval_json(iv: Any) -> Any:
    return (
        None
        if iv.is_bottom
        else {
            "min": int(iv.lo) if math.isfinite(iv.lo) else None,
            "max": int(iv.hi) if math.isfinite(iv.hi) else None,
        }
    )


@dataclass
class ModelGraph:
    model: onnx.ModelProto
    source_sha256: str
    external_base: str | Path | None = None
    external_proofs: list[dict[str, Any]] = field(default_factory=list)
    types: dict[str, int] = field(default_factory=dict)
    shapes: dict[str, Any] = field(default_factory=dict)
    constants: dict[str, np.ndarray[Any, Any]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Read only bounded, numeric external constants. Large parameter blobs
        # remain lazy; proof-relevant byte slices are fingerprinted separately.
        self._external_bytes = 0
        public = {
            kind: list(getattr(self.model.graph, kind)) for kind in ("input", "output")
        }
        from shape_facts import merge_inferred_annotations, shape_inference_copy

        proof_inputs = list(self.model.graph.input)
        proof_outputs = list(self.model.graph.output)
        try:
            inferred = infer_shapes_without_input_defaults(
                shape_inference_copy(self.model), strict_mode=False
            )
            merge_inferred_annotations(self.model, inferred)
            source_inputs = {v.name for v in self.model.graph.input}
            proof_inputs = [v for v in inferred.graph.input if v.name in source_inputs]
            proof_outputs = list(inferred.graph.output)
        except (onnx.shape_inference.InferenceError, ValueError):
            pass
        self.nodes = list(self.model.graph.node)
        self.inputs = {x.name for x in self.model.graph.input}
        self.outputs = {x.name for x in self.model.graph.output}
        self.producer = {v: i for i, n in enumerate(self.nodes) for v in n.output if v}
        self.uses: dict[str, list[tuple[int, int]]] = {}
        for i, n in enumerate(self.nodes):
            for port, input_name in enumerate(n.input):
                if input_name:
                    self.uses.setdefault(input_name, []).append((i, port))
        from graph_order import captured_values

        self._captured_values = set().union(
            *(captured_values(node) for node in self.nodes)
        )
        for v in [
            *proof_inputs,
            *self.model.graph.value_info,
            *proof_outputs,
        ]:
            tt = v.type.tensor_type
            if tt.elem_type:
                self.types[v.name] = tt.elem_type
            if tt.HasField("shape"):
                self.shapes[v.name] = tuple(
                    d.dim_value if d.HasField("dim_value") else None
                    for d in tt.shape.dim
                )
        # Inferred public shapes are proof metadata, not an interface rewrite.
        for kind, values in public.items():
            self.model.graph.ClearField(kind)
            getattr(self.model.graph, kind).extend(values)
        for tensor in self.model.graph.initializer:
            # A graph input with an initializer has an overridable default,
            # not a compile-time value or an accepted input range contract.
            if tensor.name in self.inputs:
                continue
            self.types[tensor.name] = tensor.data_type
            self.shapes[tensor.name] = tuple(tensor.dims)
            if tensor.data_location != T.EXTERNAL:
                self.constants[tensor.name] = numpy_helper.to_array(tensor)
            else:
                value = self.read_external_constant(tensor, tensor.name)
                if value is not None:
                    self.constants[tensor.name] = value
        for n in self.nodes:
            a = self.attrs(n)
            if n.domain not in ("", "ai.onnx"):
                continue
            if n.op_type == "Constant" and n.output:
                if "value" in a and a["value"].data_location != T.EXTERNAL:
                    self.constants[n.output[0]] = numpy_helper.to_array(a["value"])
                elif "value" in a:
                    value = self.read_external_constant(a["value"], n.output[0])
                    if value is not None:
                        self.constants[n.output[0]] = value
                elif "value_int" in a:
                    self.constants[n.output[0]] = np.array(
                        a["value_int"], dtype=np.int64
                    )
                elif "value_ints" in a:
                    self.constants[n.output[0]] = np.array(
                        a["value_ints"], dtype=np.int64
                    )
            for o in n.output:
                if o in self.constants:
                    ar = self.constants[o]
                    self.types[o] = helper.np_dtype_to_tensor_dtype(ar.dtype)
                    self.shapes[o] = ar.shape
            if n.op_type == "Cast":
                self.types[n.output[0]] = a.get("to", T.UNDEFINED)
            if n.op_type in COMPARE | LOGICAL:
                self.types[n.output[0]] = T.BOOL
            if n.op_type in {"ArgMax", "ArgMin", "NonZero", "Shape", "Size"}:
                self.types[n.output[0]] = T.INT64
            if n.op_type == "TopK" and len(n.output) > 1:
                self.types[n.output[1]] = T.INT64
            # Shape inference can stop at an unsupported operation; infer only
            # the schema's tied element types, never float-to-integer guesses.
            same_type = (
                VIEWS
                | SELECTIONS
                | ARITHMETIC
                | REDUCTIONS
                | {
                    "Concat",
                    "Where",
                    "Pad",
                    "Clip",
                    "TopK",
                    "ScatterElements",
                    "ScatterND",
                    "CumSum",
                    "Split",
                }
            )
            pos = 1 if n.op_type == "Where" else 0
            if n.op_type in same_type and len(n.input) > pos:
                dt = self.types.get(n.input[pos])
                if dt:
                    self.types.setdefault(n.output[0], dt)
        self.opsets = {x.domain: x.version for x in self.model.opset_import}
        # Shape-control initializers can be external too. Materialize only
        # small, proven controls in a separate inference copy; leave the
        # executable model's external tensors and source digest unchanged.
        controls = {
            name: value
            for name, value in self.constants.items()
            if value.dtype.kind in "iu" and value.size <= 4096
        }
        external_controls = [
            t
            for t in self.model.graph.initializer
            if t.data_location == T.EXTERNAL and t.name in controls
        ]
        if external_controls:
            inferred = shape_inference_copy(self.model)
            for tensor in inferred.graph.initializer:
                if tensor.data_location == T.EXTERNAL and tensor.name in controls:
                    tensor.CopyFrom(
                        numpy_helper.from_array(controls[tensor.name], tensor.name)
                    )
            try:
                inferred = infer_shapes_without_input_defaults(
                    inferred, strict_mode=False, data_prop=True
                )
                for v in [
                    *inferred.graph.input,
                    *inferred.graph.value_info,
                    *inferred.graph.output,
                ]:
                    tt = v.type.tensor_type
                    if tt.elem_type:
                        self.types[v.name] = tt.elem_type
                    if tt.HasField("shape"):
                        self.shapes[v.name] = tuple(
                            d.dim_value if d.HasField("dim_value") else None
                            for d in tt.shape.dim
                        )
                self.model.graph.ClearField("value_info")
                self.model.graph.value_info.extend(inferred.graph.value_info)
            except (onnx.shape_inference.InferenceError, ValueError):
                pass

        from shape_facts import refine_dynamic_shapes

        refine_dynamic_shapes(self)
        from lane_overwrites import discover

        self.lane_overwrites = discover(self)

    def dimension_upper_bound(self, value: Any, seen: Any = None) -> Any:
        """Bound dynamic dimensions without inventing runtime shape values."""
        seen = set() if seen is None else seen
        if value in seen:
            return None
        seen = seen | {value}
        shape = self.shapes.get(value)
        if shape is not None and all(isinstance(d, int) for d in shape):
            return max(shape, default=1)
        idx = self.producer.get(value)
        if idx is None:
            return None
        n = self.nodes[idx]
        if n.domain not in ("", "ai.onnx"):
            return None
        if n.op_type == "Loop":
            from loop_bounds import dimension_bound

            return dimension_bound(self, n, value)
        if n.op_type == "NonMaxSuppression" and len(n.input) > 1:
            boxes = self.shapes.get(n.input[0])
            scores = self.shapes.get(n.input[1])
            if boxes and scores and len(boxes) == len(scores) == 3:
                dims = [boxes[0], boxes[1], scores[1]]
                if all(isinstance(d, int) and d >= 0 for d in dims):
                    return max(3, math.prod(dims))
        if n.op_type == "NonZero":
            parent = self.shapes.get(n.input[0])
            if parent is not None and all(
                isinstance(d, int) and d >= 0 for d in parent
            ):
                return max(len(parent), math.prod(parent))
            if parent is not None:
                limit = self.dimension_upper_bound(n.input[0], seen)
                if limit is not None:
                    count = math.prod(d if d is not None else limit for d in parent)
                    return max(len(parent), count)
        unary_shape = {
            "QuantizeLinear",
            "DequantizeLinear",
            "Relu",
            "Elu",
            "Sigmoid",
            "Tanh",
            "Softmax",
            "Abs",
            "Neg",
            "Floor",
            "Ceil",
            "Round",
            "Not",
            "Clip",
            "TopK",
        }
        if n.op_type == "GatherElements":
            return self.dimension_upper_bound(n.input[1], seen)
        if n.op_type == "Gather":
            data = self.shapes.get(n.input[0])
            if (
                data is not None
                and len(data) == 1
                and self.attrs(n).get("axis", 0) in (-1, 0)
            ):
                return self.dimension_upper_bound(n.input[1], seen)
        if n.op_type in unary_shape:
            return self.dimension_upper_bound(n.input[0], seen)
        shape_union = {
            "Add",
            "Sub",
            "Mul",
            "Div",
            "Min",
            "Max",
            "Equal",
            "Less",
            "LessOrEqual",
            "Greater",
            "GreaterOrEqual",
            "And",
            "Or",
            "Xor",
            "Where",
            "MatMul",
            "Gather",
            "GatherND",
            "Concat",
        }
        if n.op_type in shape_union:
            values = n.input[:2] if n.op_type in {"Gather", "GatherND"} else n.input
            limits = [self.dimension_upper_bound(v, seen) for v in values]
            if all(v is not None for v in limits):
                return sum(limits) if n.op_type == "Concat" else max([1, *limits])
        if n.op_type in {"Reshape", "Flatten"}:
            parent = self.shapes.get(n.input[0])
            if parent is not None and all(isinstance(d, int) and d > 0 for d in parent):
                return math.prod(parent)
            return None  # an empty input permits arbitrarily large other axes
        if n.op_type in (VIEWS | REDUCTIONS | {"Cast", "CumSum", "Slice", "Split"}):
            bound = self.dimension_upper_bound(n.input[0], seen)
            return max(bound, 1) if bound is not None else None
        return None

    def read_external_constant(
        self, tensor: Any, value_name: Any
    ) -> np.ndarray[Any, Any] | None:
        if self.external_base is None:
            return None
        # The numeric transfer rules do not interpret floating matrix or
        # convolution parameters. Their shapes/types suffice; leave even small
        # payloads external. Shared numerical observers and lexical captures
        # retain the bounded reader below.
        uses = self.uses.get(value_name, [])
        if (
            tensor.data_type in FLOAT_TYPES
            and value_name not in self.outputs
            and value_name not in self._captured_values
            and uses
            and all(
                port > 0
                and self.nodes[index].domain in ("", "ai.onnx")
                and self.nodes[index].op_type
                in {"Conv", "ConvTranspose", "MatMul", "Gemm"}
                and self.nodes[index].output
                and self.types.get(self.nodes[index].output[0]) in FLOAT_TYPES
                for index, port in uses
            )
        ):
            return None
        if tensor.data_type not in set(INT_TYPES) | FLOAT_TYPES:
            return None
        dtype = helper.tensor_dtype_to_np_dtype(tensor.data_type)
        dtype = np.dtype(dtype)
        size = math.prod(tensor.dims) * dtype.itemsize
        if (
            dtype.kind not in "iufb"
            or size
            > (
                16 * 1024**2
                if tensor.data_type in {T.INT64, T.UINT64, T.INT32, T.UINT32}
                else 65536
            )
            or self._external_bytes + size > 64 * 1024**2
        ):
            return None
        ext = {v.key: v.value for v in tensor.external_data}
        location = ext.get("location")
        if not location or Path(location).is_absolute() or ".." in Path(location).parts:
            return None
        base = Path(self.external_base).resolve()
        path = (base / location).resolve()
        if not path.is_relative_to(base) or not path.is_file():
            return None
        offset = int(ext.get("offset", "0"))
        if offset < 0 or int(ext.get("length", str(size))) < size:
            return None
        with path.open("rb") as stream:
            stream.seek(offset)
            data = stream.read(size)
        if len(data) != size:
            return None
        self._external_bytes += size
        self.external_proofs.append(
            {
                "tensor": value_name,
                "location": location,
                "offset": offset,
                "length": size,
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
        return (
            np.frombuffer(data, dtype=dtype.newbyteorder("<"))
            .reshape(tensor.dims)
            .copy()
        )

    @staticmethod
    def attrs(node: Any) -> Any:
        return {a.name: helper.get_attribute_value(a) for a in node.attribute}

    def scalar(self, name: Any) -> Any:
        a = self.constants.get(name)
        return a.reshape(-1)[0].item() if a is not None and a.size == 1 else None

    def identity(self, index: Any) -> Any:
        n = self.nodes[index]
        return {
            "index": index,
            "name": n.name,
            "domain": n.domain,
            "op_type": n.op_type,
            "outputs": list(n.output),
        }

    def selection_equivalences(self) -> Any:
        """Same row-major lane selected through different shape-only views."""
        groups: dict[tuple[Any, ...], list[str]] = {}
        flat_views = VIEWS - {"Transpose"}
        for node in self.nodes:
            if node.domain not in ("", "ai.onnx") or node.op_type not in {
                "Gather",
                "Slice",
            }:
                continue
            source = node.input[0]
            shape = self.shapes.get(source)
            if not shape or any(not isinstance(d, int) or d <= 0 for d in shape):
                continue
            attrs = self.attrs(node)
            width = shape[-1]
            lane = None
            if node.op_type == "Gather":
                axis = attrs.get("axis", 0)
                if axis % len(shape) != len(shape) - 1:
                    continue
                idx = self.scalar(node.input[1])
                if type(idx) is int and -width <= idx < width:
                    lane = idx % width
            else:
                if len(node.input) < 3:
                    continue
                starts = self.constants.get(node.input[1])
                ends = self.constants.get(node.input[2])
                axes = (
                    self.constants.get(node.input[3])
                    if len(node.input) > 3 and node.input[3]
                    else np.arange(starts.size)
                    if starts is not None
                    else None
                )
                steps = (
                    self.constants.get(node.input[4])
                    if len(node.input) > 4 and node.input[4]
                    else np.ones(starts.size, dtype=np.int64)
                    if starts is not None
                    else None
                )
                if starts is None or ends is None or axes is None or steps is None:
                    continue
                if (
                    any(x.ndim != 1 for x in [starts, ends, axes, steps])
                    or len({x.size for x in [starts, ends, axes, steps]}) != 1
                ):
                    continue
                good = True
                for start, end, axis, step in zip(starts, ends, axes, steps):
                    axis = int(axis) % len(shape)
                    a, b, c = slice(int(start), int(end), int(step)).indices(
                        shape[axis]
                    )
                    if axis == len(shape) - 1 and c == 1 and b - a == 1:
                        lane = a
                    elif (a, b, c) != (0, shape[axis], 1):
                        good = False
                if not good:
                    continue
            if lane is None:
                continue
            root = source
            while root in self.producer:
                parent = self.nodes[self.producer[root]]
                if (
                    parent.domain not in ("", "ai.onnx")
                    or parent.op_type not in flat_views
                ):
                    break
                root = parent.input[0]
            key = (root, lane, width, math.prod(shape[:-1]))
            if self.types.get(node.output[0]) in INT_TYPES:
                groups.setdefault(key, []).append(node.output[0])
        return [values for values in groups.values() if len(values) > 1]


def load_model(source: Any, external_data_dir: Any = None) -> ModelGraph:
    if isinstance(source, onnx.ModelProto):
        data = source.SerializeToString(deterministic=True)
        model = onnx.ModelProto.FromString(data)
    else:
        data = Path(source).read_bytes()
        model = (
            onnx.parser.parse_model(data.decode())
            if data.lstrip().startswith(b"<")
            else onnx.load_model_from_string(data)
        )
    source_sha256 = hashlib.sha256(data).hexdigest()
    del data
    return ModelGraph(
        model,
        source_sha256,
        external_base=(
            external_data_dir
            if external_data_dir is not None
            else Path(source).parent
            if not isinstance(source, onnx.ModelProto)
            else None
        ),
    )


class RangeAnalysis:
    def __init__(
        self, graph: Any, input_ranges: Any = None, assume_defined: Any = False
    ) -> None:
        self.g = graph
        self.assume_defined = assume_defined
        self.input_ranges = input_ranges or {}
        unknown = set(self.input_ranges) - graph.inputs
        if unknown:
            raise ValueError(f"Unknown model input ranges: {sorted(unknown)}")
        self.dg = DataflowGraph(
            [
                Node(
                    str(i),
                    n.op_type,
                    list(n.input),
                    list(n.output),
                    partial(self.forward, i),
                    partial(self.backward, i),
                )
                for i, n in enumerate(graph.nodes)
                if any(
                    graph.types.get(v)
                    in (
                        set(INT_TYPES) | FLOAT_TYPES
                        if assume_defined
                        else set(INT_TYPES)
                    )
                    for v in n.output
                )
                or n.op_type
                in {
                    "Gather",
                    "ScatterElements",
                    "GatherND",
                    "ScatterND",
                }
            ]
        )
        aliases = graph.selection_equivalences()
        if aliases:
            original = self.dg.nodes
            for index, values in enumerate(aliases):

                def transfer(ins: Any, values: Any = values) -> Any:
                    common = Interval.top()
                    for item in ins:
                        common = common.meet(item.interval)
                    return {name: fact(common) for name in values}

                original.append(
                    Node(
                        f"alias-{index}",
                        "EquivalentSelection",
                        list(values),
                        [],
                        transfer,
                        None,
                    )
                )
            self.dg = DataflowGraph(original)
        for name, dt in graph.types.items():
            if dt in INT_TYPES:
                self.dg.seed(name, fact(bounds(dt)))
        for name, a in graph.constants.items():
            if a.dtype.kind in "iub" and a.size:
                self.dg.seed(name, fact(Interval(int(a.min()), int(a.max()))))
            elif (
                assume_defined
                and a.dtype.kind == "f"
                and a.size
                and not np.isnan(a).any()
            ):
                self.dg.seed(name, fact(Interval(float(a.min()), float(a.max()))))
        for idx, proof in graph.lane_overwrites.items():
            self.dg.seed(
                graph.nodes[idx].input[1], fact(Interval(*proof["index_range"]))
            )
        for name, request in self.input_ranges.items():
            if graph.types.get(name) not in INT_TYPES:
                raise ValueError(f"Input {name} is not integer/bool")
            if (
                not isinstance(request, dict)
                or set(request) != {"min", "max"}
                or any(type(request[k]) is not int for k in request)
            ):
                raise ValueError("Input ranges require integer min and max")
            iv = Interval(request["min"], request["max"])
            if not fits(iv, bounds(graph.types[name])):
                raise ValueError(f"Invalid range for {name}: {request}")
            self.dg.seed(name, fact(iv))
        self.dg.solve(max_rounds=max(10_000, len(graph.nodes) * 128))
        self.inconsistent = sorted(
            k for k, v in self.dg.fact.items() if v.interval.is_bottom
        )

    def get(self, name: str) -> Interval:
        return self.dg.get(name).interval

    def axes(self, node: Any) -> Any:
        a = self.g.attrs(node)
        if len(node.input) > 1 and node.input[1]:
            cv = self.g.constants.get(node.input[1])
            if cv is None:
                return None
            return [int(x) for x in cv.reshape(-1)]
        return a.get("axes", [])

    def reduction_count(self, node: Any, *, upper_bound: bool = False) -> Any:
        shape = self.g.shapes.get(node.input[0])
        axes = self.axes(node)
        if shape is None or axes is None:
            return None
        if not axes:
            if self.g.attrs(node).get("noop_with_empty_axes", 0):
                return 1
            axes = list(range(len(shape)))
        if any(not -len(shape) <= a < len(shape) for a in axes) or len(
            set(a % len(shape) for a in axes)
        ) != len(axes):
            return None
        dims = [shape[a] for a in axes]
        if all(isinstance(d, int) for d in dims):
            return math.prod(dims)
        if upper_bound:
            limit = self.g.dimension_upper_bound(node.input[0])
            if limit is not None:
                return math.prod(d if d is not None else limit for d in dims)
        return None

    def math_result(self, node: Any, ins: Any) -> Any:
        op = node.op_type
        a = ins[0] if ins else Interval.top()
        b = ins[1] if len(ins) > 1 else Interval.top()
        if op == "Add":
            return Interval(a.lo + b.lo, a.hi + b.hi)
        if op == "Sub":
            return Interval(a.lo - b.hi, a.hi - b.lo)
        if op == "Mul":
            return multiply(a, b)
        if op == "Sign":

            def sign(x: Any) -> Any:
                return -1 if x < 0 else 1 if x > 0 else 0

            return Interval(sign(a.lo), sign(a.hi))
        if op == "Neg":
            return Interval(-a.hi, -a.lo)
        if op == "Abs":
            return Interval(
                0 if a.lo <= 0 <= a.hi else min(abs(a.lo), abs(a.hi)),
                max(abs(a.lo), abs(a.hi)),
            )
        if (
            op == "Div"
            and b.lo == b.hi
            and b.lo not in (0, math.inf, -math.inf)
            and math.isfinite(a.lo)
            and math.isfinite(a.hi)
        ):
            vals = [divide_integer(int(x), int(b.lo)) for x in (a.lo, a.hi)]
            return Interval(min(vals), max(vals))
        if op == "Mod" and b.lo == b.hi and b.lo > 0 and math.isfinite(b.lo):
            if self.g.attrs(node).get("fmod", 0) == 0:
                return Interval(0, b.lo - 1)
            return Interval(-(b.lo - 1) if a.lo < 0 else 0, b.lo - 1)
        if op in REDUCTIONS | {"CumSum"}:
            count = (
                self.reduction_count(node)
                if op != "CumSum"
                else self.cumsum_count(node)
            )
            if op == "ReduceSum" and count is None:
                limit = self.reduction_count(node, upper_bound=True)
                if limit is not None:
                    return multiply(a, Interval(0, limit))
            if count is None or count == 0:
                return None
            if op in {"ReduceMin", "ReduceMax", "ReduceMean"}:
                return a
            if op == "ReduceSum":
                return Interval(a.lo * count, a.hi * count)
            if op == "CumSum":
                return hull([Interval.point(0), a, multiply(a, Interval.point(count))])
            if op == "ReduceProd" and count <= 64:
                v = Interval.point(1)
                for _ in range(count):
                    v = multiply(v, a)
                return v
        return None

    def cumsum_count(self, node: Any) -> Any:
        shape = self.g.shapes.get(node.input[0])
        axis = self.g.scalar(node.input[1])
        if shape is None or axis is None or not -len(shape) <= axis < len(shape):
            return None
        return shape[axis]

    def guard_constraints(self, value: Any, truth: Any, depth: Any = 0) -> Any:
        if depth > 64:
            return {}
        index = self.g.producer.get(value)
        if index is None:
            return {}
        node = self.g.nodes[index]
        if node.domain not in ("", "ai.onnx"):
            return {}
        op = node.op_type
        if op == "Not":
            return self.guard_constraints(node.input[0], not truth, depth + 1)
        if (op == "And" and truth) or (op == "Or" and not truth):
            result: dict[str, Interval] = {}
            for child in node.input:
                for key, iv in self.guard_constraints(child, truth, depth + 1).items():
                    result[key] = result.get(key, Interval.top()).meet(iv)
            return result
        if op not in COMPARE:
            return {}
        value = node.input[0]
        c = self.g.scalar(node.input[1])
        if type(c) is not int:
            c = self.g.scalar(node.input[0])
            value = node.input[1]
            op = {
                "Less": "Greater",
                "LessOrEqual": "GreaterOrEqual",
                "Greater": "Less",
                "GreaterOrEqual": "LessOrEqual",
                "Equal": "Equal",
            }[op]
        if type(c) is not int or self.g.types.get(value) not in INT_TYPES:
            return {}
        true_bounds = {
            "Less": Interval.at_most(c - 1),
            "LessOrEqual": Interval.at_most(c),
            "Greater": Interval.at_least(c + 1),
            "GreaterOrEqual": Interval.at_least(c),
            "Equal": Interval.point(c),
        }
        false_bounds = {
            "Less": Interval.at_least(c),
            "LessOrEqual": Interval.at_least(c + 1),
            "Greater": Interval.at_most(c),
            "GreaterOrEqual": Interval.at_most(c - 1),
        }
        table = true_bounds if truth else false_bounds
        return {value: table[op]} if op in table else {}

    def guarded_value(self, value: Any, constraints: Any, depth: Any = 0) -> Any:
        current = self.get(value)
        if depth > 64:
            return current
        if value in constraints:
            return current.meet(constraints[value])
        index = self.g.producer.get(value)
        if index is None:
            return current
        node = self.g.nodes[index]
        if node.domain not in ("", "ai.onnx"):
            return current
        if node.op_type == "Identity":
            return current.meet(
                self.guarded_value(node.input[0], constraints, depth + 1)
            )
        if node.op_type in ARITHMETIC:
            ins = [self.guarded_value(v, constraints, depth + 1) for v in node.input]
            if any(iv.is_bottom for iv in ins):
                return Interval.bottom()
            result = self.math_result(node, ins)
            if result is not None and fits(result, bounds(self.g.types.get(value))):
                return current.meet(result)
        return current

    def forward(self, index: Any, facts: Any) -> Any:
        n = self.g.nodes[index]
        op = n.op_type
        a = self.g.attrs(n)
        if n.domain not in ("", "ai.onnx") or not n.output:
            return {}
        ins = [v.interval for v in facts]
        if any(iv.is_bottom for iv in ins):
            return {}

        def out(iv: Any, port: Any = 0) -> Any:
            if iv is None or self.g.types.get(n.output[port]) not in INT_TYPES:
                return {}
            return {n.output[port]: fact(iv)}

        if self.assume_defined and self.g.types.get(n.output[0]) in FLOAT_TYPES:
            iv = float_transfer(self.g, n, ins)
            result = {n.output[0]: fact(iv)} if iv is not None else {}
            if op == "Split" and ins:
                result.update({v: fact(ins[0]) for v in n.output})
            if op == "TopK" and len(n.output) > 1:
                size = self.axis_size(n, 0)
                if size and size > 0:
                    result[n.output[1]] = fact(Interval(0, size - 1))
            return result
        if (
            self.assume_defined
            and op == "Cast"
            and ins
            and self.g.types.get(n.input[0]) in FLOAT_TYPES
            and self.g.types.get(n.output[0]) in INT_TYPES
        ):
            return out(
                Interval(0, 1)
                if self.g.types[n.output[0]] == T.BOOL
                else to_integer(ins[0], bounds(self.g.types[n.output[0]]))
            )
        if op in COMPARE | LOGICAL:
            return out(Interval(0, 1))
        if op in VIEWS | SELECTIONS | {"TopK"}:
            result = (
                out(ins[0]) if ins and self.g.types.get(n.input[0]) in INT_TYPES else {}
            )
            if op == "TopK" and len(n.output) > 1:
                size = self.axis_size(n, 0)
                if size and size > 0:
                    result.update(out(Interval(0, size - 1), 1))
            return result
        if op in {"ArgMax", "ArgMin"}:
            size = self.axis_size(n, 0)
            return out(Interval(0, size - 1)) if size and size > 0 else {}
        if op == "NonMaxSuppression" and len(n.input) > 1:
            boxes = self.g.shapes.get(n.input[0])
            scores = self.g.shapes.get(n.input[1])
            if boxes and scores and len(boxes) == len(scores) == 3:
                dims = [boxes[0], boxes[1], scores[1]]
                if all(isinstance(d, int) and d > 0 for d in dims):
                    return out(Interval(0, max(dims) - 1))
        if op == "NonZero":
            shp = self.g.shapes.get(n.input[0])
            if not shp or any(d == 0 for d in shp):
                return {}
            limit = self.g.dimension_upper_bound(n.input[0])
            return out(Interval(0, limit - 1)) if limit and limit > 0 else {}
        if op in {"Shape", "Size"}:
            shp = self.g.shapes.get(n.input[0])
            if shp is not None and all(isinstance(d, int) for d in shp):
                if op == "Size":
                    return out(Interval.point(math.prod(shp)))
                shp = shp[a.get("start", 0) : a.get("end", len(shp))]
                return out(Interval(min(shp), max(shp))) if shp else {}
            if op == "Shape":
                limit = self.g.dimension_upper_bound(n.input[0])
                if limit is not None:
                    return out(Interval(0, limit))
        if op == "OneHot" and len(ins) > 2:
            return out(ins[2])
        if op == "Split" and ins:
            return {
                name: fact(ins[0])
                for name in n.output
                if self.g.types.get(name) in INT_TYPES
            }
        if op == "Concat":
            return out(hull(ins))
        if op == "Where" and len(ins) >= 3:
            cond = self.g.scalar(n.input[0])
            if cond is not None:
                return out(ins[1] if cond else ins[2])
            # These facts apply only to the selected arm. They never seed a
            # global constraint on the guarded coordinate or its other users.
            yes = self.guarded_value(
                n.input[1], self.guard_constraints(n.input[0], True)
            )
            no = self.guarded_value(
                n.input[2], self.guard_constraints(n.input[0], False)
            )
            return out(yes.join(no))
        if op in {"ScatterElements", "ScatterND"}:
            mode = a.get("reduction", b"none")
            if mode in ("none", b"none", "min", b"min", "max", b"max"):
                return out(ins[0].join(ins[2]))
            shape = self.g.shapes.get(n.input[1])
            if (
                mode in ("add", b"add")
                and shape is not None
                and all(isinstance(d, int) for d in shape)
            ):
                updates = multiply(ins[2], Interval(0, math.prod(shape)))
                iv = Interval(ins[0].lo + updates.lo, ins[0].hi + updates.hi)
                if fits(iv, bounds(self.g.types.get(n.output[0]))):
                    return out(iv)
            return {}
        if op == "Pad" and ins:
            mode = a.get("mode", b"constant")
            if mode not in ("constant", b"constant"):
                return out(ins[0])
            cv = self.g.scalar(n.input[2]) if len(n.input) > 2 and n.input[2] else 0
            return out(ins[0].join(Interval.point(int(cv)))) if cv is not None else {}
        if op == "Clip" and ins:
            lo = (
                self.g.scalar(n.input[1])
                if len(n.input) > 1 and n.input[1]
                else a.get("min", -math.inf)
            )
            hi = (
                self.g.scalar(n.input[2])
                if len(n.input) > 2 and n.input[2]
                else a.get("max", math.inf)
            )
            if lo is not None and hi is not None and lo <= hi:
                return out(
                    Interval(max(lo, min(hi, ins[0].lo)), max(lo, min(hi, ins[0].hi)))
                )
        if op == "Cast" and ins:
            to = self.g.types.get(n.output[0])
            src = self.g.types.get(n.input[0])
            if src not in INT_TYPES or to not in INT_TYPES:
                return {}
            if to == T.BOOL:
                if ins[0].lo == ins[0].hi == 0:
                    return out(Interval.point(0))
                if ins[0].hi < 0 or ins[0].lo > 0:
                    return out(Interval.point(1))
                return out(Interval(0, 1))
            if fits(ins[0], bounds(to)):
                return out(ins[0])
            if ins[0].lo == ins[0].hi:
                lo, hi = INT_TYPES[to]
                width = hi - lo + 1
                return out(Interval.point((int(ins[0].lo) - lo) % width + lo))
            return {}  # narrowing/wrapping cast: retain target dtype bounds
        if op == "Range" and len(n.input) == 3:
            start, limit, step = (self.g.scalar(x) for x in n.input)
            if all(type(x) is int for x in [start, limit, step]) and step:
                if (step > 0 and start < limit) or (step < 0 and start > limit):
                    count = (abs(limit - start) + abs(step) - 1) // abs(step)
                    last = start + (count - 1) * step
                    return out(Interval(min(start, last), max(start, last)))
        if ins and self.g.types.get(n.input[0]) in INT_TYPES:
            iv = self.math_result(n, ins)
            if iv is not None:
                dt = bounds(self.g.types.get(n.output[0]))
                # An assumption about source overflow never licenses overflow
                # of a narrower replacement. The planner checks that separately.
                if fits(iv, dt):
                    return out(iv)
                if self.assume_defined:
                    return out(iv.meet(dt))
        return {}

    def axis_size(self, node: Any, port: Any) -> Any:
        """An exact extent or conservative upper bound, never a shape value."""
        shape = self.g.shapes.get(node.input[port])
        axis = self.g.attrs(node).get("axis", -1 if node.op_type == "TopK" else 0)
        if shape is not None and -len(shape) <= axis < len(shape):
            if shape[axis] is not None:
                return shape[axis]
            return self.g.dimension_upper_bound(node.input[port])
        return None

    def backward(self, index: Any, outputs: Any, inputs: Any) -> Any:
        n = self.g.nodes[index]
        op = n.op_type
        if n.domain not in ("", "ai.onnx"):
            return {}
        if op in ARITHMETIC and n.input and self.g.types.get(n.input[0]) in FLOAT_TYPES:
            return {}  # no inverse floating-point arithmetic proof
        ins = [x.interval for x in inputs]
        outs = [x.interval for x in outputs]
        if not outs or any(x.is_bottom for x in ins + outs):
            return {}
        result = {}

        def add(port: Any, iv: Any) -> Any:
            if (
                port < len(n.input)
                and n.input[port]
                and self.g.types.get(n.input[port]) in INT_TYPES
            ):
                result[n.input[port]] = fact(iv)

        if (
            self.assume_defined
            and op in {"Gather", "GatherElements", "ScatterElements"}
            and len(n.input) > 1
        ):
            size = self.axis_size(n, 0)
            if size and size > 0:
                add(1, Interval(-size, size - 1))
        if self.assume_defined and op in {"GatherND", "ScatterND"} and len(n.input) > 1:
            shape = self.g.shapes.get(n.input[0])
            indices = self.g.shapes.get(n.input[1])
            batch = self.g.attrs(n).get("batch_dims", 0)
            if (
                shape
                and indices
                and isinstance(indices[-1], int)
                and isinstance(batch, int)
            ):
                dims = shape[batch : batch + indices[-1]]
                if (
                    0 <= batch
                    and 1 <= indices[-1]
                    and len(dims) == indices[-1]
                    and all(isinstance(d, int) and d > 0 for d in dims)
                ):
                    extent = max(dims)
                    add(1, Interval(-extent, extent - 1))
        if op in VIEWS:
            add(0, outs[0])
        elif op == "Concat":
            for i in range(len(ins)):
                add(i, outs[0])
        elif (
            op == "Cast"
            and ins
            and fits(ins[0], bounds(self.g.types.get(n.output[0])))
            and self.g.types.get(n.input[0]) in INT_TYPES
            and self.g.types.get(n.output[0]) in INT_TYPES
            and self.g.types.get(n.output[0]) != T.BOOL
        ):
            add(0, outs[0])
        elif op in {"Add", "Sub", "Mul", "Neg"} and ins:
            iv = self.math_result(n, ins)
            if not self.assume_defined and (
                iv is None or not fits(iv, bounds(self.g.types.get(n.output[0])))
            ):
                return result
            o = outs[0]
            if op == "Add":
                add(0, Interval(o.lo - ins[1].hi, o.hi - ins[1].lo))
                add(1, Interval(o.lo - ins[0].hi, o.hi - ins[0].lo))
            elif op == "Sub":
                add(0, Interval(o.lo + ins[1].lo, o.hi + ins[1].hi))
                add(1, Interval(ins[0].lo - o.hi, ins[0].hi - o.lo))
            elif op == "Neg":
                add(0, Interval(-o.hi, -o.lo))
            else:
                for p in (0, 1):
                    c = self.g.scalar(n.input[1 - p])
                    if type(c) is int and c:
                        low, high = (o.lo, o.hi) if c > 0 else (o.hi, o.lo)
                        add(
                            p,
                            Interval(
                                ceil_div(low, c),
                                high // c
                                if isinstance(high, int)
                                else high / (1 if c > 0 else -1),
                            ),
                        )
        # Where, Slice/Gather/TopK and overwrite Scatter do not constrain every
        # source element. Clip bounds are observation demands, not input facts.
        return result
