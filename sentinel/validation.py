import json
import os
import subprocess
from pathlib import Path
from time import monotonic


def enabled():
    return bool(os.getenv("SENTINEL_TEST_COMMAND") and os.getenv("SENTINEL_TEST_WORKSPACE"))


def run():
    if not enabled():
        raise ValueError("Configure a trusted validation command and workspace first")
    command = json.loads(os.environ["SENTINEL_TEST_COMMAND"])
    if not isinstance(command, list) or not command or not all(isinstance(arg, str) for arg in command):
        raise ValueError("SENTINEL_TEST_COMMAND must be a JSON array of command arguments")
    executable = Path(command[0])
    if not executable.is_absolute() or (os.name == "nt" and executable.suffix.lower() != ".exe"):
        raise ValueError("Use an absolute path to the validation executable")
    workspace = Path(os.environ["SENTINEL_TEST_WORKSPACE"]).resolve(strict=True)
    started = monotonic()
    result = subprocess.run(
        [str(executable.resolve(strict=True)), *command[1:]], cwd=workspace, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120, check=False,
    )
    return dict(method="trusted local command", exit_code=result.returncode,
                duration_seconds=round(monotonic() - started, 2))
