#!/usr/bin/env python3
# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

"""
Run a pre-compiled model on a Linux or Windows board, or on this machine.

With --boardhost the project is copied to the board, run over SSH and copied
back; without it the project runs in place here.

SSH transport uses the `fabric` (paramiko) library:
    pip install fabric
"""

import argparse
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
import textwrap
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath

# run_on_board.py already put this directory on sys.path when it imports us.
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))
import ssh_utils  # noqa: E402
from ssh_utils import BoardSSHHost  # noqa: E402

# What the board runs, relative to the project, unless the caller names a script.
DEFAULT_SCRIPT = PurePosixPath("scripts/run.py")

# These are the only debug knobs the board run relies on.
BOARD_ENV = {
    "DEBUG_VAIML_PARTITION": "1",
    "FXML_LOG_LEVEL": "1",
    "FLEXML_PRINT_VITISTOOLS_OUTPUT": "1",
}


def make_backend(board_host: BoardSSHHost | None):
    """A backend to run commands on board_host, or on this machine without one."""
    if board_host is None:
        return ssh_utils.LocalBackend()
    h = board_host
    return ssh_utils.make_backend(h.host, h.user, h.port, h.password, h.timeout, h.key)


class Shell:
    """Helpers for OS, shell-specific tasks."""

    # The path flavour and exec-script name the subclass's board works in.
    path = PurePath
    exec_script = ""

    def __init__(self, backend=None):
        self.backend = backend

    # -- shell-specific hooks: each subclass implements these for its board --

    @staticmethod
    def quote(value) -> str:
        raise NotImplementedError

    @staticmethod
    def sftp_path(path) -> str:
        raise NotImplementedError

    def default_board_dir(self) -> PurePath:
        """Where the project is copied when --board-dir is not given."""
        raise NotImplementedError

    def exec_script_text(
        self, dst_dir, pre_run_cmd: str, run_args, script=DEFAULT_SCRIPT
    ) -> str:
        """The board's exec script: cd into dst_dir, run pre_run_cmd, then
        `python <script> <run_args>` (script relative to the project)."""
        raise NotImplementedError

    def remove_cmd(self, path) -> str:
        raise NotImplementedError

    def reset_dir_cmd(self, d, tgz) -> str:
        raise NotImplementedError

    def run_cmd(self, d) -> str:
        raise NotImplementedError

    def cleanup_cmd(self, d, tgz) -> str:
        raise NotImplementedError

    def activate_cmd(self, venv) -> str:
        """Shell snippet that activates the product venv at ``venv`` on the board."""
        raise NotImplementedError

    # -- backend-driven steps: identical for every shell --

    def reset_dir(self, d, tgz) -> None:
        """Empty d on the board and drop a leftover archive."""
        self.backend.run(self.reset_dir_cmd(d, tgz), quiet=True)

    def put(self, local: Path, remote) -> None:
        self.backend.put(local, self.sftp_path(remote))

    def get(self, remote, local: Path) -> None:
        self.backend.get(self.sftp_path(remote), local)

    # GNU tar and Windows' tar.exe take the same flags.
    def pack(self, tgz, d) -> None:
        """Archive d into tgz on the board."""
        q_tgz, q_d = self.quote(tgz), self.quote(d)
        self.backend.run(f"tar -czf {q_tgz} -C {q_d} .", quiet=True)

    def unpack(self, tgz, d) -> None:
        """Extract tgz into d on the board, then delete tgz."""
        q_tgz, q_d = self.quote(tgz), self.quote(d)
        cmd = f"tar -xzf {q_tgz} -C {q_d} && {self.remove_cmd(tgz)}"
        self.backend.run(cmd, quiet=True)

    def run(self, d) -> int:
        """Run the staged exec script in d on the board; its exit code."""
        return self.backend.run(self.run_cmd(d), check=False)

    def cleanup(self, d, tgz) -> None:
        """Delete d and tgz from the board."""
        self.backend.run(self.cleanup_cmd(d, tgz), quiet=True)


class BourneShell(Shell):
    """Runs the board-side steps on a Linux board (bash) over a backend."""

    path = PurePosixPath
    exec_script = "board_exec_cmd.sh"

    @staticmethod
    def quote(value) -> str:
        return shlex.quote(str(value))

    @staticmethod
    def sftp_path(path) -> str:
        return path.as_posix()

    def default_board_dir(self) -> PurePath:
        return PurePosixPath("/tmp")

    def exec_script_text(
        self, dst_dir, pre_run_cmd: str, run_args, script=DEFAULT_SCRIPT
    ) -> str:
        exports = "\n".join(f"export {k}={v}" for k, v in BOARD_ENV.items())
        args = " ".join(self.quote(a) for a in run_args)
        return (
            f"set -e\n\n{exports}\n\ncd {dst_dir}\n{pre_run_cmd}\n"
            f"python {self.quote(self.path(script))} {args}\n"
        )

    def remove_cmd(self, path) -> str:
        return f"rm -f {self.quote(path)}"

    def reset_dir_cmd(self, d, tgz) -> str:
        d, tgz = self.quote(d), self.quote(tgz)
        return f"rm -rf {d} {tgz} && mkdir -p {d}"

    def run_cmd(self, d) -> str:
        return f"cd {self.quote(d)} && bash scripts/{self.exec_script}"

    def cleanup_cmd(self, d, tgz) -> str:
        return f"rm -rf {self.quote(tgz)} {self.quote(d)}"

    def activate_cmd(self, venv) -> str:
        return f"source {self.path(venv)}/bin/activate"


class WindowsShell(Shell):
    """Runs the board-side steps on a Windows board (cmd, the built-in tar.exe)."""

    path = PureWindowsPath
    exec_script = "board_exec_cmd.bat"

    @staticmethod
    def quote(value) -> str:
        return subprocess.list2cmdline([str(value)])

    @staticmethod
    def sftp_path(path) -> str:
        # Windows OpenSSH's sftp server takes drive paths as /C:/...
        return f"/{path.as_posix()}"

    def default_board_dir(self) -> PurePath:
        """The board user's profile: there is no fixed, writable temp path."""
        profile = self.backend.run_capture("echo %USERPROFILE%").strip()
        return PureWindowsPath(profile)

    def exec_script_text(
        self, dst_dir, pre_run_cmd: str, run_args, script=DEFAULT_SCRIPT
    ) -> str:
        env = "\n".join(f"set {k}={v}" for k, v in BOARD_ENV.items())
        # Stop at the first failing pre-run line, like bash's set -e.
        pre_run = "\n".join(
            f"{line} || exit /b 1" for line in pre_run_cmd.splitlines() if line.strip()
        )
        args = subprocess.list2cmdline(list(run_args))
        return (
            f"@echo off\n{env}\ncd /d {self.quote(dst_dir)} || exit /b 1\n"
            f"{pre_run}\npython {self.quote(self.path(script))} {args}\n"
            "exit /b %errorlevel%\n"
        )

    def remove_cmd(self, path) -> str:
        return f"del /q {self.quote(path)}"

    def reset_dir_cmd(self, d, tgz) -> str:
        d, tgz = self.quote(d), self.quote(tgz)
        return (
            f"(if exist {d} rmdir /s /q {d}) & (if exist {tgz} del /q {tgz}) "
            f"& mkdir {d}"
        )

    def run_cmd(self, d) -> str:
        return f"cd /d {self.quote(d)} && scripts\\{self.exec_script}"

    def cleanup_cmd(self, d, tgz) -> str:
        return f"rmdir /s /q {self.quote(d)} & del /q {self.quote(tgz)}"

    def activate_cmd(self, venv) -> str:
        return f"call {self.path(venv) / 'Scripts' / 'activate.bat'}"


def stage_scripts(
    src_dir: Path,
    dst_dir: PurePath,
    run_args: list,
    pre_run_cmd: str = "",
    remote_shell: Shell = BourneShell(),
    script: PurePath = DEFAULT_SCRIPT,
) -> Path:
    """Copy the scripts into <project>/scripts and write the board exec script,
    which runs script (relative to the project) with run_args."""
    script_dir = Path(__file__).parent.absolute()
    local_scripts_dir = (src_dir / "scripts").absolute()
    # Do not copy the scripts dir into itself.
    if local_scripts_dir != script_dir:
        shutil.copytree(
            script_dir,
            local_scripts_dir,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    exec_path = local_scripts_dir / remote_shell.exec_script
    exec_path.write_text(
        remote_shell.exec_script_text(dst_dir, pre_run_cmd, run_args, script)
    )
    os.chmod(exec_path, 0o755)
    return local_scripts_dir


def pack_dir(src_dir: Path, tgz_path: Path, exclude=()) -> dict[str, tuple[int, int]]:
    """Archive src_dir into tgz_path; return {file: (mtime, size)} it holds."""
    exclude = set(exclude)
    shipped = {}
    with tarfile.open(tgz_path, "w:gz") as tar:
        for item in sorted(src_dir.iterdir()):
            if item.name in exclude:
                continue
            tar.add(item, arcname=item.name)
        for member in tar.getmembers():
            if member.isfile():
                shipped[member.name] = (int(member.mtime), member.size)
    return shipped


def unpack_dir(tgz_path: Path, dest_dir: Path, unchanged=None):
    """Extract tgz_path into dest_dir, skipping files still as in unchanged."""
    unchanged = unchanged or {}
    with tarfile.open(tgz_path, "r:gz") as tar:
        # Untouched by the board: keep the local copy (e.g. a live log).
        members = [
            m
            for m in tar.getmembers()
            if unchanged.get(m.name.removeprefix("./")) != (int(m.mtime), m.size)
        ]
        # filter="data" (py3.12+) strips unsafe members.
        try:
            tar.extractall(dest_dir, members=members, filter="data")
        except TypeError:
            tar.extractall(dest_dir, members=members)


def copy_src_to_dst(
    remote_shell: Shell,
    src_dir: Path,
    dst_dir: PurePath,
    xfer_dir: Path,
    remote_tgz: PurePath,
) -> dict[str, tuple[int, int]]:
    """Ship src_dir into dst_dir on the board; return what was shipped."""
    print("Copying project to board...")
    xfer_dir.mkdir(parents=True, exist_ok=True)
    src_tgz = xfer_dir / "project.tgz"
    remote_shell.reset_dir(dst_dir, remote_tgz)
    shipped = pack_dir(src_dir, src_tgz, exclude={xfer_dir.name})
    remote_shell.put(src_tgz, remote_tgz)
    remote_shell.unpack(remote_tgz, dst_dir)
    return shipped


def copy_dst_to_src(
    remote_shell: Shell,
    dst_dir: PurePath,
    src_dir: Path,
    xfer_dir: Path,
    remote_tgz: PurePath,
    shipped: dict[str, tuple[int, int]],
) -> None:
    """Bring back what the run changed in dst_dir, then remove it from the board."""
    print("Copying results back to host...")
    remote_shell.pack(remote_tgz, dst_dir)
    result_tgz = xfer_dir / "result.tgz"
    remote_shell.get(remote_tgz, result_tgz)
    remote_shell.cleanup(dst_dir, remote_tgz)
    unpack_dir(result_tgz, src_dir, unchanged=shipped)


def run_on_board(
    board_host: BoardSSHHost | None,
    *,
    src_dir: Path,
    dst_dir: PurePath,
    run_args=None,
    pre_run_cmd="",
    keep_archives=False,
    windows=False,
    make_backend=make_backend,
    script: PurePath = DEFAULT_SCRIPT,
):
    """Run the project from src_dir in dst_dir on the board; the run's exit code.

    The board runs `python <script> <run_args>` in dst_dir, script relative to
    the project (default scripts/run.py). The project is copied there and back
    unless dst_dir is src_dir (in place). Without a board_host the run is
    local; with windows, dst_dir is Windows'.
    """
    # Line-buffered, so our prints interleave with the commands' own output.
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except AttributeError:
        pass

    src_dir = Path(src_dir).resolve()

    # Without a board host, run here, where the project already is.
    is_local = board_host is None
    copy = dst_dir != src_dir
    if is_local and copy:
        raise ValueError(f"A local run uses {src_dir} in place, not {dst_dir}")
    remote_tgz = dst_dir.parent / f"{dst_dir.name}.xfer.tgz"

    if is_local:
        print("Target board: local machine (no SSH)")
    else:
        print(f"Target board: {board_host}")
    print(f"Board directory: {dst_dir}")
    if not copy and not is_local:
        print("Shared mount: running in place, no archive transfer")

    backend = make_backend(board_host)
    remote_shell = (WindowsShell if windows else BourneShell)(backend)
    stage_scripts(
        src_dir, dst_dir, list(run_args or []), pre_run_cmd, remote_shell, script
    )

    xfer_dir = src_dir / "xfer"
    shipped = {}
    try:
        if copy:
            shipped = copy_src_to_dst(
                remote_shell, src_dir, dst_dir, xfer_dir, remote_tgz
            )

        print("Running on board:")
        rc_run = remote_shell.run(dst_dir)
        print(f"\n[board run exit code: {rc_run}]")

        if copy:
            copy_dst_to_src(
                remote_shell, dst_dir, src_dir, xfer_dir, remote_tgz, shipped
            )
        else:
            print("Shared mount: results are already in the project directory")

        return rc_run
    finally:
        backend.close()
        if not keep_archives:
            shutil.rmtree(xfer_dir, ignore_errors=True)


def parse_args(script_args):
    parser = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
        description=textwrap.dedent(__doc__ or "").strip(),
    )
    parser.add_argument(
        "-p", "--project-path", default=os.getcwd(), help="Path to project directory"
    )
    parser.add_argument(
        "--board-dir",
        default=None,
        help="Directory on the board under which the project is copied and run "
        "(default: /tmp, or the board user's profile with --windows)",
    )
    parser.add_argument(
        "--board-mount",
        default=os.environ.get("BOARD_MOUNT"),
        help="Path at which the project directory is already visible on the "
        "board. Skips the archive transfer and the result fetch entirely and "
        "runs in place; --board-dir is then unused",
    )
    parser.add_argument(
        "--boardhost",
        default=os.environ.get("BOARDHOST"),
        help="Hostname of the board to use (defaults to the BOARDHOST env var; "
        "if empty, the model runs locally instead of over SSH)",
    )
    parser.add_argument(
        "--board-user",
        default=os.environ.get("BOARD_USER", "amd-edf"),
        help="User to log in to the board as",
    )
    parser.add_argument(
        "--board-password",
        default=os.environ.get("BOARD_PASSWORD"),
        help="Password for the board (if unset, key/agent auth is used)",
    )
    parser.add_argument(
        "--board-key",
        type=Path,
        default=os.environ.get("BOARD_KEY"),
        help="Path to a private key file for board login (used instead of a password)",
    )
    parser.add_argument(
        "--ssh-port", type=int, default=22, help="SSH port on the board"
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="TCP connect timeout (seconds)",
    )
    parser.add_argument(
        "--keep-archives",
        action="store_true",
        help="Keep the transfer archives in the xfer/ subdirectory instead of deleting them",
    )
    parser.add_argument(
        "--windows",
        action="store_true",
        help="The board runs Windows (cmd): --board-dir is a Windows path",
    )
    parser.add_argument(
        "-t",
        "--venv",
        type=Path,
        default=os.environ.get("BOARD_VENV"),
        help="Path to the product venv on the board. When --pre-run-cmd is not "
        "given, the pre-run step defaults to sourcing this venv's activate script",
    )
    parser.add_argument(
        "--pre-run-cmd",
        default="",
        help="Shell snippet to run on the board just before the model "
        "(e.g. sourcing a virtual environment). Mutually exclusive with -t/--venv",
    )

    args = parser.parse_args(script_args)
    if args.venv and args.pre_run_cmd:
        parser.error(
            "argument -t/--venv: not allowed with --pre-run-cmd "
            "(both set the pre-run step)"
        )
    return args


def main():
    # Split args at -- to separate script args from run.py args.
    if "--" in sys.argv:
        idx = sys.argv.index("--")
        script_args = sys.argv[1:idx]
        run_args = sys.argv[idx + 1 :]
    else:
        script_args = sys.argv[1:]
        run_args = []

    args = parse_args(script_args)

    # The CLI gets strings: give board paths the board's flavour.
    remote_shell_cls = WindowsShell if args.windows else BourneShell
    # Without an explicit pre-run snippet, -t/--venv makes the pre-run step
    # source the venv's activate script (or its Windows equivalent).
    pre_run_cmd = args.pre_run_cmd
    if not pre_run_cmd and args.venv:
        pre_run_cmd = remote_shell_cls().activate_cmd(args.venv)
    src_dir = Path(args.project_path).resolve()
    board_host = None
    if args.boardhost:
        board_host = BoardSSHHost(
            args.boardhost,
            args.ssh_port,
            args.board_user,
            args.board_password,
            args.board_key,
            args.timeout,
        )
    if not board_host:
        dst_dir = src_dir
    elif args.board_mount:
        dst_dir = remote_shell_cls.path(args.board_mount)
    else:
        board_dir = remote_shell_cls.path(args.board_dir) if args.board_dir else None
        if board_dir is None:
            backend = make_backend(board_host)
            try:
                board_dir = remote_shell_cls(backend).default_board_dir()
            finally:
                backend.close()
        dst_dir = board_dir / src_dir.name

    rc = run_on_board(
        board_host,
        src_dir=src_dir,
        dst_dir=dst_dir,
        run_args=run_args,
        pre_run_cmd=pre_run_cmd,
        keep_archives=args.keep_archives,
        windows=args.windows,
    )
    if rc:
        raise SystemExit(rc)


if __name__ == "__main__":
    main()
