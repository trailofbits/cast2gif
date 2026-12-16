import json
from collections.abc import Iterable
from typing import Any, Self

from cast2gif.recording import (
    AutoTerminalSize,
    InheritedTerminalSize,
    TerminalOutput,
    TerminalRecording,
    TerminalSize,
)


class AsciiCast(TerminalRecording):
    def __init__(self, terminal_size: TerminalSize | None = None) -> None:
        super().__init__(terminal_size or AutoTerminalSize())

        self._metadata: dict[str, Any] = {}

    @property
    def metadata(self) -> dict[str, Any]:
        return self._metadata

    @metadata.setter
    def metadata(self, new_metadata: dict[str, Any]) -> None:
        if (
            "width" in new_metadata
            and isinstance(self._size, InheritedTerminalSize)
            and self._size.width_was_inherited
        ):
            self._size.width = new_metadata["width"]
            self._size.width_was_inherited = False
        if (
            "height" in new_metadata
            and isinstance(self._size, InheritedTerminalSize)
            and self._size.height_was_inherited
        ):
            self._size.height = new_metadata["height"]
            self._size.height_was_inherited = False
        self._metadata = new_metadata

    @classmethod
    def load(
        cls,
        cast: bytes | str | Iterable[str],
        terminal_size: TerminalSize | None = None,
    ) -> Self:
        """Parse asciicast v2 output events from UTF-8 bytes, text, or lines."""
        lines = cast.splitlines() if isinstance(cast, bytes | str) else cast
        ascii_cast = cls(terminal_size=terminal_size or InheritedTerminalSize())

        for i, line in enumerate(lines):
            if i == 0:
                ascii_cast.metadata = json.loads(line)
            else:
                event_time, event_type, data = json.loads(line)
                if event_type == "o":
                    ascii_cast.events.append(TerminalOutput(data, time=event_time))

        return ascii_cast
