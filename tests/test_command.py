import os
import pty
import signal
import subprocess
import sys
import termios
from io import BytesIO
from pathlib import Path
from select import select

import pytest
from PIL import Image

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


@pytest.mark.parametrize(("flag", "expected"), [([], "GIF"), (["--screenshot"], "PNG")])
def test_command_image_stdout(flag: list[str], expected: str) -> None:
    script = "import os; os.write(1, b'hello'); os.write(2, b'warning')"
    result = subprocess.run(
        ["cast2gif", *flag, "-o", "-", "--exec", sys.executable, "-c", script],
        input=b"",
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith(b"GIF" if expected == "GIF" else b"\x89PNG")
    with Image.open(BytesIO(result.stdout)) as image:
        image.load()
        assert image.format == expected
    assert not result.stderr


@pytest.mark.parametrize("data", [b"", b"tail", b"first\nsecond\n"])
def test_piped_input_reaches_eof(tmp_path: Path, data: bytes) -> None:
    script = "import sys; print('read:', repr(sys.stdin.buffer.read()))"
    result = subprocess.run(
        ["cast2gif", "-o", tmp_path / "out.gif", "--exec", sys.executable, "-c", script],
        input=data,
        capture_output=True,
        timeout=5,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == b"read: " + repr(data).encode()
    assert not result.stderr


def test_duplex_stream() -> None:
    line = b"through the terminal\n"
    data = line * 1024
    command = f"import sys; print('A'*60000); assert sys.stdin.buffer.read() == {line!r}*1024"
    script = (
        "import sys; from cast2gif.recording import TerminalRecording; "
        f"recording = TerminalRecording.record([sys.executable, '-c', {command!r}]); "
        "sys.exit(recording.return_value)"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], input=data, capture_output=True, timeout=10
    )
    assert result.returncode == 0, result.stdout[-200:]
    assert result.stdout.count(b"A") == 60000


def test_tty_restoration(tmp_path: Path) -> None:
    master, slave = pty.openpty()
    try:
        mode = termios.tcgetattr(slave)
        script = "import termios; assert termios.tcgetattr(0)[3] & termios.ECHO; print('output')"
        result = subprocess.run(
            ["cast2gif", "--exec", sys.executable, "-c", script],
            stdin=slave,
            capture_output=True,
            cwd=tmp_path,
            timeout=10,
        )
        assert result.returncode == 0
        assert b"output" in result.stdout
        assert termios.tcgetattr(slave) == mode
    finally:
        os.close(master)
        os.close(slave)


@pytest.mark.parametrize(
    ("flags", "expected", "warning"),
    [
        ([], 7, True),
        (["--quiet"], 7, False),
        (["--ignore-nonzero-exits"], 0, True),
        (["--quiet", "--ignore-nonzero-exits"], 0, False),
    ],
)
@pytest.mark.parametrize("entry", [["cast2gif"], [sys.executable, "-m", "cast2gif"]])
def test_exit_policy(flags: list[str], expected: int, warning: bool, entry: list[str]) -> None:
    command = [sys.executable, "-c", "print('child output'); raise SystemExit(7)"]
    result = subprocess.run(
        [*entry, *flags, "-o", "-", "--exec", *command],
        input=b"",
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == expected, result.stderr
    assert (b"status 7" in result.stderr) == warning
    assert warning or not result.stderr
    with Image.open(BytesIO(result.stdout)) as image:
        image.load()
        assert image.format == "GIF"


@pytest.mark.parametrize(("flags", "name"), [([], "cast2gif.gif"), (["-sc"], "cast2gif.png")])
def test_save_on_signal(tmp_path: Path, flags: list[str], name: str) -> None:
    script = "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"
    result = subprocess.run(
        ["cast2gif", *flags, "-c", sys.executable, "-c", script],
        input=b"",
        capture_output=True,
        cwd=tmp_path,
        timeout=10,
    )
    assert result.returncode == 128 + signal.SIGTERM
    assert f"signal {signal.SIGTERM.value}".encode() in result.stderr
    with Image.open(tmp_path / name) as image:
        image.verify()


def test_ignore_exits_does_not_hide_startup_errors(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist"
    result = subprocess.run(
        ["cast2gif", "--ignore-nonzero-exits", "--exec", missing],
        cwd=tmp_path,
        input=b"",
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 1
    assert os.fsencode(missing) in result.stderr
    assert not list(tmp_path.iterdir())


def test_cast_exit_event_does_not_set_command_status() -> None:
    data = b'{"version":3,"term":{"cols":8,"rows":2}}\n[0,"x","7"]'
    result = subprocess.run(["cast2gif", "-"], input=data, capture_output=True, timeout=10)
    assert result.returncode == 0
    assert not result.stderr


def test_ignore_exits_requires_command() -> None:
    result = subprocess.run(
        ["cast2gif", "--ignore-nonzero-exits", "-"], input=b"", capture_output=True, timeout=10
    )
    assert result.returncode == 2
    assert b"--exec" in result.stderr


def test_ignore_exits_does_not_hide_conversion_failure(tmp_path: Path) -> None:
    result = subprocess.run(
        [
            "cast2gif",
            "--width",
            "15000",
            "--ignore-nonzero-exits",
            "--exec",
            sys.executable,
            "-c",
            "raise SystemExit(7)",
        ],
        input=b"",
        capture_output=True,
        timeout=10,
        cwd=tmp_path,
    )
    assert result.returncode == 1
    assert b"GIF dimensions" in result.stderr
    assert not list(tmp_path.iterdir())


def test_interrupt_restores_tty_and_removes_staged_file(tmp_path: Path) -> None:
    master, slave = pty.openpty()
    try:
        original = termios.tcgetattr(slave)
        command = "import time; print('ready',flush=True); time.sleep(10)"
        with subprocess.Popen(
            ["cast2gif", "--exec", sys.executable, "-c", command],
            stdin=slave,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=tmp_path,
        ) as child:
            assert child.stdout is not None
            assert select([child.stdout], [], [], 5)[0]
            assert child.stdout.readline().strip() == b"ready"
            child.send_signal(signal.SIGINT)
            _, error = child.communicate(timeout=5)
            assert child.returncode == 130
            assert b"Traceback" not in error
        assert not list(tmp_path.iterdir())
        assert termios.tcgetattr(slave) == original
    finally:
        os.close(master)
        os.close(slave)


def test_prompt_and_auto_size() -> None:
    command = ["--auto-size", "--screenshot", "-o", "-", "-c", "echo", "abc"]
    widths = []
    for options in (["--hide-prompt"], ["--ps1", "$ "], ["--ps1", "longer prompt "]):
        result = subprocess.run(
            ["cast2gif", *options, *command],
            input=b"",
            capture_output=True,
            timeout=10,
            check=True,
        )
        with Image.open(BytesIO(result.stdout)) as image:
            widths.append(image.width)
    assert widths[0] < widths[1] < widths[2]
