import errno
import os
import time

import pytest

from cast2gif.recording import TerminalOutput, TerminalRecorder, TerminalRecording


def test_recording_uses_elapsed_seconds() -> None:
    start = time.monotonic()
    recording = TerminalRecording()
    recorder = TerminalRecorder(recording)
    read_fd, write_fd = os.pipe()
    try:
        os.write(write_fd, b"recorded output")
        recorder.read(read_fd)
    finally:
        os.close(write_fd)
        os.close(read_fd)
    assert 0 <= recording.events[0].time <= time.monotonic() - start


def test_decode_split_and_invalid_sequences() -> None:
    recording = TerminalRecording()
    recorder = TerminalRecorder(recording)
    reader, writer = os.pipe()
    try:
        with os.fdopen(writer, "wb") as stream:
            stream.write(b"x\xe2\x82\xac\xff\xe2")
        while recorder.read(reader, num_bytes=1):
            pass
        assert os.read(reader, 1) == b""
    finally:
        os.close(reader)
    assert "".join(e.data for e in recording.events if isinstance(e, TerminalOutput)) == "x€��"


def test_terminal_read_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_io_error(fd: int, size: int) -> bytes:
        raise OSError(errno.EIO, "PTY slave closed")

    recorder = TerminalRecorder(TerminalRecording())
    with pytest.raises(OSError) as failure:
        recorder.read(-1)
    assert failure.value.errno == errno.EBADF
    monkeypatch.setattr(os, "read", raise_io_error)
    assert recorder.read(42) == b""
