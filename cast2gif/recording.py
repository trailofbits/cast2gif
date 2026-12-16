import codecs
import errno
import os
import pty
import sys
import termios
import tty
from collections.abc import Callable, Iterable, Iterator
from select import select
from time import monotonic
from typing import BinaryIO, Protocol, Self

from PIL import Image
from PIL.ImageFont import FreeTypeFont

from cast2gif.fonts import FontCollection
from cast2gif.gif import Frame, frame_delays, write_gif
from cast2gif.screen import rendered_size
from cast2gif.terminal import ANSITerminal, InfiniteWidthTerminal


class TerminalEvent:
    def __init__(self, time: float = 0.0) -> None:
        self.time: float = time


class TerminalOutput(TerminalEvent):
    def __init__(self, data: str, time: float = 0.0) -> None:
        super().__init__(time)
        self.data: str = data


class TerminalResize(TerminalEvent):
    """A recorded terminal size change in columns and rows."""

    def __init__(self, width: int, height: int, time: float) -> None:
        super().__init__(time)
        self.width = width
        self.height = height


class TerminalSize(Protocol):
    @property
    def width(self) -> int: ...

    @property
    def height(self) -> int: ...


class FixedTerminalSize:
    def __init__(self, width: int = 80, height: int = 24) -> None:
        self.width: int = width
        self.height: int = height


class InheritedTerminalSize(FixedTerminalSize):
    def __init__(self, width: int | None = None, height: int | None = None) -> None:
        self.width_was_inherited: bool = width is None
        self.height_was_inherited: bool = height is None
        if width is None or height is None:
            try:
                term_size = os.get_terminal_size()
                if width is None and term_size.columns > 0:
                    width = term_size.columns
                if height is None and term_size.lines > 0:
                    height = term_size.lines
            except OSError:
                pass
        if width is None:
            width = 80
        if height is None:
            height = 24
        super().__init__(width=width, height=height)


class AutoTerminalSize:
    def __init__(self, height: int | None = None) -> None:
        self.recording: TerminalRecording | None = None
        self._width: int = -1
        self.height_was_inherited = height is None
        self.height = InheritedTerminalSize(height=height).height

    @property
    def width(self) -> int:
        if self.recording is None:
            return InheritedTerminalSize().width
        elif self._width < 0:
            term = InfiniteWidthTerminal()
            for event in self.recording.events:
                if not isinstance(event, TerminalOutput):
                    continue
                term.write(event.data)
            self._width = max(1, term.maximum_width)
        return self._width


class TerminalRecording:
    def __init__(self, terminal_size: TerminalSize | None = None) -> None:
        self._size = self._bind_size(terminal_size or InheritedTerminalSize())
        self.return_value: int | None = None
        self.duration = 0.0
        self.idle_time_limit = 0.0
        self.events: list[TerminalEvent] = []

    @property
    def size(self) -> TerminalSize:
        return self._size

    @size.setter
    def size(self, new_size: TerminalSize) -> None:
        if new_size is self._size:
            return
        size = self._bind_size(new_size)
        if isinstance(self._size, AutoTerminalSize):
            self._size.recording = None
        self._size = size

    def _bind_size(self, new_size: TerminalSize) -> TerminalSize:
        if isinstance(new_size, AutoTerminalSize):
            if new_size.recording is not None and new_size.recording is not self:
                raise ValueError(
                    "The auto terminal size object is already assigned to a different recording"
                )
            new_size.recording = self
        return new_size

    @classmethod
    def record(
        cls,
        argv: Iterable[str],
        terminal_size: TerminalSize | None = None,
        encoding: str = "utf-8",
        ps1: str | None = None,
    ) -> Self:
        """Record a command and optionally prepend a prompt at time zero."""
        argv = list(argv)
        recorder = TerminalRecorder(
            recording=cls(terminal_size or InheritedTerminalSize()), encoding=encoding
        )
        recording = recorder.record(argv)
        if ps1 is not None:
            new_events: list[TerminalEvent] = [TerminalOutput(f"{ps1}{' '.join(argv)}\n", 0.0)]
            recording.events = new_events + recording.events
        return recording

    def _dimensions(self, event: TerminalResize | None = None) -> tuple[int, int]:
        size = self.size
        width, height = size.width, size.height
        if event is not None and isinstance(size, InheritedTerminalSize | AutoTerminalSize):
            if isinstance(size, InheritedTerminalSize) and size.width_was_inherited:
                width = event.width
            if size.height_was_inherited:
                height = event.height
        return width, height

    def _apply(self, term: ANSITerminal, event: TerminalEvent) -> None:
        if isinstance(event, TerminalOutput):
            term.write(event.data)
        elif isinstance(event, TerminalResize):
            term.resize(*self._dimensions(event))

    def screenshot(
        self,
        output_stream: BinaryIO,
        font: FreeTypeFont | FontCollection,
        event_callback: Callable[[int, int], None] = lambda *_: None,
    ) -> None:
        """Save the final screen and scrollback as a PNG, including recorded resizes."""
        width, height = self._dimensions()
        rendered_size(width, height, font)
        term = ANSITerminal(width, height, scrollback=None)
        count = len(self.events)
        for i, event in enumerate(self.events, start=1):
            if isinstance(event, TerminalResize):
                rendered_size(*self._dimensions(event), font)
            self._apply(term, event)
            event_callback(i, count)
        if not count:
            event_callback(1, 1)
        term.bell = False
        term.render(font, include_scrollback=True).save(output_stream, format="PNG")

    def render(
        self,
        output_stream: BinaryIO,
        font: FreeTypeFont | FontCollection,
        fps: float | None = None,
        idle_time_limit: float | None = None,
        loop: int = 0,
        *,
        frame_callback: Callable[[int, int], None] = lambda *_: None,
    ) -> None:
        """Stream GIF updates to a binary output, grouping bursts at the requested fps."""
        if isinstance(font, FreeTypeFont):
            font = FontCollection(font, size=round(font.size))
        idle = self.idle_time_limit if idle_time_limit is None else idle_time_limit
        delays = frame_delays(
            (event.time for event in self.events),
            fps=fps,
            idle=idle,
            duration=self.duration,
        )
        frames = self._frames(font, delays, frame_callback)
        write_gif(output_stream, frames, loop)

    def _canvas(self, font: FontCollection) -> tuple[int, int]:
        width, height = self._dimensions()
        for event in self.events:
            if isinstance(event, TerminalResize):
                columns, rows = self._dimensions(event)
                width, height = max(width, columns), max(height, rows)
        canvas = rendered_size(width, height, font)
        if max(canvas) > 65535:
            raise ValueError("GIF dimensions cannot exceed 65535 pixels. Reduce the font size.")
        return canvas

    def _frames(
        self,
        font: FontCollection,
        delays: Iterator[int],
        callback: Callable[[int, int], None],
    ) -> Iterator[Frame]:
        canvas = self._canvas(font)
        term = ANSITerminal(*self._dimensions())
        count = len(self.events)
        for index, event in enumerate(self.events, start=1):
            delay = next(delays)
            if delay > 0:
                yield from _draw_frames(term, font, canvas, delay)
            self._apply(term, event)
            callback(index, count)
        if not count:
            callback(1, 1)
        yield from _draw_frames(term, font, canvas, next(delays), final=True)


def _draw_frames(
    term: ANSITerminal,
    font: FontCollection,
    canvas: tuple[int, int],
    delay: int,
    *,
    final: bool = False,
) -> Iterator[Frame]:
    while delay:
        frame = term.render(font)
        if frame.size != canvas:
            padded = Image.new("RGB", canvas)
            padded.paste(frame)
            frame = padded
        hold = min(10, delay) if term.bell else delay
        yield frame, hold
        delay -= hold
        if term.bell:
            term.bell = False
            if final:
                delay = max(1, delay)


class TerminalRecorder[R: TerminalRecording]:
    def __init__(self, recording: R, encoding: str = "utf-8") -> None:
        self.recording: R = recording
        self.started_at = monotonic()
        self.decoder = codecs.getincrementaldecoder(encoding)()

    def spawn(self, argv: Iterable[str]) -> int:
        """Create a spawned process."""
        if not isinstance(argv, list) and not isinstance(argv, tuple):
            argv = list(argv)
        sys.audit("pty.spawn", argv)
        pid, master_fd = pty.fork()
        if pid == pty.CHILD:
            os.execlp(argv[0], *argv)

        try:
            mode = termios.tcgetattr(pty.STDIN_FILENO)
            tty.setraw(pty.STDIN_FILENO)
        except termios.error:
            mode = None
        try:
            self._relay(master_fd)
        finally:
            if mode is not None:
                termios.tcsetattr(pty.STDIN_FILENO, termios.TCSAFLUSH, mode)
            os.close(master_fd)
            _, status = os.waitpid(pid, 0)
        return status

    def _relay(self, master_fd: int) -> None:
        fds = [master_fd, pty.STDIN_FILENO]
        while True:
            ready, _, _ = select(fds, [], [])
            if master_fd in ready:
                data = self.read(master_fd)
                if not data:
                    break
                os.write(pty.STDOUT_FILENO, data)
            if pty.STDIN_FILENO in ready:
                data = os.read(pty.STDIN_FILENO, 1024)
                if not data:
                    fds.remove(pty.STDIN_FILENO)
                while data:
                    n = os.write(master_fd, data)
                    data = data[n:]

    def read(self, fd: int, num_bytes: int = 255) -> bytes:
        """Read terminal bytes and append any complete text with an elapsed timestamp."""
        try:
            data = os.read(fd, num_bytes)
        except OSError as exc:
            if exc.errno != errno.EIO:
                raise
            data = b""
        if not data:
            try:
                new_term_text = self.decoder.decode(b"", True)
            except UnicodeDecodeError:
                sys.stderr.write(
                    "Warning: reached the end of the program output while decoding UTF-8; "
                    "ignoring...\n"
                )
                new_term_text = ""
        else:
            new_term_text = self.decoder.decode(data)
        if new_term_text:
            self.recording.events.append(
                TerminalOutput(data=new_term_text, time=monotonic() - self.started_at)
            )
        return data

    def record(self, argv: Iterable[str]) -> R:
        retval = self.spawn(argv)
        self.recording.return_value = retval
        return self.recording
