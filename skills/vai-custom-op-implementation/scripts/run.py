#!/usr/bin/env python3
# Copyright (C) 2022 - 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

"""Run compiled ONNX models on VitisAI hardware on pre-built inputs.

The inputs are read from ``inputs.npz``, or from one ``<input_name>.npy`` per
input, in the input directory.

Examples:
    # Run with inputs from <model_stem>_inputs/inputs.npz
    python run.py model_a.onnx

    # Run with a specific inputs directory and output directory
    python run.py model_a.onnx --input-dir my_inputs --output-dir output_a

    # Run model compiled in a specific cache directory
    python run.py model_b.onnx --cache-dir custom_cache --output-dir output_b
"""

import argparse
import importlib.util
import statistics
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Dict

import numpy as np
import onnxruntime as ort

# run_on_board.py stages custom_ops_utils.py next to this file, and the board
# runs `python scripts/run.py`, so that directory is sys.path[0] there.
try:
    import custom_ops_utils  # noqa: E402
except ImportError:
    sys.path.append(str(Path(__file__).resolve().parent))
    import custom_ops_utils  # noqa: E402

if importlib.util.find_spec("onnxruntime") is None:
    print(
        "Product virtual environment not found, please source the virtual environment before running this script"
    )
    sys.exit(1)


def _file_stem(tensor_name: str) -> str:
    """File stem save_outputs gives a tensor: path separators become ``_``."""
    return tensor_name.replace("/", "_").replace("\\", "_")


def load_inputs(
    input_dir: Path, input_names: Sequence[str] | None = None
) -> Dict[str, np.ndarray]:
    """Load the model inputs from *input_dir*: its inputs.npz, or else one
    .npy per input, named after the session's inputs as save_outputs names them.
    """
    input_npz = input_dir / "inputs.npz"
    if input_npz.exists():
        print(f"Loading inputs from {input_npz}")
        feeds = dict(np.load(input_npz))
    elif input_names is not None:
        feeds = {}
        missing = []
        for name in input_names:
            npy = input_dir / f"{_file_stem(name)}.npy"
            if npy.exists():
                feeds[name] = np.load(npy)
            else:
                missing.append(npy.name)
        if missing:
            raise FileNotFoundError(
                f"No inputs.npz in {input_dir}, and no .npy file for each input: "
                f"missing {', '.join(missing)}"
            )
        print(f"Loading inputs from the .npy files in {input_dir}")
    else:
        raise FileNotFoundError(f"No inputs.npz found in {input_dir}")

    for name, arr in feeds.items():
        print(f"  Input '{name}': shape={arr.shape}, dtype={arr.dtype}")
    return feeds


def _check_input_dir(input_dir: Path) -> None:
    """Fail before the (slow) session creation when no input can be loaded."""
    if not (input_dir / "inputs.npz").exists() and not any(input_dir.glob("*.npy")):
        raise FileNotFoundError(
            f"No inputs.npz and no .npy input files found in {input_dir}"
        )


def save_outputs(output_dict: Dict[str, np.ndarray], output_dir: Path) -> None:
    """Save outputs to output_dir as .npz and individual .npy files.

    Args:
        output_dict: Dict mapping output names to numpy arrays
        output_dir: Directory to save outputs
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    # Save as .npz
    np.savez(output_dir / "outputs.npz", **output_dict)
    print(f"Saved outputs.npz to {output_dir}/")

    # Save individual .npy files
    for name, arr in output_dict.items():
        filepath = output_dir / f"{_file_stem(name)}.npy"
        np.save(filepath, arr)
        print(
            f"  Output '{name}': shape={arr.shape}, dtype={arr.dtype}, "
            f"min={arr.min():.6f}, max={arr.max():.6f} -> {filepath}"
        )


def register_custom_ops_from_vitisai_config(vitisai_config: Path):
    """Register the custom ops of vitisai_config, and of the custom_ops_config.json
    next to it, with onnxruntime."""
    custom_ops_utils.register_custom_ops_from_vitisai_config(vitisai_config)


def run_vitisai(
    model_path: Path,
    input_dir: Path | None = None,
    output_dir: Path | None = None,
    cache_dir: Path | None = None,
    vitisai_config: Path = Path("vitisai_config.json"),
    num_runs: int = 1,
    session_config: dict[str, str] | None = None,
) -> dict[str, np.ndarray]:
    """Run model on VitisAI hardware.

    Args:
        model_path: Path to ONNX model
        input_dir: Directory containing inputs.npz or one .npy per input
            (default: <model_stem>_inputs/)
        output_dir: Directory to save outputs
        cache_dir: Cache directory (default: model stem)
        vitisai_config: Path to vitisai_config.json
        num_runs: Number of inference runs (for timing)
        session_config: ONNX Runtime session config entries (default: none);
            the same entries the model was compiled with

    Returns:
        Dict mapping output names to numpy arrays (from the last run)
    """
    if num_runs < 1:
        raise ValueError(f"num_runs must be >= 1, got {num_runs}")

    if cache_dir is None:
        cache_dir = Path(model_path.stem)

    if output_dir is None:
        output_dir = Path(f"{model_path.stem}_outputs")

    if input_dir is None:
        input_dir = Path(f"{model_path.stem}_inputs")

    print(f"Running {model_path.name} on VitisAI...")
    print(f"  Cache directory: {cache_dir}/")
    print(f"  Number of runs: {num_runs}")

    # Register custom ops if config exists
    if vitisai_config.exists():
        register_custom_ops_from_vitisai_config(vitisai_config)

    _check_input_dir(input_dir)

    # Create session
    options = custom_ops_utils.vitisai_session_options(session_config)
    session = ort.InferenceSession(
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

    # Load inputs from inputs.npz, or per-input .npy files named after the
    # session's inputs (no ONNX graph parsing)
    feeds = load_inputs(input_dir, [i.name for i in session.get_inputs()])

    # Run inference
    output_names = [o.name for o in session.get_outputs()]
    run_times = []
    for run_idx in range(num_runs):
        start = time.perf_counter()
        results = session.run(None, feeds)
        elapsed = time.perf_counter() - start
        run_times.append(elapsed)
        if num_runs > 1:
            print(f"  Run {run_idx + 1}/{num_runs}: {elapsed:.4f}s")

    outputs = dict(zip(output_names, results))

    print(
        "Warning: Timing statistics include CPython/Runtime/OS overhead. They are only approximations."
    )

    # Print timing statistics
    if num_runs > 1:
        print(f"\n  Timing statistics ({num_runs} runs):")
        print(f"    Total:  {sum(run_times):.4f}s")
        print(f"    Min:    {min(run_times):.4f}s")
        print(f"    Max:    {max(run_times):.4f}s")
        print(f"    Mean:   {statistics.mean(run_times):.4f}s")
        print(f"    Median: {statistics.median(run_times):.4f}s")
        if num_runs > 2:
            print(f"    Stdev:  {statistics.stdev(run_times):.4f}s")
    else:
        print(f"  Inference time: {run_times[0]:.4f}s")

    # Save outputs (from the last run)
    save_outputs(outputs, output_dir)

    print(f"Execution successful: {model_path.name}")
    return outputs


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run compiled ONNX models on VitisAI hardware."
    )
    parser.add_argument("model", type=Path, help="Path to ONNX model")
    parser.add_argument(
        "--input-dir",
        type=Path,
        help="Input directory containing inputs.npz, or one <input_name>.npy per "
        "input (default: <model_stem>_inputs/)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Output directory (default: <model_stem>_outputs/)",
    )
    parser.add_argument(
        "--cache-dir", type=Path, help="Cache directory (default: <model_stem>/)"
    )
    parser.add_argument(
        "--vitisai-config",
        type=Path,
        default="vitisai_config.json",
        help="Path to vitisai_config.json (default: vitisai_config.json)",
    )
    parser.add_argument(
        "--num-runs",
        type=int,
        default=10,
        help="Number of inference runs for timing statistics (default: 10)",
    )
    parser.add_argument(
        "--session-config",
        type=custom_ops_utils.session_config_entry,
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="ONNX Runtime session config entry, repeatable with a different KEY "
        "each time (default: none). Pass the entries the model was compiled with.",
    )

    args = parser.parse_args()
    try:
        session_config = custom_ops_utils.session_config_dict(args.session_config)
    except ValueError as e:
        parser.error(f"--session-config: {e}")

    if not args.model.exists():
        print(f"Error: Model not found: {args.model}", file=sys.stderr)
        return 1

    try:
        run_vitisai(
            model_path=args.model,
            input_dir=args.input_dir,
            output_dir=args.output_dir,
            cache_dir=args.cache_dir,
            vitisai_config=args.vitisai_config,
            num_runs=args.num_runs,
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
