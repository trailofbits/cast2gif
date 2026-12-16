import itertools
from collections.abc import Iterable
from dataclasses import dataclass
from enum import IntEnum, IntFlag

from PIL import Image, ImageDraw
from PIL.ImageFont import FreeTypeFont

from cast2gif.fonts import FontCollection


def constrain(n: int, n_min: int, n_max: int) -> int:
    """Constrain n to the range [n_min, n_max)"""
    return min(max(n, n_min), n_max - 1)


class CGAColor(IntEnum):
    BLACK = 0
    BLUE = 1
    GREEN = 2
    CYAN = 3
    RED = 4
    MAGENTA = 5
    BROWN = 6
    GRAY = 7

    DARK_GRAY = 8
    LIGHT_BLUE = 9
    LIGHT_GREEN = 10
    LIGHT_CYAN = 11
    LIGHT_RED = 12
    LIGHT_MAGENTA = 13
    YELLOW = 14
    WHITE = 15


_COLORS: tuple[tuple[int, int, int], ...] = (
    (0, 0, 0),
    (0, 0, 255),
    (0, 255, 0),
    (0, 255, 255),
    (255, 0, 0),
    (170, 0, 170),
    (170, 85, 0),
    (170, 170, 170),
    (85, 85, 85),
    (85, 85, 255),
    (85, 255, 85),
    (85, 255, 255),
    (255, 85, 85),
    (255, 85, 255),
    (255, 255, 85),
    (255, 255, 255),
)


def to_rgb(color: int) -> tuple[int, int, int]:
    return _COLORS[color & 0b1111]


class CGAAttribute(IntFlag):
    PLAIN = 0
    INVERSE = 1
    INTENSE = 8


@dataclass(slots=True)
class ScreenCell:
    value: str
    foreground: CGAColor
    background: CGAColor
    attr: CGAAttribute


class ScreenPortion(IntEnum):
    CURSOR_TO_END_OF_SCREEN = 0
    CURSOR_TO_BEGINNING_OF_SCREEN = 1
    ENTIRE_SCREEN = 2


class Screen:
    def __init__(self, width: int, height: int, scrollback: int | None = 0) -> None:
        self.col: int = 0
        self.row: int = 0
        self.width: int = width
        self.height: int = height
        self.scrollback: int | None = scrollback
        self.scroll_buffer: list[list[ScreenCell | None]] = []
        self.screen: list[list[ScreenCell | None]] = []
        self.foreground: CGAColor = CGAColor.GRAY
        self.background: CGAColor = CGAColor.BLACK
        self.attr: CGAAttribute = CGAAttribute.PLAIN
        self.bell = False
        self.hide_cursor = False
        self.tab_width: int = 8
        self.clear(2)

    def clear(
        self, screen_portion: int | ScreenPortion = ScreenPortion.CURSOR_TO_END_OF_SCREEN
    ) -> None:
        """Clear the screen before, after, or on both sides of the cursor."""
        if screen_portion == 1:
            self.screen[self.row] = [None] * (self.width - self.col + 1) + self.screen[self.row][
                self.col + 1 :
            ]
            self.screen = [[None] * self.width for _ in range(self.row)] + self.screen[self.row :]
        elif screen_portion == 2:
            self.screen = [[None] * self.width for _ in range(self.height)]
        else:
            self.screen[self.row] = self.screen[self.row][: self.col] + [None] * (
                self.width - self.col
            )
            self.screen = self.screen[: self.row + 1] + [
                [None] * self.width for i in range(self.height - self.row - 1)
            ]

    def erase_line(self, line_portion: int = 0) -> None:
        """Clear the current line before, after, or on both sides of the cursor."""
        if line_portion == 1:
            self.screen[self.row] = [None] * (self.width - self.col + 1) + self.screen[self.row][
                self.col + 1 :
            ]
        elif line_portion == 2:
            self.screen[self.row] = [None] * self.width
        else:
            self.screen[self.row] = self.screen[self.row][: self.col] + [None] * (
                self.width - self.col
            )

    def write(
        self,
        char: str | None,
        foreground: CGAColor | None = None,
        background: CGAColor | None = None,
        attr: CGAAttribute | None = None,
    ) -> None:
        """Write a single character or update the cursor for a control character."""
        if char is None:
            return
        if char == "\n":
            self.col = 0
            self.row += 1
        elif char == "\r":
            self.col = 0
        elif char == "\t":
            self.col = (self.col // self.tab_width + 1) * self.tab_width
        elif char in ("\b", "\x7f"):
            self._delete(char)
        elif char == "\x07":
            self.bell = True
        else:
            self._put(char, foreground, background, attr)
            self.col += 1
        self._scroll()

    def _delete(self, char: str) -> None:
        if char == "\b":
            if self.col == 0:
                return
            self.col -= 1
        row = self.screen[self.row]
        self.screen[self.row] = row[: self.col] + row[self.col + 1 :] + [None]

    def _put(
        self,
        char: str,
        foreground: CGAColor | None,
        background: CGAColor | None,
        attr: CGAAttribute | None,
    ) -> None:
        if 0 <= self.row < self.height and 0 <= self.col < self.width:
            self.screen[self.row][self.col] = ScreenCell(
                char,
                self.foreground if foreground is None else foreground,
                self.background if background is None else background,
                self.attr if attr is None else attr,
            )

    def _scroll(self) -> None:
        if self.col >= self.width:
            self.col = 0
            self.row += 1
        if self.row >= self.height:
            extra_rows = self.row - self.height + 1
            if extra_rows > 0 and (self.scrollback is None or self.scrollback > 0):
                self.scroll_buffer += self.screen[:extra_rows]
                if self.scrollback is not None:
                    self.scroll_buffer = self.scroll_buffer[-self.scrollback :]
            self.screen = self.screen[extra_rows:] + [
                [None] * self.width for _ in range(extra_rows)
            ]
            self.row = self.height - 1

    def move_up(self, rows: int = 1) -> None:
        self.row = constrain(self.row - rows, 0, self.height)

    def move_down(self, rows: int = 1) -> None:
        self.row = constrain(self.row + rows, 0, self.height)

    def move_left(self, cols: int = 1) -> None:
        self.col = constrain(self.col - cols, 0, self.width)

    def move_right(self, cols: int = 1) -> None:
        self.col = constrain(self.col + cols, 0, self.width)

    def move_to(self, col: int | None = None, row: int | None = None) -> None:
        if col is not None:
            self.col = col
        if row is not None:
            self.row = row

    def render(
        self,
        font: FreeTypeFont | FontCollection,
        include_scrollback: bool = False,
        antialias: bool = True,
        baseline_skip: int | None = None,
    ) -> Image.Image:
        """Draw the terminal and optional scrollback with one cell of padding."""
        if not isinstance(font, FontCollection):
            font = FontCollection(font, size=round(font.size))
        scale = 4 if antialias else 1
        if antialias:
            font = font.with_size(font.size * scale)
        width = max(1, round(font.get_font("X").getlength("X")))
        height = font.size + (font.size // 4 if baseline_skip is None else baseline_skip * scale)
        history = self.scroll_buffer if include_scrollback else []
        size = ((self.width + 2) * width, (self.height + len(history) + 2) * height)
        fill = self.foreground if self.bell else self.background
        image = Image.new("RGB", size, to_rgb(fill))
        rows = itertools.chain(history, self.screen)
        self._draw_rows(ImageDraw.Draw(image), rows, font, (width, height), len(history))
        if antialias:
            image = image.resize((size[0] // scale, size[1] // scale), Image.Resampling.LANCZOS)
        return image

    def _draw_rows(
        self,
        draw: ImageDraw.ImageDraw,
        rows: Iterable[list[ScreenCell | None]],
        font: FontCollection,
        dimensions: tuple[int, int],
        history: int,
    ) -> None:
        width, height = dimensions
        for y, row in enumerate(rows):
            for x, cell in enumerate(row):
                cursor = not self.hide_cursor and y == self.row + history and x == self.col
                if cell is None and not cursor:
                    continue
                left, top = width * (x + 1), height * (y + 1)
                box = (left, top, left + width - 1, top + height - 1)
                if cell is None:
                    draw.rectangle(box, fill=to_rgb(self.foreground))
                    continue
                fg, bg = cell.foreground, cell.background
                if self.bell ^ bool(cell.attr & CGAAttribute.INVERSE) ^ cursor:
                    fg, bg = bg, fg
                draw.rectangle(box, fill=to_rgb(bg))
                draw.text((left, top), cell.value, fill=to_rgb(fg), font=font.get_font(cell.value))
