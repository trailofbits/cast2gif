"""Start command recordings in a dedicated controlling terminal."""

import errno
import os
import pty
import signal
import sys
import termios
import tty
from collections.abc import Callable, Generator
from contextlib import contextmanager, suppress
from select import select
from typing import Never


def _exec(argv: list[str], size: tuple[int, int], error_fd: int, interactive: bool) -> Never:
    try:
        termios.tcsetwinsize(pty.STDIN_FILENO, size)
        if not interactive:
            mode = termios.tcgetattr(pty.STDIN_FILENO)
            mode[3] &= ~termios.ECHO
            termios.tcsetattr(pty.STDIN_FILENO, termios.TCSANOW, mode)
        os.execvp(argv[0], argv)
    except BaseException as exc:
        message = str(exc) or type(exc).__name__
        os.write(error_fd, message.encode("utf-8", errors="replace")[:512])
    finally:
        # A failed exec must never unwind the parent's file and terminal cleanup.
        os._exit(127)


@contextmanager
def _raw_stdin() -> Generator[None]:
    if not os.isatty(pty.STDIN_FILENO):
        yield
        return
    mode = tty.setraw(pty.STDIN_FILENO, termios.TCSANOW)
    try:
        yield
    finally:
        termios.tcsetattr(pty.STDIN_FILENO, termios.TCSAFLUSH, mode)


def run_pty(argv: list[str], size: tuple[int, int], relay: Callable[[int], None]) -> int:
    """Run a command at the given (rows, columns) and return its decoded exit status.

    Raises:
        ValueError: The command or dimensions are invalid.
        OSError: The child could not start or the terminal relay failed.
    """
    if not argv or not argv[0]:
        raise ValueError("Provide a command to record.")
    if min(size) < 1 or max(size) > 65535:
        raise ValueError("Command terminal dimensions must be between 1 and 65535.")
    sys.audit("pty.spawn", argv)
    interactive = os.isatty(pty.STDIN_FILENO)
    reader, writer = os.pipe()
    with os.fdopen(reader, "rb") as startup, os.fdopen(writer, "wb") as errors:
        pid, master = pty.fork()
        if pid == pty.CHILD:
            _exec(argv, size, writer, interactive)
        errors.close()
        try:
            # The write end closes automatically on a successful exec.
            if message := startup.read():
                raise OSError(f"Cannot run {argv[0]!r}: {message.decode(errors='replace')}")
            with _raw_stdin():
                relay(master)
        except BaseException:
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
            raise
        finally:
            os.close(master)
            _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status)


def _send_input(master: int, data: bytes) -> bytes:
    try:
        return data[os.write(master, data) :]
    except BlockingIOError:
        return data
    except OSError as exc:
        if exc.errno != errno.EIO:
            raise
        # Linux reports EIO when the slave closes. Drain any remaining output.
        return b""


def _input_chunk() -> tuple[bytes, bool]:
    data = os.read(pty.STDIN_FILENO, 1024)
    if data:
        return data, True
    # In canonical mode the first EOF flushes a partial line and the second ends input.
    return b"\x04\x04", False


def _echo_output(data: bytes) -> None:
    while data:
        data = data[os.write(pty.STDOUT_FILENO, data) :]


def relay_pty(master: int, read: Callable[[int], bytes], *, echo: bool) -> None:
    """Forward input while draining child output without blocking on a full PTY."""
    os.set_blocking(master, False)
    pending = b""
    input_open = True
    while True:
        readers = [master]
        if input_open and not pending:
            readers.append(pty.STDIN_FILENO)
        readable, writable, _ = select(readers, [master] if pending else [], [])
        if master in readable:
            data = read(master)
            if not data:
                return
            if echo:
                _echo_output(data)
        if pty.STDIN_FILENO in readable:
            pending, input_open = _input_chunk()
        if master in writable:
            pending = _send_input(master, pending)
