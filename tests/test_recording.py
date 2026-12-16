import os
import time

from cast2gif.recording import TerminalRecorder, TerminalRecording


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
