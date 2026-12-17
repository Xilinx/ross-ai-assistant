#Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
#SPDX-License-Identifier: MIT
from __future__ import annotations

from pathlib import Path

from hls_common.file_util import path_exists, read_file

from .report_info_model import ReportInfo


# Same cut point as the Vitis IDE tool getHLSImplementationInfo.
_IMPL_REPORT_SPLIT_MARKER = '== Place & Route Resources'
_IMPL_REPORT_NOT_EXIST = 'Implementation report file does not exist'


def get_impl_info(solution_folder: str) -> ReportInfo:
    return ReportInfo(implementationReportContent=_get_impl_report_content(solution_folder))


def _impl_rpt_path(solution_folder: str) -> str:
    """Get the path to the implementation report file.

    Checks for both verilog and vhdl report directories and returns the first valid path.

    Args:
        solution_folder: Path to the solution folder

    Returns:
        Path to the export_impl.rpt file as a string

    Raises:
        FileNotFoundError: If neither verilog nor vhdl report directory exists
    """
    base_path = Path(solution_folder) / "impl" / "report"

    # Try verilog first, then vhdl
    for hdl_type in ["verilog", "vhdl"]:
        report_path = base_path / hdl_type / "export_impl.rpt"
        if path_exists(str(report_path)):
            return str(report_path)

    # If neither exists, return the verilog path as default
    # (the calling function will handle the non-existent file)
    return str(base_path / "verilog" / "export_impl.rpt")


def _get_impl_report_content(solution_folder: str) -> str:
    """Return export_impl.rpt cut before the detailed resources section.

    Keeps everything before '== Place & Route Resources' (results, run
    constraints, resource summary, timing summary). If the marker is absent,
    the whole report is returned.
    """
    report_path = _impl_rpt_path(solution_folder)
    if not path_exists(report_path):
        return _IMPL_REPORT_NOT_EXIST

    content = read_file(report_path)
    index = content.find(_IMPL_REPORT_SPLIT_MARKER)
    return content if index == -1 else content[:index]
