# Copyright (C) 2026 Advanced Micro Devices, Inc., or its affiliates.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
"""Select opt-in source CPU schema bindings from reviewed exact-context evidence."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from cpu_schema_bindings import file_ref, select_cpu_schema_bindings


def main() -> Any:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--feedback", type=Path, required=True)
    parser.add_argument("--application-context", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--external-data-dir", type=Path)
    parser.add_argument("--assume-defined-integer-behavior", action="store_true")
    args = parser.parse_args()
    selected = select_cpu_schema_bindings(
        args.source,
        json.loads(args.plan.read_text()),
        file_ref(args.plan),
        file_ref(args.feedback),
        file_ref(args.application_context),
        args.external_data_dir,
        args.assume_defined_integer_behavior,
    )
    with args.output.open("x") as stream:
        json.dump(selected, stream, indent=2)
        stream.write("\n")
    print(
        json.dumps(
            {
                "output": str(args.output),
                "actions": selected["policy"]["cpu_schema_bindings"]["actions"],
                "coverage_certified": False,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
