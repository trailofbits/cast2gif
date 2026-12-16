import json
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageSequence

from cast2gif.asciicast import AsciiCast
from cast2gif.fonts import FontCollection
from cast2gif.screen import rendered_size

FONT_DIR = Path(__file__).resolve().parents[1] / "cast2gif/fonts/SourceCodePro"
HEADER = '{"version":2,"width":10,"height":2}'
V3 = '{"version":3,"term":{"cols":10,"rows":2}}'


@pytest.fixture
def fonts() -> FontCollection:
    return FontCollection(FONT_DIR / "SourceCodePro-Regular.ttf", size=12)


def _delays(gif: BytesIO) -> list[int]:
    with Image.open(gif) as image:
        return [int(frame.info["duration"]) for frame in ImageSequence.Iterator(image)]


@pytest.mark.parametrize("fps", [8, None])
def test_no_time_drift(fonts: FontCollection, fps: int | None) -> None:
    events = [json.dumps([i / 8, "o", f"\r{i:03}"]) for i in range(30)]
    recording = AsciiCast.load([HEADER, *events])
    output = BytesIO()
    recording.render(output, fonts, fps=fps, loop=3)
    assert sum(_delays(output)) == 3750
    with Image.open(output) as image:
        assert image.info["loop"] == 3
    assert len(_delays(output)) == 30


def test_resize_changes_grid_on_one_canvas(fonts: FontCollection) -> None:
    recording = AsciiCast.load(
        [V3, '[0,"o","a"]', '[1,"r","12x4"]', '[0,"o","b"]', '[1,"r","6x2"]']
    )
    output = BytesIO()
    recording.render(output, fonts)
    with Image.open(output) as gif:
        assert gif.size == rendered_size(12, 4, fonts)
    assert len(_delays(output)) == 2


@pytest.mark.parametrize(("override", "expected"), [(None, 2000), (0, 8000), (0.5, 1000)])
def test_idle_cap_and_final_exit(
    fonts: FontCollection, override: float | None, expected: int
) -> None:
    header = V3[:-1] + ',"idle_time_limit":1}'
    recording = AsciiCast.load([header, '[0,"o","a"]', '[4,"o","b"]', '[4,"x","0"]'])
    output = BytesIO()
    recording.render(output, fonts, idle_time_limit=override)
    assert sum(_delays(output)) == expected


def test_fps_coalesces_bursts_and_preserves_final_state(fonts: FontCollection) -> None:
    recording = AsciiCast.load([V3, '[0,"o","a"]', '[0.01,"o","b"]', '[0.01,"o","c"]'])
    output = BytesIO()
    recording.render(output, fonts, fps=4)
    assert _delays(output) == [250]
    expected = BytesIO()
    AsciiCast.load([HEADER, '[0,"o","abc"]']).render(expected, fonts)
    with Image.open(output) as image, Image.open(expected) as combined:
        assert image.convert("RGB").tobytes() == combined.convert("RGB").tobytes()


def test_bell_resets_during_idle(fonts: FontCollection) -> None:
    recording = AsciiCast.load([V3, '[0,"o","\\u0007"]', '[2,"x","0"]'])
    output = BytesIO()
    recording.render(output, fonts)
    with Image.open(output) as image:
        assert image.convert("RGB").getpixel((0, 0)) != (0, 0, 0)
        image.seek(1)
        assert image.convert("RGB").getpixel((0, 0)) == (0, 0, 0)
    assert sum(_delays(output)) == 2000


def test_bell_does_not_persist_in_screenshot(fonts: FontCollection) -> None:
    output = BytesIO()
    AsciiCast.load([V3, '[0,"o","\\u0007"]', '[1,"o","abc"]']).screenshot(output, fonts)
    with Image.open(output) as image:
        assert image.getpixel((0, 0)) == (0, 0, 0)


def test_split_long_idle_and_preserve_local_colors(fonts: FontCollection) -> None:
    out = BytesIO()
    recording = AsciiCast.load(
        [V3, '[0,"o","\\u001b[41m "]', '[700,"o","\\r\\u001b[42m "]', '[700,"x","0"]']
    )
    recording.render(out, fonts)
    assert _delays(out) == [655350, 44650] * 2
    with Image.open(out) as image:
        pixels = [
            frame.convert("RGB").getpixel((image.width // 8, image.height // 3))
            for frame in ImageSequence.Iterator(image)
        ]
        assert pixels[0] == pixels[1] != pixels[2] == pixels[3]


def test_encoder_emits_bytes_before_last_event(fonts: FontCollection) -> None:
    output = BytesIO()
    sizes: list[int] = []
    recording = AsciiCast.load([V3, *[f'[0.1,"o","{n}"]' for n in range(8)]])
    recording.render(output, fonts, frame_callback=lambda _i, _n: sizes.append(output.tell()))
    assert 0 < sizes[4] < sizes[7] < output.tell()


@pytest.mark.parametrize("fps", [0, -1, 101, float("inf"), float("nan")])
def test_reject_invalid_fps(fonts: FontCollection, fps: float) -> None:
    with pytest.raises(ValueError, match="frame rate"):
        AsciiCast.load(HEADER).render(BytesIO(), fonts, fps=fps)


def test_gif_bounds(fonts: FontCollection) -> None:
    with pytest.raises(ValueError, match="65535"):
        AsciiCast.load([HEADER, '[1,"r","20000x2"]']).render(BytesIO(), fonts)
    with pytest.raises(ValueError, match="loop"):
        AsciiCast.load(HEADER).render(BytesIO(), fonts, loop=-1)
    with pytest.raises(ValueError, match="Idle"):
        AsciiCast.load(HEADER).render(BytesIO(), fonts, idle_time_limit=-1)
    with pytest.raises(ValueError, match="pause"):
        AsciiCast.load([HEADER, '[1e300,"o","a"]']).render(BytesIO(), fonts)
