import json
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from cast2gif.asciicast import AsciiCast
from cast2gif.fonts import FontCollection
from cast2gif.recording import AutoTerminalSize, InheritedTerminalSize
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


@pytest.mark.parametrize("animated", [False, True])
def test_rgb_pixels_across_events_and_inverse(fonts: FontCollection, animated: bool) -> None:
    recording = AsciiCast.load(
        [
            '{"version":2,"width":8,"height":1}',
            '[0,"o","\\u001b[?25l\\u001b[38;2;200;100;50;48;2;0;20;220mM "]',
            '[1,"o","\\u001b[7m \\u001b[27m \\u001b[0m "]',
        ]
    )
    output = BytesIO()
    if animated:
        recording.render(output, fonts)
    else:
        recording.screenshot(output, fonts)
    with Image.open(output) as image:
        if animated:
            image.seek(1)
        frame = image.convert("RGB")
    w, h = frame.width // 10, frame.height // 3
    glyph = frame.crop((w, h, 2 * w, 2 * h))
    assert any(isinstance(p, tuple) and p[0] - p[1] > 40 for p in glyph.get_flattened_data())
    for column, color in enumerate([(0, 20, 220), (200, 100, 50), (0, 20, 220), (0, 0, 0)], 2):
        pixel = frame.getpixel((column * w + w // 2, h + h // 2))
        assert pixel == pytest.approx(color, abs=2 if animated else 0)


def test_scaled_font_selection_updates_after_adding_fallback(fonts: FontCollection) -> None:
    assert len(fonts.with_size(48)) == 1
    fonts.add(FONT_DIR / "Hack" / "Hack Regular Nerd Font Complete Mono.ttf")
    scaled = fonts.with_size(48)
    assert scaled.get_font("\uf120") == scaled[1]
    assert scaled[1].size == 48


@pytest.mark.parametrize("screenshot", [True, False])
def test_unicode_auto_size_and_backgrounds(fonts: FontCollection, screenshot: bool) -> None:
    recording = AsciiCast.load(
        [
            '{"version":2,"width":12,"height":1}',
            '[0,"o","\\u001b[?25l\\u001b[41m界\\u001b[42me"]',
            '[0,"o","\\u0301\\u0308\\u001b[44m "]',
        ],
        AutoTerminalSize(),
    )
    output = BytesIO()
    render = recording.screenshot if screenshot else recording.render
    render(output, fonts)
    with Image.open(output) as image:
        assert image.size == rendered_size(4, 1, fonts)
        frame = image.convert("RGB")
        w, h = frame.width // 6, frame.height // 3
        for x, channel in enumerate([0, 0, 1, 2], start=1):
            pixel = frame.getpixel((x * w + w // 2, h + 1))
            assert isinstance(pixel, tuple) and pixel[channel] > 200


def test_cursor_on_second_column_of_wide_glyph(fonts: FontCollection) -> None:
    term = ANSITerminal(3, 1)
    term.write("\x1b[31;42m界\b")
    frame = term.render(fonts, antialias=False)
    w, h = frame.width // 5, frame.height // 3
    assert frame.getpixel((w, h)) == frame.getpixel((2 * w, h)) == to_rgb(CGAColor.RED)
    assert frame.getpixel((3 * w, h)) == to_rgb(CGAColor.BLACK)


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


@pytest.mark.parametrize(
    ("width", "height", "expected"),
    [(None, None, (10, 4)), (11, None, (11, 4)), (None, 6, (10, 6)), (3, 3, (3, 3))],
)
def test_screenshot_replays_resizes(
    fonts: FontCollection, width: int | None, height: int | None, expected: tuple[int, int]
) -> None:
    recording = AsciiCast.load(
        '{"version":3,"term":{"cols":2,"rows":2}}\n[0,"r","10x4"]\n[0,"o","A"]',
        InheritedTerminalSize(width=width, height=height),
    )
    progress: list[tuple[int, int]] = []
    output = BytesIO()
    recording.screenshot(output, fonts, lambda i, n: progress.append((i, n)))
    assert progress[-1] == (2, 2)
    with Image.open(output) as screenshot:
        assert screenshot.format == "PNG"
        assert screenshot.size == rendered_size(*expected, fonts)


def test_scrollback_survives_resize(fonts: FontCollection) -> None:
    recording = AsciiCast.load(
        '{"version":2,"width":12,"height":1}\n[0,"o","history\\r\\nnext"]\n[1,"r","5x2"]'
    )
    output = BytesIO()
    recording.screenshot(output, fonts)
    with Image.open(output) as screenshot:
        assert screenshot.size == rendered_size(12, 3, fonts)
        assert screenshot.crop((0, 0, screenshot.width, 30)).getbbox() is not None


def test_unrenderable_resize_is_rejected(fonts: FontCollection) -> None:
    recording = AsciiCast.load('{"version":2,"width":5,"height":1}\n[0,"r","900000000x10"]')
    with pytest.raises(ValueError, match="grid|pixel"):
        recording.screenshot(BytesIO(), fonts)


def _themed_header(version: int, entries: int) -> str:
    palette = ":".join(f"#{i:02x}4080" for i in range(0, entries * 16, 16))
    theme = {"fg": "#010203", "bg": "#FfeeDD", "palette": palette}
    if version == 2:
        return json.dumps({"version": 2, "width": 12, "height": 1, "theme": theme})
    return json.dumps({"version": 3, "term": {"cols": 12, "rows": 1, "theme": theme}})


@pytest.mark.parametrize("animated", [False, True])
@pytest.mark.parametrize(("version", "entries"), [(2, 8), (3, 16)])
def test_theme_colors_and_resets(
    fonts: FontCollection, animated: bool, version: int, entries: int
) -> None:
    bg, fg = (255, 238, 221), (1, 2, 3)
    palette = [(i % entries * 16, 64, 128) for i in range(16)]
    cells = [
        ("\x1b[7m ", fg),
        ("\x1b[37m ", palette[7]),
        ("\x1b[31;1m ", palette[9]),
        ("\x1b[22;39m ", fg),
        ("\x1b[38;5;12m ", palette[12]),
        ("\x1b[27;40m ", palette[0]),
        ("\x1b[104m ", palette[12]),
        ("\x1b[48;5;3m ", palette[3]),
        ("\x1b[49m ", bg),
        ("\x1b[48;2;200;100;50m ", (200, 100, 50)),
        ("\x1b[0m ", bg),
        ("\x1b[41m\x1b[K", palette[1]),
    ]
    text = "\x1b[?25l" + "".join(sequence for sequence, _ in cells)
    recording = AsciiCast.load([_themed_header(version, entries), json.dumps([1, "o", text])])
    output = BytesIO()
    render = recording.render if animated else recording.screenshot
    render(output, fonts)
    with Image.open(output) as image:
        w, h = image.width // 14, image.height // 3
        if animated:
            first = image.convert("RGB")
            assert first.getpixel((w + w // 2, h + h // 2)) == fg
            assert first.getpixel((3 * w, h)) == bg
            image.seek(1)
        frame = image.convert("RGB")
        assert frame.getpixel((0, 0)) == bg
        for column, (_, color) in enumerate(cells, 1):
            pixel = frame.getpixel((column * w + w // 2, h + h // 2))
            assert pixel == pytest.approx(color, abs=2 if animated else 0)


def test_theme_on_resize_and_terminal_reset(fonts: FontCollection) -> None:
    recording = AsciiCast.load(
        [
            _themed_header(3, 16),
            '[0,"r","4x1"]',
            json.dumps([0, "o", "\x1b[31;41m\x1b[?1049h\x1bc\x07"]),
            '[1,"x","0"]',
        ]
    )
    output = BytesIO()
    recording.render(output, fonts)
    with Image.open(output) as gif:
        assert gif.convert("RGB").getpixel((0, 0)) == (1, 2, 3)
        gif.seek(1)
        frame = gif.convert("RGB")
        assert frame.getpixel((0, 0)) == frame.getpixel((frame.width - 1, 0)) == (255, 238, 221)
