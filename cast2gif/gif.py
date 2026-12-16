"""Encode GIF frames incrementally, retaining only adjacent screen images."""

import math
from collections.abc import Iterable, Iterator
from typing import BinaryIO

from PIL import GifImagePlugin, Image, ImageChops

type Frame = tuple[Image.Image, int]
type Box = tuple[int, int, int, int]
_MAX_DELAY = 65535


def _gap(seconds: float, idle: float) -> float:
    gap = min(seconds, idle) if idle else seconds
    if gap > _MAX_DELAY**2 / 100:
        raise ValueError("GIF pause too long. Reduce it with --idle-time-limit.")
    return gap


def _check_timing(fps: float | None, idle: float, duration: float) -> None:
    if fps is not None and not 0 < fps <= 100:
        raise ValueError("GIF frame rate must be greater than zero and at most 100 fps.")
    if not math.isfinite(idle) or idle < 0:
        raise ValueError("Idle time limit must be finite and nonnegative.")
    if not math.isfinite(duration) or duration < 0:
        raise ValueError("Duration must be finite and nonnegative.")
    if fps is not None:
        _gap(1 / fps, 0)


def frame_delays(
    times: Iterable[float],
    *,
    fps: float | None,
    idle: float,
    duration: float,
) -> Iterator[int]:
    """Yield centiseconds before each update and the hold after the last update."""
    _check_timing(fps, idle, duration)
    final_delay = 0.1
    previous = elapsed = 0.0
    start = 0
    for time in times:
        if not math.isfinite(time) or time < previous:
            raise ValueError("Event times must be finite and nondecreasing.")
        gap = _gap(time - previous, idle)
        elapsed += gap
        if gap > 0:
            final_delay = min(gap, 1.0)
        previous = time
        tick = elapsed if fps is None else math.floor(elapsed * fps + 1e-9) / fps
        boundary = round(tick * 100)
        yield boundary - start
        start = boundary
    gap = duration - previous
    if gap > 0:
        end = elapsed + _gap(gap, idle)
    elif fps is not None:
        end = (math.floor(elapsed * fps + 1e-9) + 1) / fps
    else:
        end = elapsed + final_delay
    yield max(1, round(end * 100) - start)


def _emit(
    output: BinaryIO,
    image: Image.Image,
    box: Box | None,
    delay: int,
    loop: int,
) -> None:
    region = image if box is None else image.crop(box)
    palette = region.quantize()
    if box is None:
        header, _ = GifImagePlugin.getheader(palette, info={"loop": loop})
        output.writelines(header)
    offset = (0, 0) if box is None else (box[0], box[1])
    while delay > 0:
        part = min(delay, _MAX_DELAY)
        output.writelines(
            GifImagePlugin.getdata(
                palette, offset=offset, duration=part * 10, include_color_table=box is not None
            )
        )
        delay -= part
        if delay:
            palette = palette.crop((0, 0, 1, 1))


def write_gif(output: BinaryIO, frames: Iterator[Frame], loop: int) -> None:
    """Write one GIF with a global header, changed rectangles, and local palettes."""
    if not 0 <= loop <= 65535:
        raise ValueError("GIF loop count must be between 0 and 65535.")
    previous, delay = next(frames)
    box = None
    for current, hold in frames:
        changed = ImageChops.difference(current, previous).getbbox()
        if changed is None:
            delay += hold
            continue
        _emit(output, previous, box, delay, loop)
        previous, box, delay = current, changed, hold
    _emit(output, previous, box, delay, loop)
    output.write(b";")
