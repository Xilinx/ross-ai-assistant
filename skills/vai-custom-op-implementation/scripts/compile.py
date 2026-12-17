#!/usr/bin/env python3
# Copyright (C) 2022 - 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

"""Compile ONNX models for VitisAI or run CPU inference.

Usable both as a CLI tool and as a library.

CLI examples:
    # Compile for VitisAI (cache dir = model stem, removes old cache)
    python compile.py model_a.onnx --vitisai-config vitisai_config.json

    # Compile keeping existing cache
    python compile.py model_a.onnx --keep-cache

    # Run CPU inference (like run_cpu_reference.py)
    python compile.py model_a.onnx --cpu --input-dir input_data --output-dir output_a

    # Compile with specific cache directory
    python compile.py model_b.onnx --cache-dir custom_cache
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort

try:
    import custom_ops_onnx_utils  # noqa: E402
    import custom_ops_utils  # noqa: E402
except ImportError:
    sys.path.append(str(Path(__file__).resolve().parent))
    import custom_ops_onnx_utils  # noqa: E402
    import custom_ops_utils  # noqa: E402


def is_no_such_device_error(e: Exception) -> bool:
    return "ERROR during FlexMLHWRunner creation:  No such device" in str(e)


# Stack limit a compile runs under, in bytes: 1024x the usual 8 MiB default, which is
# what the deeply recursive compiles of larger designs need. Finite on purpose. With an
# *unlimited* stack the kernel clamps the mmap gap to MAX_GAP (TASK_SIZE/6*5 = 106.67
# TiB), so mmap_base = 128 TiB - gap - rnd can land as low as 5 TiB - inside the fixed
# shadow range [0x00007fff7000-0x10007fff7fff] that an ASan-instrumented child then
# cannot map, aborting before main (google/sanitizers#856, and APRO-7514 for what that
# costs a CI run). Any finite value keeps the gap at itself, so mmap_base stays above
# 111 TiB and the collision cannot happen.
_STACK_LIMIT_BYTES = 8 * 1024**3


def _raise_stack_limit() -> None:
    """Raise the stack limit towards ``_STACK_LIMIT_BYTES``, lowering an unlimited one.

    `resource` is POSIX-only, so this is a no-op on Windows rather than an
    ImportError.
    """
    if sys.platform == "win32":
        return

    import resource

    soft, hard = resource.getrlimit(resource.RLIMIT_STACK)
    target = _STACK_LIMIT_BYTES
    if hard != resource.RLIM_INFINITY:
        target = min(target, hard)
    if soft != resource.RLIM_INFINITY and soft >= target:
        return

    try:
        resource.setrlimit(resource.RLIMIT_STACK, (target, hard))
    except (OSError, ValueError) as exc:
        print(f"WARNING: could not set the stack limit to {target} bytes: {exc}")


def scan_aiecompiler_errors(cache_dir: Path) -> list[str]:
    """Return the aiecompiler errors found in the compile logs (empty if none).

    An L2 buffer overlap promoted to an error via
    `--msg-severity="77-23879:error:100"`, for instance, produces no hardware
    artifacts, so the reported ERROR is the only evidence.
    """
    import re

    err_re = re.compile(r"^ERROR:\s*\[")  # e.g. "ERROR: [aiecompiler 77-23879] ..."
    summary_re = re.compile(
        r"ERROR:(\d+)\)"
    )  # e.g. "(WARNING:42, CRITICAL-WARNING:1, ERROR:1)"
    errors: list[str] = []
    for name in ("AIECompiler.log", "aiecompiler-flexml.log"):
        for log in sorted(cache_dir.rglob(name)):
            try:
                lines = log.read_text(errors="ignore").splitlines()
            except OSError:
                continue
            for line in lines:
                s = line.strip()
                if err_re.match(s):
                    errors.append(f"[aiecompiler] {log}: {s}")
                    continue
                m = summary_re.search(s)
                if m and int(m.group(1)) > 0:
                    errors.append(f"[aiecompiler] {log}: {s}")
    # De-duplicate while preserving order.
    seen: set[str] = set()
    unique: list[str] = []
    for e in errors:
        if e not in seen:
            seen.add(e)
            unique.append(e)
    return unique


def scan_errors(cache_dir: Path) -> list[str]:
    """Collect the errors reported by each compile component, tagged per component.

    A VitisAI compile can "succeed" at the top level (no exception, prints
    "Compilation successful", exit 0) while a component underneath FAILED: VAIP
    catches the failure and silently falls the subgraph back to CPU. So every
    component's logs are scanned explicitly and the findings are surfaced.

    Only aiecompiler is scanned today. Add the tensor_expr / frontend / backend
    scanners here as they are written; each returns messages already tagged with
    its component, so the caller only has to print them.
    """
    errors: list[str] = []
    errors += scan_aiecompiler_errors(cache_dir)
    return errors


def run_codegen_analysis(cache_dir: Path) -> None:
    """Post-compile codegen health check on the AIE disassembly (.lst).

    Off by default; when enabled it runs after a successful compile. Any
    ERROR-severity finding (e.g. a scalar software float-divide `__divsf3`,
    which should be `aie::inv`) fails the build -- a non-fatal warning would
    just be ignored in an automated loop, so we only error on things we are
    sure about, and each finding carries a machine-readable code and the
    canonical fix.
    """
    import post_compile_checks

    errors = post_compile_checks.analyze(cache_dir)
    if errors:
        codes = ", ".join(sorted({f.code for f in errors}))
        raise RuntimeError(
            f"codegen analysis reported error(s) [{codes}]; see findings above "
            f"and fix them (or run post_compile_checks.py {cache_dir} for details)"
        )


def compile_vitisai(
    model_path: Path,
    vitisai_config: Path,
    cache_dir: Path | None = None,
    keep_cache: bool = False,
    analyze: bool = False,
    session_config: dict[str, str] | None = None,
) -> Path:
    """Compile model for VitisAI.

    Args:
        model_path: Path to ONNX model
        vitisai_config: Path to vitisai_config.json
        cache_dir: Cache directory (default: model stem)
        keep_cache: If False (default), remove cache directory before compilation
        analyze: If True, run the post-compile codegen analysis (off by default)
        session_config: ONNX Runtime session config entries (default: none);
            run.py must get the same entries

    Returns:
        The cache directory the artifacts were written to, so a library caller
        does not have to re-derive the default.

    Raises:
        RuntimeError: a compile component reported errors, or the codegen
            analysis failed.
    """
    if cache_dir is None:
        cache_dir = Path(model_path.stem)

    # Remove cache directory by default for clean compilation.
    if not keep_cache and cache_dir.exists():
        import shutil

        print(f"Removing existing cache directory: {cache_dir}/")
        shutil.rmtree(cache_dir)

    cache_dir.mkdir(parents=True, exist_ok=True)

    print(f"Compiling {model_path.name} for VitisAI...")
    print(f"  Cache directory: {cache_dir}/")
    print(f"  VitisAI config: {vitisai_config}")
    custom_ops_config = vitisai_config.parent / custom_ops_utils.CUSTOM_OPS_CONFIG_NAME
    if custom_ops_config.exists():
        print(f"  Custom ops config: {custom_ops_config}")

    # Register custom ops if config has them
    if vitisai_config.exists():
        custom_ops_utils.register_custom_ops_from_vitisai_config(vitisai_config)

    options = custom_ops_utils.vitisai_session_options(session_config)

    # A large stack is required for larger designs (see _STACK_LIMIT_BYTES).
    _raise_stack_limit()
    try:
        ort.InferenceSession(
            str(model_path),
            options,
            providers=["VitisAIExecutionProvider"],
            provider_options=[
                {
                    "target": "VAIML",
                    "config_file": str(vitisai_config),
                    "ai_analyzer_visualization": 1,
                    "ai_analyzer_profiling": 1,
                    "cache_dir": str(cache_dir),
                    "cache_key": "cache",
                }
            ],
        )
        success_msg = f"✓ Compilation successful: {model_path.name}"
    except Exception as e:
        if is_no_such_device_error(e):
            success_msg = (
                f"✓ Compilation successful (no device for execution): {model_path.name}"
            )
        else:
            raise

    # A component can fail while the top level still reports success, so never
    # trust the absence of an exception (see scan_errors).
    errors = scan_errors(cache_dir)
    if errors:
        print(
            f"✗ Compilation FAILED: found the following {len(errors)} error(s) "
            f"(subgraph likely fell back to CPU): {model_path.name}",
            file=sys.stderr,
        )
        for line in errors:
            print(f"    {line}", file=sys.stderr)
        raise RuntimeError(f"compile errors reported; see logs under {cache_dir}/")

    print(success_msg)

    # Default-on codegen health check of the AIE disassembly (.lst).
    if analyze:
        run_codegen_analysis(cache_dir)

    return cache_dir


def run_cpu_inference(
    model_path: Path,
    input_dir: Path | None = None,
    output_dir: Path | None = None,
    vitisai_config: Path | None = None,
) -> dict[str, np.ndarray]:
    """Run model on CPU and save outputs.

    Args:
        model_path: Path to ONNX model
        input_dir: Directory with inputs (or None to generate)
        output_dir: Directory to save outputs (default: <model_stem>_outputs)
        vitisai_config: Path to vitisai_config.json for custom ops

    Returns:
        Dict mapping output names to numpy arrays
    """
    if output_dir is None:
        output_dir = Path(f"{model_path.stem}_outputs")

    print(f"Running {model_path.name} on CPU...")

    # Register custom ops if config provided
    if vitisai_config and vitisai_config.exists():
        custom_ops_utils.register_custom_ops_from_vitisai_config(vitisai_config)

    # Load model
    model = onnx.load(model_path)

    # Load or generate inputs
    if input_dir and input_dir.exists():
        feeds = custom_ops_onnx_utils.load_inputs(input_dir, model.graph)
    else:
        where = input_dir or Path(f"{model_path.stem}_inputs")
        print(
            f"NOTE: no input data in {where}/, so RANDOM inputs are generated. "
            f"To run on your own data, put an inputs.npz (or one <input_name>.npy "
            f"per input) in {where}/ first."
        )
        feeds = custom_ops_onnx_utils.generate_and_save_inputs(
            model.graph, input_dir, seed=42, model_stem=model_path.stem
        )

    # Run inference
    session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
    output_names = [o.name for o in session.get_outputs()]
    results = session.run(None, feeds)
    outputs = dict(zip(output_names, results))

    # Print output info
    for name, arr in outputs.items():
        print(
            f"  Output '{name}': shape={arr.shape}, dtype={arr.dtype}, "
            f"min={arr.min():.6f}, max={arr.max():.6f}"
        )

    # Save outputs
    custom_ops_utils.save_outputs(outputs, output_dir)

    print(f"✓ CPU inference successful: {model_path.name}")
    return outputs


def build_parser() -> argparse.ArgumentParser:
    """Return the CLI parser, so callers can extend or introspect it."""
    parser = argparse.ArgumentParser(
        description="Compile ONNX models for VitisAI or run CPU inference."
    )
    parser.add_argument("model", type=Path, help="Path to ONNX model")
    parser.add_argument(
        "--cpu",
        action="store_true",
        help="Run CPU inference instead of VitisAI compilation",
    )
    parser.add_argument(
        "--vitisai-config",
        type=Path,
        default="vitisai_config.json",
        help="Path to vitisai_config.json (default: vitisai_config.json)",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        help="Cache directory for VitisAI (default: model stem)",
    )
    parser.add_argument(
        "--keep-cache",
        action="store_true",
        help="Keep existing cache directory (default: remove and recompile clean)",
    )
    parser.add_argument(
        "--analyze",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Run post-compile checks after a successful compile (default: on). "
        "Pass --no-analyze to skip.",
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        help="Input directory for CPU inference: its inputs.npz (or one "
        "<input_name>.npy per input) is used when it exists; otherwise random "
        "inputs are generated and saved there (default: <model_stem>_inputs/)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Output directory for CPU inference (default: <model_stem>_outputs)",
    )
    parser.add_argument(
        "--session-config",
        type=custom_ops_utils.session_config_entry,
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="ONNX Runtime session config entry for the VitisAI compile, repeatable "
        "with a different KEY each time (default: none). Pass the same entries "
        "to run.py.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point. ``argv`` defaults to ``sys.argv[1:]``.

    Returns a process exit code instead of raising, so it can be called
    in-process (tests, wrappers) as well as from ``__main__``.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        session_config = custom_ops_utils.session_config_dict(args.session_config)
    except ValueError as e:
        parser.error(f"--session-config: {e}")

    if not args.model.exists():
        print(f"Error: Model not found: {args.model}", file=sys.stderr)
        return 1

    try:
        if args.cpu:
            run_cpu_inference(
                model_path=args.model,
                input_dir=args.input_dir,
                output_dir=args.output_dir,
                vitisai_config=args.vitisai_config,
            )
        else:
            compile_vitisai(
                model_path=args.model,
                vitisai_config=args.vitisai_config,
                cache_dir=args.cache_dir,
                keep_cache=args.keep_cache,
                analyze=args.analyze,
                session_config=session_config,
            )
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback

        traceback.print_exc()
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
