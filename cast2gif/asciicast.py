import json
import math
import re
from collections.abc import Iterable
from copy import copy
from io import BytesIO, StringIO
from typing import Any, Self

from cast2gif.recording import (
    AutoTerminalSize,
    InheritedTerminalSize,
    TerminalOutput,
    TerminalRecording,
    TerminalResize,
    TerminalSize,
)
from cast2gif.screen import RGB, TerminalTheme


def _lines(source: bytes | str | Iterable[str | bytes]) -> Iterable[str | bytes]:
    if isinstance(source, bytes):
        return BytesIO(source)
    if isinstance(source, str):
        return StringIO(source)
    return source


def _seconds(value: object, field: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, float | int)
        or value < 0
        or not math.isfinite(value)
    ):
        raise ValueError(f"{field} must be a finite, nonnegative number")
    return float(value)


def _dimension(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{field} must be a positive integer")
    return value


def _dimensions(header: dict[str, Any]) -> tuple[int, int]:
    version = header.get("version")
    if isinstance(version, int) and version == 2:
        return _dimension(header.get("width"), "width"), _dimension(header.get("height"), "height")
    if isinstance(version, int) and version == 3:
        term = header.get("term")
        if not isinstance(term, dict):
            raise ValueError("expected a term object in the v3 header")
        return _dimension(term.get("cols"), "term.cols"), _dimension(term.get("rows"), "term.rows")
    raise ValueError("expected asciicast version 2 or 3")


def _color(value: object, field: str) -> RGB:
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
        raise ValueError(f"{field} must be a #rrggbb color")
    red, green, blue = bytes.fromhex(value[1:])
    return red, green, blue


def _theme(header: dict[str, Any]) -> TerminalTheme | None:
    source, field = (header, "theme") if header["version"] == 2 else (header["term"], "term.theme")
    if "theme" not in source:
        return None
    theme = source["theme"]
    if not isinstance(theme, dict):
        raise ValueError(f"{field} must be an object")
    foreground = _color(theme.get("fg"), f"{field}.fg")
    background = _color(theme.get("bg"), f"{field}.bg")
    palette = theme.get("palette")
    entries = palette.split(":", 16) if isinstance(palette, str) else []
    if len(entries) not in (8, 16):
        raise ValueError(f"{field}.palette must contain 8 or 16 colon-separated colors")
    colors = tuple(_color(value, f"{field}.palette[{i}]") for i, value in enumerate(entries))
    return TerminalTheme(foreground, background, colors * 2 if len(colors) == 8 else colors)


def _resize(data: str, elapsed: float) -> TerminalResize:
    if not re.fullmatch(r"[0-9]+x[0-9]+", data):
        raise ValueError("expected terminal resize in COLSxROWS format")
    width, height = map(int, data.split("x"))
    return TerminalResize(_dimension(width, "columns"), _dimension(height, "rows"), elapsed)


class AsciiCast(TerminalRecording):
    """An asciicast recording with elapsed timestamps and its original header."""

    def __init__(self, terminal_size: TerminalSize | None = None) -> None:
        super().__init__(terminal_size or AutoTerminalSize())
        self.metadata: dict[str, Any] = {}

    def _header(self, header: object) -> None:
        if not isinstance(header, dict):
            raise ValueError("expected an asciicast header object")
        width, height = _dimensions(header)
        if isinstance(self.size, InheritedTerminalSize) and self.size.width_was_inherited:
            self.size.width = width
        if isinstance(self.size, InheritedTerminalSize | AutoTerminalSize):
            if self.size.height_was_inherited:
                self.size.height = height
        self.metadata = header
        self.theme = _theme(header)
        self.idle_time_limit = _seconds(header.get("idle_time_limit", 0), "idle_time_limit")
        if header["version"] == 2:
            self.duration = _seconds(header.get("duration", 0), "duration")

    def _event(self, event: object, previous: float) -> float:
        if not isinstance(event, list) or len(event) != 3:
            raise ValueError("expected a [time, code, data] event")
        time, code, data = event
        elapsed = _seconds(time, "event time")
        if self.metadata["version"] == 3:
            elapsed = _seconds(elapsed + previous, "elapsed time")
        if elapsed < previous:
            raise ValueError("event timestamps must be nondecreasing")
        if not isinstance(code, str):
            raise ValueError("expected a string event code")
        self._record_event(elapsed, code, data)
        return elapsed

    def _record_event(self, elapsed: float, code: str, data: object) -> None:
        if code == "x" and self.metadata["version"] != 3:
            return
        if code not in ("o", "r", "x", "i", "m"):
            return
        if not isinstance(data, str):
            raise ValueError(f"expected a string for event {code}")
        if code == "o":
            data.encode("utf-8")
            self.events.append(TerminalOutput(data, elapsed))
        elif code == "r":
            self.events.append(_resize(data, elapsed))
        elif code == "x":
            if not re.fullmatch(r"[0-9]+", data):
                raise ValueError("expected a numeric exit status")
            self.return_value = int(data)

    @classmethod
    def load(
        cls,
        cast: bytes | str | Iterable[str | bytes],
        terminal_size: TerminalSize | None = None,
    ) -> Self:
        """Read v2 timestamps or accumulate v3 intervals, including nonvisual events.

        Raises:
            ValueError: A header or event is invalid. The message includes the line number.
        """
        size = terminal_size or InheritedTerminalSize()
        recording = cls(terminal_size=copy(size))
        elapsed = 0.0
        for number, raw in enumerate(_lines(cast), start=1):
            try:
                line = raw.decode("utf-8") if isinstance(raw, bytes) else raw
                if number == 1:
                    recording._header(json.loads(line))
                elif recording.metadata["version"] == 3 and line.startswith("#"):
                    continue
                else:
                    elapsed = recording._event(json.loads(line), elapsed)
            except (ValueError, OverflowError, RecursionError) as exc:
                raise ValueError(f"Invalid asciicast on line {number}: {exc}") from exc
        if not recording.metadata:
            raise ValueError("Missing asciicast header on line 1")
        recording.duration = max(recording.duration, elapsed)
        return recording
