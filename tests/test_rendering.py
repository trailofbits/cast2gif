from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from cast2gif.asciicast import AsciiCast
from cast2gif.fonts import FontCollection
from cast2gif.screen import CGAColor, rendered_size, to_rgb
from cast2gif.terminal import ANSITerminal

FONT_DIR = Path(__file__).resolve().parents[1] / "cast2gif" / "fonts"


def test_font_selection() -> None:
    regular = FONT_DIR / "SourceCodePro" / "SourceCodePro-Regular.ttf"
    fallback = FONT_DIR / "Hack" / "Hack Regular Nerd Font Complete Mono.ttf"
    fonts = FontCollection(regular, fallback, regular, size=12)
    assert len(fonts) == 2
    assert fonts.get_font("A") == fonts[0]
    assert fonts.get_font("\uf120") == fonts[1]
    assert fonts.get_font("\U0010ffff") == fonts[0]
    assert fonts.with_size(24)[0].size == 24


@pytest.mark.parametrize("events", ["", '[0,"o","abc"]', '[0.03,"o","a"]\n[0.05,"o","b"]'])
def test_short_recording(events: str) -> None:
    recording = AsciiCast.load('{"version":2,"width":10,"height":2}\n' + events)
    font = FontCollection(FONT_DIR / "SourceCodePro" / "SourceCodePro-Regular.ttf", size=12)
    buffer = BytesIO()
    recording.render(buffer, font)
    with Image.open(buffer) as image:
        assert image.format == "GIF"
        image.load()
        assert image.getbbox() is not None


@pytest.fixture
def fonts() -> FontCollection:
    return FontCollection(FONT_DIR / "SourceCodePro" / "SourceCodePro-Regular.ttf", size=12)


def test_background_only_applies_to_colored_cells(fonts: FontCollection) -> None:
    term = ANSITerminal(4, 2)
    term.write("\x1b[?25l\x1b[41m \x1b[7m ")
    image = term.render(fonts, antialias=False)
    w, h = image.width // 6, image.height // 4
    assert image.getpixel((w, h)) == to_rgb(CGAColor.RED)
    assert image.getpixel((2 * w, h)) == to_rgb(CGAColor.GRAY)
    assert image.getpixel((3 * w, h)) == to_rgb(CGAColor.BLACK)
    term.write("\x1b[K\x1b[m")
    erased = term.render(fonts, antialias=False)
    assert erased.getpixel((3 * w, h)) == to_rgb(CGAColor.RED)


def test_cursor_uses_history_offset(fonts: FontCollection) -> None:
    term = ANSITerminal(4, 1, scrollback=None)
    term.write("\x1b[42m \x1b[0m\r\n")
    image = term.render(fonts, include_scrollback=True, antialias=False)
    w, h = image.width // 6, image.height // 4
    assert image.getpixel((w, h)) == to_rgb(CGAColor.GREEN)
    assert image.getpixel((w, 2 * h)) == to_rgb(CGAColor.GRAY)
    term.write("\x1b[?25l")
    hidden = term.render(fonts, include_scrollback=True, antialias=False)
    assert hidden.getpixel((w, 2 * h)) == to_rgb(CGAColor.BLACK)


def test_scaled_font_selection_updates_after_adding_fallback(fonts: FontCollection) -> None:
    assert len(fonts.with_size(48)) == 1
    fonts.add(FONT_DIR / "Hack" / "Hack Regular Nerd Font Complete Mono.ttf")
    scaled = fonts.with_size(48)
    assert scaled.get_font("\uf120") == scaled[1]
    assert scaled[1].size == 48


@pytest.mark.parametrize(("cols", "rows"), [(10, 2), (80, 550)])
def test_default_dimensions_match_output(cols: int, rows: int, fonts: FontCollection) -> None:
    image = ANSITerminal(cols, rows).render(fonts)
    assert image.size == rendered_size(cols, rows, fonts)
    if rows == 550:
        native = ANSITerminal(cols, rows).render(fonts, antialias=False)
        assert image.size == native.size


def test_pixel_limit_before_allocation(fonts: FontCollection) -> None:
    with pytest.raises(ValueError, match="pixel"):
        rendered_size(10**12, 10**12, fonts)
    with pytest.raises(ValueError, match="pixel"):
        ANSITerminal(8, 8).render(fonts, baseline_skip=10**12)


def test_layout_rejects_invalid_dimensions(fonts: FontCollection) -> None:
    with pytest.raises(ValueError, match="positive"):
        rendered_size(1, 0, fonts)
    with pytest.raises(ValueError, match="Line height"):
        ANSITerminal(1, 1).render(fonts, baseline_skip=-fonts.size)
