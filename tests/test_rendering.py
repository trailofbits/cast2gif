from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from cast2gif.asciicast import AsciiCast
from cast2gif.fonts import FontCollection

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
