import sys
from enum import IntEnum
from typing import override

from cast2gif.screen import CGAAttribute, CGAColor, Screen, ScreenPortion


def to_int(n: str, default: int) -> int:
    try:
        return int(n)
    except ValueError:
        return default


def ansi_to_cga(index: int) -> CGAColor:
    """Convert the low three bits of an ANSI color to the CGA palette."""
    return CGAColor([0, 4, 2, 6, 1, 5, 3, 7][index % 8])


class ANSITerminal(Screen):
    """Parse ANSI output across consecutive terminal writes."""

    class TerminalState(IntEnum):
        OUTSIDE = 0
        ESC = 1
        ESCBKT = 2
        OSC = 3

    def __init__(self, width: int, height: int, scrollback: int | None = 0) -> None:
        super().__init__(width, height, scrollback=scrollback)
        self._state = self.TerminalState.OUTSIDE
        self._esc = ""
        self._stored_pos: tuple[int, int] | None = None
        self._last_char = ""

    @override
    def write(
        self,
        char: str | None,
        foreground: CGAColor | None = None,
        background: CGAColor | None = None,
        attr: CGAAttribute | None = None,
    ) -> None:
        """Consume a fragment of terminal output, retaining partial escape sequences."""
        if char is None:
            return
        for c in char:
            if c in "\x13\x14\x15":
                continue
            if self._state != self.TerminalState.OUTSIDE:
                self._escape_character(c)
            elif c == "\x1b":
                self._state = self.TerminalState.ESC
            else:
                super().write(c, foreground, background, attr)
            self._last_char = c

    def _escape_character(self, char: str) -> None:
        if self._state == self.TerminalState.ESC:
            self._write_esc(char)
        elif self._state == self.TerminalState.ESCBKT:
            self._write_escbkt(char)
        elif char == "\x07" or (char == "\\" and self._last_char == "\x1b"):
            self._state = self.TerminalState.OUTSIDE

    def _write_esc(self, char: str) -> None:
        if char == "]":
            self._state = self.TerminalState.OSC
        elif char == "[":
            self._state = self.TerminalState.ESCBKT
            self._esc = ""
        elif char in "\030\031":
            self._state = self.TerminalState.OUTSIDE
        else:
            raise NotImplementedError(f"Unsupported escape ESC \\x{ord(char):02x}")

    def _write_escbkt(self, char: str) -> None:
        if char in "ABeCaDdEFGH`":
            self._move_cursor(char)
        elif char in "JKsu":
            self._screen_command(char)
        elif char == "m":
            self._write_esc_m()
        elif char in "STfinhl":
            if char not in "hl" or self._esc != "?2004":
                raise NotImplementedError(f"Unsupported escape ESC[{self._esc}{char}")
        else:
            self._esc += char
            return
        self._state = self.TerminalState.OUTSIDE

    def _move_cursor(self, char: str) -> None:
        amount = to_int(self._esc, 1)
        if char in "AF":
            self.move_up(amount)
        elif char in "BeE":
            self.move_down(amount)
        elif char in "Ca":
            self.move_right(amount)
        elif char == "D":
            self.move_left(amount)
        elif char == "d":
            self.move_to(row=amount - 1)
        elif char in "G`":
            self.move_to(col=amount - 1)
        else:
            row, _, col = self._esc.partition(";")
            self.move_to(to_int(col, 1) - 1, to_int(row, 1) - 1)
        if char in "EF":
            self.move_to(col=0)

    def _screen_command(self, char: str) -> None:
        mode = to_int(self._esc, 0)
        if char == "J":
            self.clear(mode)
            if mode == 2:
                self.move_to(0, 0)
        elif char == "K":
            self.erase_line(mode)
        elif char == "s":
            self._stored_pos = (self.col, self.row)
        elif char == "u" and self._stored_pos is not None:
            self.move_to(*self._stored_pos)

    def _write_esc_m(self) -> None:
        for field in self._esc.split(";"):
            code = to_int(field, 0)
            if code == 0:
                self.foreground = CGAColor.GRAY
                self.background = CGAColor.BLACK
                self.attr = CGAAttribute.PLAIN
            elif code == 7:
                self.attr |= CGAAttribute.INVERSE
            elif code == 27:
                self.attr &= ~CGAAttribute.INVERSE
            elif code < 30:
                self._set_intensity(code)
            else:
                self._set_color(code)

    def _set_intensity(self, code: int) -> None:
        if code == 1:
            self.foreground = CGAColor(self.foreground | CGAAttribute.INTENSE)
        elif code in (2, 21, 22):
            self.foreground = CGAColor(self.foreground & 7)
        elif code == 5:
            self.background = CGAColor(self.background | CGAAttribute.INTENSE)
        elif code == 25:
            self.background = CGAColor(self.background & 7)

    def _set_color(self, code: int) -> None:
        if code in range(30, 38):
            bright = self.foreground & CGAAttribute.INTENSE
            self.foreground = CGAColor(bright | ansi_to_cga(code - 30))
        elif code in range(40, 48):
            bright = self.background & CGAAttribute.INTENSE
            self.background = CGAColor(bright | ansi_to_cga(code - 40))
        elif code in range(90, 98):
            self.foreground = CGAColor(ansi_to_cga(code - 90) | CGAAttribute.INTENSE)
        elif code in range(100, 108):
            self.background = CGAColor(ansi_to_cga(code - 100) | CGAAttribute.INTENSE)


class InfiniteWidthTerminal(ANSITerminal):
    """Measure how many columns a recording needs without allocating screen cells."""

    def __init__(self) -> None:
        self.maximum_width = 0
        super().__init__(width=sys.maxsize, height=sys.maxsize)

    @property
    @override
    def col(self) -> int:
        return self._col

    @col.setter
    @override
    def col(self, new_value: int) -> None:
        self._col = new_value
        self.maximum_width = max(self.maximum_width, new_value)

    @override
    def clear(
        self, screen_portion: int | ScreenPortion = ScreenPortion.CURSOR_TO_END_OF_SCREEN
    ) -> None:
        pass

    @override
    def erase_line(self, line_portion: int = 0) -> None:
        pass

    @override
    def _put(
        self,
        char: str,
        foreground: CGAColor | None,
        background: CGAColor | None,
        attr: CGAAttribute | None,
    ) -> None:
        pass

    @override
    def _delete(self, char: str) -> None:
        if char == "\b":
            self.move_left()
