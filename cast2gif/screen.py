import itertools
from collections.abc import Iterable
from dataclasses import dataclass, replace
from enum import IntEnum, IntFlag

from PIL import Image, ImageDraw
from PIL.ImageFont import FreeTypeFont
from wcwidth import wcwidth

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


type RGB = tuple[int, int, int]
type Color = CGAColor | RGB


@dataclass(frozen=True, slots=True)
class TerminalTheme:
    """Default colors and the 16 ANSI palette entries of a recorded terminal."""

    foreground: RGB
    background: RGB
    palette: tuple[RGB, ...]


_COLORS: tuple[RGB, ...] = (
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


def to_rgb(color: int | RGB) -> RGB:
    """Return the RGB components of a palette index or direct color."""
    if isinstance(color, tuple):
        return color
    return _COLORS[color & 0b1111]


class CGAAttribute(IntFlag):
    PLAIN = 0
    INVERSE = 1
    INTENSE = 8


@dataclass(slots=True)
class ScreenCell:
    """A glyph occupying one or two columns, or its zero-column continuation."""

    value: str
    foreground: Color
    background: Color
    attr: CGAAttribute
    columns: int = 1


def _is_continuation(row: list[ScreenCell | None], column: int) -> bool:
    if column >= len(row):
        return False
    cell = row[column]
    return cell is not None and cell.columns == 0


class ScreenPortion(IntEnum):
    CURSOR_TO_END_OF_SCREEN = 0
    CURSOR_TO_BEGINNING_OF_SCREEN = 1
    ENTIRE_SCREEN = 2


_MAX_RASTER_PIXELS = 64_000_000
_MAX_GRID_CELLS = 2_000_000


def _check_grid(width: int, height: int) -> None:
    if width <= 0 or height <= 0:
        raise ValueError("Terminal width and height must be positive.")
    if width * height > _MAX_GRID_CELLS:
        raise ValueError(f"Terminal grid exceeds {_MAX_GRID_CELLS:,} cells. Reduce dimensions.")


@dataclass(slots=True)
class _Layout:
    font: FontCollection
    cell: tuple[int, int]
    raster: tuple[int, int]
    output: tuple[int, int]


def _layout(
    width: int,
    height: int,
    font: FreeTypeFont | FontCollection,
    antialias: bool = True,
    baseline_skip: int | None = None,
) -> _Layout:
    if width <= 0 or height <= 0 or font.size <= 0:
        raise ValueError("Terminal dimensions and font size must be positive.")
    if not isinstance(font, FontCollection):
        font = FontCollection(font, size=round(font.size))
    cell_width = max(1, round(font.get_font("X").getlength("X")))
    cell_height = font.size + (font.size // 4 if baseline_skip is None else baseline_skip)
    if cell_height <= 0:
        raise ValueError("Line height must be positive.")
    output = ((width + 2) * cell_width, (height + 2) * cell_height)
    pixels = output[0] * output[1]
    if pixels > _MAX_RASTER_PIXELS:
        raise ValueError(
            f"Image exceeds {_MAX_RASTER_PIXELS:,} pixels. Reduce dimensions or font size."
        )
    scale = 4 if antialias and pixels * 16 <= _MAX_RASTER_PIXELS else 1
    return _Layout(
        font.with_size(font.size * scale) if scale > 1 else font,
        (cell_width * scale, cell_height * scale),
        (output[0] * scale, output[1] * scale),
        output,
    )


def rendered_size(width: int, height: int, font: FreeTypeFont | FontCollection) -> tuple[int, int]:
    """Return the padded image dimensions in pixels for a grid at default line spacing."""
    return _layout(width, height, font, antialias=False).output


class Screen:
    def __init__(
        self,
        width: int,
        height: int,
        scrollback: int | None = 0,
        *,
        theme: TerminalTheme | None = None,
    ) -> None:
        if width <= 0 or height <= 0:
            raise ValueError("Terminal width and height must be positive.")
        self._pending_wrap = False
        self.auto_wrap = True
        self.col: int = 0
        self.row: int = 0
        self.width: int = width
        self.height: int = height
        self._top = 0
        self._bottom = height - 1
        self.scrollback: int | None = scrollback
        self.scroll_buffer: list[list[ScreenCell | None]] = []
        self.screen: list[list[ScreenCell | None]] = []
        self.theme = theme
        self.default_foreground: Color = theme.foreground if theme else CGAColor.GRAY
        self.default_background: Color = theme.background if theme else CGAColor.BLACK
        self.foreground = self.default_foreground
        self.background = self.default_background
        self.attr: CGAAttribute = CGAAttribute.PLAIN
        self.bell = False
        self.hide_cursor = False
        self.tab_width: int = 8
        self.clear(2)

    def resize(self, width: int, height: int) -> None:
        """Resize without reflow, retaining the cursor and previously scrolled lines."""
        _check_grid(width, height)
        if (width, height) == (self.width, self.height):
            return
        remove = max(0, self.row - height + 1)
        self._remember(self.screen[:remove])
        self.screen = self.screen[remove : remove + height]
        for row in self.screen:
            if _is_continuation(row, width):
                row[width - 1] = None
            del row[width:]
            row.extend([None] * (width - len(row)))
        self.width, self.height = width, height
        self.screen.extend(self._blank_row() for _ in range(height - len(self.screen)))
        self._top, self._bottom = 0, height - 1
        advance = self.auto_wrap and self._pending_wrap
        self.move_to(self.col + int(advance), self.row - remove)

    def _blank_row(self) -> list[ScreenCell | None]:
        if self.background == self.default_background:
            return [None] * self.width
        return [
            ScreenCell(" ", self.foreground, self.background, CGAAttribute.PLAIN)
            for _ in range(self.width)
        ]

    def clear(
        self, screen_portion: int | ScreenPortion = ScreenPortion.CURSOR_TO_END_OF_SCREEN
    ) -> None:
        """Clear the specified part of the screen without moving the cursor."""
        self._pending_wrap = False
        if screen_portion == 3:
            self.scroll_buffer.clear()
            return
        if screen_portion == 2:
            _check_grid(self.width, self.height)
            self.screen = [self._blank_row() for _ in range(self.height)]
        elif screen_portion in (0, 1):
            self.erase_line(screen_portion)
            rows = range(self.row) if screen_portion == 1 else range(self.row + 1, self.height)
            for y in rows:
                self.screen[y] = self._blank_row()

    def erase_line(self, line_portion: int = 0) -> None:
        """Clear the current line before, after, or on both sides of the cursor."""
        if line_portion not in (0, 1, 2):
            return
        self._pending_wrap = False
        start = self.col if line_portion == 0 else 0
        end = self.col + 1 if line_portion == 1 else self.width
        row = self.screen[self.row]
        if _is_continuation(row, start):
            start -= 1
        if _is_continuation(row, end):
            end += 1
        row[start:end] = self._blank_row()[start:end]

    def write(
        self,
        char: str | None,
        foreground: Color | None = None,
        background: Color | None = None,
        attr: CGAAttribute | None = None,
    ) -> None:
        """Write a character, delaying line wrap until the next printable character."""
        if char is None or char == "":
            return
        if char < " " or "\x7f" <= char <= "\x9f":
            self._control(char)
            return
        columns = wcwidth(char)
        if columns == 0:
            self._combine(char)
            return
        if columns > self.width or columns < 0:
            return
        if self.auto_wrap and (self._pending_wrap or self.col + columns > self.width):
            self._newline()
        if self.col + columns > self.width:
            return
        self._put(char, foreground, background, attr, columns=columns)
        end = self.col + columns
        self._pending_wrap = end == self.width
        self.col = min(end, self.width - 1)

    def _combine(self, char: str) -> None:
        """Append to the preceding glyph, even when it filled the last column."""
        column = self.col if self._pending_wrap else self.col - 1
        if column < 0 or not self.screen:
            return
        row = self.screen[self.row]
        if _is_continuation(row, column):
            column -= 1
        cell = row[column]
        if cell is not None:
            cell.value += char

    def _control(self, char: str) -> None:
        if char in "\n\v\f":
            self._newline()
        elif char == "\r":
            self.move_to(col=0)
        elif char == "\t":
            self.move_to(col=(self.col // self.tab_width + 1) * self.tab_width)
        elif char == "\b":
            self.move_left()
        elif char == "\x07":
            self.bell = True

    def _newline(self) -> None:
        self.move_to(col=0)
        self.index()

    def set_margins(self, top: int, bottom: int) -> None:
        """Set the inclusive, zero-based vertical scroll region."""
        if 0 <= top < bottom < self.height:
            self._top, self._bottom = top, bottom
            self.move_to(0, 0)

    def index(self) -> None:
        """Move down a line, scrolling at the bottom margin."""
        self._pending_wrap = False
        if self.row == self._bottom:
            self.scroll_up()
        else:
            self.move_down()

    def reverse_index(self) -> None:
        """Move up a line, scrolling at the top margin."""
        self._pending_wrap = False
        if self.row == self._top:
            self.scroll_down()
        else:
            self.move_up()

    def _put(
        self,
        char: str,
        foreground: Color | None,
        background: Color | None,
        attr: CGAAttribute | None,
        *,
        columns: int,
    ) -> None:
        row = self.screen[self.row]
        if _is_continuation(row, self.col):
            row[self.col - 1] = None
        if _is_continuation(row, self.col + columns):
            row[self.col + columns] = None
        cell = ScreenCell(
            char,
            self.foreground if foreground is None else foreground,
            self.background if background is None else background,
            self.attr if attr is None else attr,
            columns,
        )
        row[self.col] = cell
        if columns == 2:
            row[self.col + 1] = replace(cell, value="", columns=0)

    def _remember(self, rows: list[list[ScreenCell | None]]) -> None:
        if self.scrollback == 0 or not rows:
            return
        if self.scrollback is None:
            _check_grid(self.width, len(self.scroll_buffer) + len(rows))
        self.scroll_buffer.extend(rows)
        if self.scrollback is not None:
            del self.scroll_buffer[: -self.scrollback]

    def scroll_up(self, count: int = 1) -> None:
        """Scroll visible text up, respecting the scrollback limit."""
        if not self.screen or count <= 0:
            return
        end = self._bottom + 1
        count = min(count, end - self._top)
        if self._top == 0 and end == self.height:
            self._remember(self.screen[:count])
        blanks = [self._blank_row() for _ in range(count)]
        self.screen[self._top : end] = self.screen[self._top + count : end] + blanks

    def scroll_down(self, count: int = 1) -> None:
        """Scroll visible text down within the current margins."""
        if not self.screen or count <= 0:
            return
        end = self._bottom + 1
        count = min(count, end - self._top)
        blanks = [self._blank_row() for _ in range(count)]
        self.screen[self._top : end] = blanks + self.screen[self._top : end - count]

    def move_up(self, rows: int = 1) -> None:
        self.move_to(row=self.row - rows)

    def move_down(self, rows: int = 1) -> None:
        self.move_to(row=self.row + rows)

    def move_left(self, cols: int = 1) -> None:
        self.move_to(col=self.col - cols)

    def move_right(self, cols: int = 1) -> None:
        self.move_to(col=self.col + cols)

    def move_to(self, col: int | None = None, row: int | None = None) -> None:
        """Move the cursor within the active grid and cancel any delayed wrap."""
        self._pending_wrap = False
        if col is not None:
            self.col = constrain(col, 0, self.width)
        if row is not None:
            self.row = constrain(row, 0, self.height)

    def render(
        self,
        font: FreeTypeFont | FontCollection,
        include_scrollback: bool = False,
        antialias: bool = True,
        baseline_skip: int | None = None,
    ) -> Image.Image:
        """Draw the terminal and optional scrollback with one cell of padding."""
        history = self.scroll_buffer if include_scrollback else []
        columns = max(self.width, max(map(len, history), default=0))
        layout = _layout(columns, self.height + len(history), font, antialias, baseline_skip)
        fill = self.foreground if self.bell else self.default_background
        image = Image.new("RGB", layout.raster, to_rgb(fill))
        rows = itertools.chain(history, self.screen)
        self._draw_rows(ImageDraw.Draw(image), rows, layout.font, layout.cell, len(history))
        if layout.raster != layout.output:
            image = image.resize(layout.output, Image.Resampling.LANCZOS)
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
            cursor_col = self.col if not self.hide_cursor and y == self.row + history else -1
            for x, cell in enumerate(row):
                columns = 1 if cell is None else cell.columns
                cursor = x <= cursor_col < x + columns
                if columns == 0 or (cell is None and not cursor):
                    continue
                left, top = width * (x + 1), height * (y + 1)
                box = (left, top, left + width * columns - 1, top + height - 1)
                if cell is None:
                    draw.rectangle(box, fill=to_rgb(self.foreground))
                    continue
                fg, bg = cell.foreground, cell.background
                if self.bell ^ bool(cell.attr & CGAAttribute.INVERSE) ^ cursor:
                    fg, bg = bg, fg
                draw.rectangle(box, fill=to_rgb(bg))
                if cell.value != " ":
                    draw.text(
                        (left, top), cell.value, fill=to_rgb(fg), font=font.get_font(cell.value)
                    )
