import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from cast2gif.recording import (
    AutoTerminalSize,
    FixedTerminalSize,
    TerminalOutput,
    TerminalRecording,
)


def test_child_receives_size_and_controlling_terminal() -> None:
    command = (
        "import os; "
        "assert all(os.isatty(fd) for fd in range(3)); "
        "assert os.tcgetpgrp(0) == os.getpgrp(); "
        "print(*os.get_terminal_size()); raise SystemExit(7)"
    )
    recording = TerminalRecording.record(
        [sys.executable, "-c", command], terminal_size=FixedTerminalSize(37, 6)
    )
    assert recording.return_value == 7
    assert "37 6" in "".join(e.data for e in recording.events if isinstance(e, TerminalOutput))


def test_auto_size_measures_command_output() -> None:
    script = "import os; assert os.get_terminal_size().columns > 0; print('123456')"
    recording = TerminalRecording.record(
        [sys.executable, "-c", script], terminal_size=AutoTerminalSize(height=8)
    )
    assert recording.return_value == 0
    assert recording.size.width == 6
    assert recording.size.height == 8


def test_child_signal() -> None:
    script = "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"
    recording = TerminalRecording.record([sys.executable, "-c", script])
    assert recording.return_value == -signal.SIGTERM


def test_command_required() -> None:
    with pytest.raises(ValueError, match="command"):
        TerminalRecording.record([])


def test_start_failure_preserves_existing_file(tmp_path: Path) -> None:
    target = tmp_path / "result.gif"
    target.write_bytes(b"original")
    missing = tmp_path / "missing-command"
    result = subprocess.run(
        ["cast2gif", "--force", "-o", target, "--exec", missing],
        capture_output=True,
        input=b"",
        timeout=10,
    )
    assert result.returncode != 0
    assert os.fsencode(missing) in result.stderr
    assert b"Traceback" not in result.stderr + result.stdout
    assert not result.stdout
    assert target.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize("width", [0, 65536])
def test_invalid_command_dimensions(width: int) -> None:
    with pytest.raises(ValueError, match="dimensions"):
        TerminalRecording.record(["missing"], terminal_size=FixedTerminalSize(width))
