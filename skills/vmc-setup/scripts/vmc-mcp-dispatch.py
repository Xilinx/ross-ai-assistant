#!/usr/bin/env -S uv run --script
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
import json
import os
import sys
from pathlib import Path


def fail(message: str, fix: str) -> None:
    print(f"Error: {message}", file=sys.stderr)
    print(f"Fix: {fix}", file=sys.stderr)
    raise SystemExit(2)


def home_root() -> Path:
    return Path(
        os.environ.get("VMC_AGENTIC_TOOLKIT_HOME", "~/.vmc-agentic-toolkit")
    ).expanduser()


def profiles_path(root: Path) -> Path:
    return Path(
        os.environ.get("VMC_PROFILES_PATH", str(root / "profiles.json"))
    ).expanduser()


def load_json(path: Path, label: str) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        fail(
            f"missing {label} at {path}",
            f"create {path} from the VMC toolkit profile template and update its paths",
        )
    except json.JSONDecodeError as exc:
        fail(
            f"invalid JSON in {label} at {path}: {exc}",
            f"fix the JSON syntax in {path}",
        )
    if not isinstance(data, dict):
        fail(
            f"{label} at {path} must contain a JSON object",
            f"replace {path} with a valid VMC profile config object",
        )
    return data


def validate_profile_path(profile_name: str, key: str, value: object, profile_config_path: Path) -> Path:
    if not isinstance(value, str) or not value:
        fail(
            f"profile '{profile_name}' is missing {key}",
            f"update {profile_config_path} with a valid absolute {key} path",
        )
    path = Path(value).expanduser()
    if not path.is_absolute():
        fail(
            f"profile '{profile_name}' has non-absolute {key}: {value}",
            f"use an absolute path for {key} in {profile_config_path}",
        )
    return path


# matlab-mcp-server always execs <matlab-root>/bin/matlab and passes
# -nosplash -softwareopengl -nodesktop -r "<connector init>". That binary
# has to be VMC's launcher: model_composer sources settings64.sh, puts the
# Model Composer libraries on the MATLAB path, runs xmcStart, then runs the
# connector -r script the MCP server supplied.
_MATLAB_WRAPPER = """#!/bin/bash
# Do not use nounset: Vitis settings64.sh reads unset variables such as PYTHONPATH.
set -o pipefail
if [[ -z "${VMC_SETTINGS_SH:-}" || -z "${VMC_MATLAB_ROOT:-}" ]]; then
  echo "Error: VMC matlab launcher requires VMC_SETTINGS_SH and VMC_MATLAB_ROOT" >&2
  exit 1
fi
if [[ -z "${VMC_SATK_ROOT:-}" ]]; then
  echo "Error: VMC matlab launcher requires VMC_SATK_ROOT so model_edit is on the path" >&2
  exit 1
fi
# shellcheck disable=SC1090
source "$VMC_SETTINGS_SH"
if ! command -v model_composer >/dev/null 2>&1; then
  echo "Error: model_composer is not on PATH after sourcing $VMC_SETTINGS_SH" >&2
  exit 1
fi
# model_composer runs xmcStart, then the MCP server's -r script. Prefix that
# script so SATK is on the path before matlab_mcp.initializeMCP().
satk_escaped=${VMC_SATK_ROOT//\\'/\\'\\'}
prefix="addpath('${satk_escaped}'); satk_initialize; "
args=()
while [[ $# -gt 0 ]]; do
  if [[ "$1" == "-r" && $# -ge 2 ]]; then
    args+=("-r" "${prefix}$2")
    shift 2
  elif [[ "$1" == -r* ]]; then
    args+=("-r" "${prefix}${1#-r}")
    shift
  else
    args+=("$1")
    shift
  fi
done
exec model_composer -s -matlab "$VMC_MATLAB_ROOT" "${args[@]}"
"""


def install_vmc_launcher(runtime_root: Path) -> Path:
    """Write the matlab-root the MCP server will treat as MATLAB."""
    matlab = runtime_root / "matlab-root" / "bin" / "matlab"
    matlab.parent.mkdir(parents=True, exist_ok=True)
    matlab.write_text(_MATLAB_WRAPPER, encoding="utf-8")
    matlab.chmod(0o755)
    return matlab.parent.parent


# matlab-mcp-server creates $TMPDIR/matlab-mcp-server-<10 digits>/watchdog-<10 digits>.sock
# (53 characters below TMPDIR plus a separator). A Unix socket path holds at most
# 107 characters, so a longer TMPDIR makes the server exit during startup with
# "socket path is too long", which the client only sees as "Failed to initialize
# MCP Server". CI jobs use per-job TMPDIRs under the runner work directory that
# are long enough to hit this.
_MAX_TMPDIR_LEN = 50


def ensure_short_tmpdir() -> None:
    """Point TMPDIR at a short per-user directory when the current one is too long."""
    current = os.environ.get("TMPDIR") or "/tmp"
    if len(current) <= _MAX_TMPDIR_LEN:
        return
    short = Path(f"/tmp/vmc-mcp-{os.getuid()}")
    try:
        short.mkdir(mode=0o700, exist_ok=True)
        info = short.lstat()
        if short.is_symlink() or info.st_uid != os.getuid():
            raise OSError(f"{short} is not owned by this user")
        short.chmod(0o700)
    except OSError as exc:
        fail(
            f"TMPDIR {current} is too long for matlab-mcp-server sockets and {short} is unusable: {exc}",
            "set TMPDIR to a directory whose path is 50 characters or shorter",
        )
    os.environ["TMPDIR"] = str(short)


def resolve_mcp_binary() -> Path:
    env_override = os.environ.get("MATLAB_MCP_CORE_SERVER_BIN")
    candidates = []
    if env_override:
        candidates.append(Path(env_override).expanduser())
    candidates.extend(
        [
            Path("~/.MathWorks/AgenticToolkits/v1/bin/matlab-mcp-server").expanduser(),
            # Previous SATK install roots.
            Path("~/.matlab/agentic-toolkits/bin/matlab-mcp-server").expanduser(),
            Path("~/.local/bin/matlab-mcp-server").expanduser(),
            # Legacy name.
            Path("~/.matlab/agentic-toolkits/bin/matlab-mcp-core-server").expanduser(),
            Path("~/.local/bin/matlab-mcp-core-server").expanduser(),
        ]
    )
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    fail(
        "missing MCP server binary; checked ~/.MathWorks/AgenticToolkits/v1/bin, "
        "~/.matlab/agentic-toolkits/bin, and ~/.local/bin "
        "for matlab-mcp-server and matlab-mcp-core-server",
        "install the Simulink Agentic Toolkit MCP server, or set MATLAB_MCP_CORE_SERVER_BIN to the correct binary path",
    )


def main() -> None:
    root = home_root()
    profile_config_path = profiles_path(root)
    config = load_json(profile_config_path, "profiles.json")

    profiles = config.get("profiles")
    if not isinstance(profiles, dict) or not profiles:
        fail(
            f"profiles.json at {profile_config_path} does not define any profiles",
            f"populate {profile_config_path} with at least one VMC profile",
        )

    profile_name = os.environ.get("SATK_PROFILE") or config.get("default_profile")
    if not isinstance(profile_name, str) or profile_name not in profiles:
        fail(
            f"SATK_PROFILE references unknown profile '{profile_name}'",
            f"use a valid profile name from {profile_config_path}",
        )

    profile = profiles[profile_name]
    if not isinstance(profile, dict):
        fail(
            f"profile '{profile_name}' is malformed in {profile_config_path}",
            f"replace profile '{profile_name}' with a valid object in {profile_config_path}",
        )

    matlab_root = validate_profile_path(
        profile_name, "matlab_root", profile.get("matlab_root"), profile_config_path
    )
    matlab_bin = matlab_root / "bin" / "matlab"
    if not (matlab_bin.is_file() and os.access(matlab_bin, os.X_OK)):
        fail(
            f"profile '{profile_name}' has invalid matlab_root {matlab_root}",
            f"set matlab_root in {profile_config_path} to a MATLAB installation root",
        )

    vmc_root = validate_profile_path(
        profile_name, "vmc_root", profile.get("vmc_root"), profile_config_path
    )
    model_composer = vmc_root / "bin" / "model_composer"
    if not (model_composer.is_file() and os.access(model_composer, os.X_OK)):
        fail(
            f"profile '{profile_name}' has invalid vmc_root {vmc_root}",
            f"set vmc_root in {profile_config_path} to a Vitis Model Composer install",
        )
    vmc_settings = validate_profile_path(
        profile_name, "vmc_settings_sh", profile.get("vmc_settings_sh"), profile_config_path
    )
    if not vmc_settings.is_file():
        fail(
            f"profile '{profile_name}' has invalid vmc_settings_sh {vmc_settings}",
            f"set vmc_settings_sh in {profile_config_path} to that install's settings64.sh",
        )

    satk_root = validate_profile_path(
        profile_name, "satk_root", profile.get("satk_root"), profile_config_path
    )
    tools_json = satk_root / "tools" / "tools.json"
    if not tools_json.is_file():
        fail(
            f"profile '{profile_name}' points at missing SATK tools file {tools_json}",
            f"set satk_root in {profile_config_path} to a valid simulink-agentic-toolkit clone",
        )

    mcp_binary = resolve_mcp_binary()

    # The MCP server execs <matlab-root>/bin/matlab. Point that at a wrapper
    # which sources settings64.sh and execs model_composer, so the session
    # runs xmcStart before the server's connector script. The real MATLAB
    # install stays in VMC_MATLAB_ROOT for model_composer's -matlab flag.
    os.environ["VMC_SETTINGS_SH"] = str(vmc_settings)
    os.environ["VMC_MATLAB_ROOT"] = str(matlab_root)
    os.environ["VMC_SATK_ROOT"] = str(satk_root)
    ensure_short_tmpdir()
    launch_root = install_vmc_launcher(root)
    args = [
        str(mcp_binary),
        "--matlab-session-mode=new",
        f"--matlab-root={launch_root}",
        "--matlab-display-mode=nodesktop",
        f"--extension-file={tools_json}",
    ] + sys.argv[1:]
    os.execv(str(mcp_binary), args)


if __name__ == "__main__":
    main()
