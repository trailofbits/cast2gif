import sys
from collections.abc import Iterator
from copy import copy
from enum import IntEnum
from typing import override

from cast2gif.screen import RGB, CGAAttribute, CGAColor, Color, Screen, ScreenPortion, TerminalTheme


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
        TEXT = 0
        ESC = 1
        ESC_INTERMEDIATE = 2
        CSI = 3
        SKIP_CSI = 4
        OSC = 5
        STRING = 6

    def __init__(
        self,
        width: int,
        height: int,
        scrollback: int | None = 0,
        *,
        theme: TerminalTheme | None = None,
    ) -> None:
        super().__init__(width, height, scrollback=scrollback, theme=theme)
        self._base_fg: int | RGB = self.default_foreground
        self._state = self.TerminalState.TEXT
        self._esc = ""
        self._primary: ANSITerminal | None = None
        self._stored_pos: tuple[int, int] | None = None
        self._string_escape = False

    @override
    def resize(self, width: int, height: int) -> None:
        """Resize both the active and the saved primary screen in terminal cells."""
        super().resize(width, height)
        if self._primary is not None:
            self._primary.resize(width, height)

    def _alternate_screen(self, enable: bool) -> None:
        if enable and self._primary is None:
            self._primary = copy(self)
            self.scrollback = 0
            self.scroll_buffer = []
            self._stored_pos = None
            self._top, self._bottom = 0, self.height - 1
            self.move_to(0, 0)
            self.clear(2)
        elif not enable and self._primary is not None:
            saved, self._primary = self._primary, None
            self.screen = saved.screen
            self.scrollback, self.scroll_buffer = saved.scrollback, saved.scroll_buffer
            self._stored_pos = saved._stored_pos
            self._top, self._bottom = saved._top, saved._bottom
            self._base_fg = saved._base_fg
            self.foreground, self.background, self.attr = (
                saved.foreground,
                saved.background,
                saved.attr,
            )
            self.move_to(saved.col, saved.row)
            self._pending_wrap = saved._pending_wrap

    @override
    def write(
        self,
        char: str | None,
        foreground: Color | None = None,
        background: Color | None = None,
        attr: CGAAttribute | None = None,
    ) -> None:
        """Consume a fragment of output, retaining incomplete control sequences."""
        if char is None:
            return
        for c in char:
            if c in "\x18\x1a":
                self._state = self.TerminalState.TEXT
            elif self._state in (self.TerminalState.OSC, self.TerminalState.STRING):
                self._discard_string(c)
            elif c == "\x1b":
                self._state = self.TerminalState.ESC
            elif "\x80" <= c <= "\x9f":
                self._write_esc(chr(ord(c) - 64))
            elif self._state == self.TerminalState.TEXT:
                super().write(c, foreground, background, attr)
            else:
                self._escape_character(c)

    def _discard_string(self, char: str) -> None:
        terminated = char == "\x9c" or (char == "\\" and self._string_escape)
        if terminated or (char == "\x07" and self._state == self.TerminalState.OSC):
            self._state = self.TerminalState.TEXT
        self._string_escape = char == "\x1b"

    def _escape_character(self, char: str) -> None:
        if char < " " or char == "\x7f":
            super().write(char)
        elif self._state in (self.TerminalState.CSI, self.TerminalState.SKIP_CSI):
            self._csi(char)
        elif " " <= char <= "/":
            self._state = self.TerminalState.ESC_INTERMEDIATE
        elif self._state == self.TerminalState.ESC:
            self._write_esc(char)
        else:
            self._state = self.TerminalState.TEXT

    def _write_esc(self, char: str) -> None:
        self._state = self.TerminalState.TEXT
        if char == "[":
            self._state = self.TerminalState.CSI
            self._esc = ""
        elif char in "]PX^_":
            self._string_escape = False
            self._state = self.TerminalState.OSC if char == "]" else self.TerminalState.STRING
        else:
            self._esc_command(char)

    def _esc_command(self, char: str) -> None:
        if char == "c":
            self._alternate_screen(False)
            self._stored_pos = None
            self._reset_rendition()
            self.hide_cursor = False
            self.auto_wrap = True
            self._top, self._bottom = 0, self.height - 1
            self.move_to(0, 0)
            self.clear(2)
        elif char == "7":
            self._screen_command("s")
        elif char == "8":
            self._screen_command("u")
        elif char in "DE":
            self.index()
            if char == "E":
                self.move_to(col=0)
        elif char == "M":
            self.reverse_index()

    def _csi(self, char: str) -> None:
        if "@" <= char <= "~":
            if self._state == self.TerminalState.CSI:
                self._dispatch_csi(char)
            self._state = self.TerminalState.TEXT
        elif len(self._esc) < 256 and char in "0123456789;?:":
            self._esc += char
        else:
            self._state = self.TerminalState.SKIP_CSI

    def _dispatch_csi(self, char: str) -> None:
        if self._esc.startswith("?"):
            if char in "hl":
                self._private_modes(char == "h")
        elif char in "ABeCaDdEFGHf`":
            self._move_cursor(char)
        elif char in "JKsuST":
            self._screen_command(char)
        elif char == "m":
            self._write_esc_m()
        elif char == "r":
            first, _, last = self._esc.partition(";")
            self.set_margins(to_int(first, 1) - 1, to_int(last, self.height) - 1)

    def _private_modes(self, enable: bool) -> None:
        for mode in self._esc[1:].split(";"):
            if mode == "25":
                self.hide_cursor = not enable
            elif mode in ("47", "1047", "1049"):
                self._alternate_screen(enable)
            elif mode == "7":
                self.auto_wrap = enable
                self._pending_wrap = False

    def _move_cursor(self, char: str) -> None:
        amount = max(1, to_int(self._esc, 1))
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
        elif char == "K":
            self.erase_line(mode)
        elif char == "S":
            self.scroll_up(max(1, mode))
        elif char == "T":
            self.scroll_down(max(1, mode))
        elif char == "s":
            self._stored_pos = (self.col, self.row)
        elif char == "u" and self._stored_pos is not None:
            self.move_to(*self._stored_pos)

    def _reset_rendition(self) -> None:
        self._base_fg = self.foreground = self.default_foreground
        self.background = self.default_background
        self.attr = CGAAttribute.PLAIN

    def _write_esc_m(self) -> None:
        fields = iter(self._esc.split(";"))
        for field in fields:
            head, separator, subfields = field.partition(":")
            code = to_int(head, -1) if head else 0
            if separator:
                match subfields.split(":"):
                    case ["2", r, g, b]:
                        self._set_rgb(code, r, g, b)
                    case ["2", space, r, g, b] if not space or space.isdecimal():
                        self._set_rgb(code, r, g, b)
                    case _:
                        pass
            elif code in (38, 48, 58):
                self._extended_color(code, fields)
            else:
                self._set_attribute(code)
        if isinstance(self._base_fg, tuple):
            self.foreground = self._base_fg
        else:
            bright = self.attr & CGAAttribute.INTENSE
            self.foreground = self._palette_color(self._base_fg | bright)

    def _set_attribute(self, code: int) -> None:
        if code == 0:
            self._reset_rendition()
        elif code == 7:
            self.attr |= CGAAttribute.INVERSE
        elif code == 27:
            self.attr &= ~CGAAttribute.INVERSE
        elif code == 1:
            self.attr |= CGAAttribute.INTENSE
        elif code in (2, 21, 22):
            self.attr &= ~CGAAttribute.INTENSE
        else:
            self._set_color(code)

    def _set_rgb(self, code: int, red: str, green: str, blue: str) -> None:
        color = (to_int(red, -1), to_int(green, -1), to_int(blue, -1))
        if not all(0 <= channel <= 255 for channel in color):
            return
        if code == 38:
            self._base_fg = color
        elif code == 48:
            self.background = color

    def _extended_color(self, code: int, fields: Iterator[str]) -> None:
        mode = next(fields, "")
        if mode == "2":
            self._set_rgb(code, next(fields, ""), next(fields, ""), next(fields, ""))
        elif mode == "5":
            index = to_int(next(fields, ""), -1)
            if not 0 <= index < 16:
                return
            if code == 38:
                self._base_fg = index
            elif code == 48:
                self.background = self._palette_color(index)

    def _palette_color(self, index: int) -> Color:
        if self.theme is not None:
            return self.theme.palette[index]
        return CGAColor(ansi_to_cga(index) | (index & 8))

    def _set_color(self, code: int) -> None:
        if code == 39:
            self._base_fg = self.default_foreground
        elif code == 49:
            self.background = self.default_background
        elif code in range(30, 38):
            self._base_fg = code - 30
        elif code in range(40, 48):
            self.background = self._palette_color(code - 40)
        elif code in range(90, 98):
            self._base_fg = code - 90 + 8
        elif code in range(100, 108):
            self.background = self._palette_color(code - 100 + 8)


class InfiniteWidthTerminal(ANSITerminal):
    """Measure how many columns a recording needs without allocating screen cells."""

    def __init__(self) -> None:
        self.maximum_width = 0
        super().__init__(width=sys.maxsize, height=sys.maxsize)

    @override
    def resize(self, width: int, height: int) -> None:
        """Measure output columns independently of recorded dimensions."""
        pass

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
        foreground: Color | None,
        background: Color | None,
        attr: CGAAttribute | None,
        *,
        columns: int,
    ) -> None:
        pass
