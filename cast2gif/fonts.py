import os
from collections.abc import Iterator, Sequence
from io import BytesIO
from pathlib import Path

from fontTools.ttLib import TTFont
from PIL import ImageFont
from PIL.ImageFont import FreeTypeFont


class FontCollection:
    """Select fonts for a given text in the supplied fallback order."""

    def __init__(self, *fonts: str | Path | FreeTypeFont, size: int) -> None:
        self.size = size
        self._fonts: list[FreeTypeFont] = []
        self._scaled: list[FreeTypeFont] = []
        self._coverage: list[frozenset[int]] = []
        for font in fonts:
            self.add(font)

    def __iter__(self) -> Iterator[FreeTypeFont]:
        return iter(self._fonts)

    def __len__(self) -> int:
        return len(self._fonts)

    def __getitem__(self, index: int) -> FreeTypeFont:
        return self._fonts[index]

    def with_size(self, size: int) -> "FontCollection":
        """Return the same font selection at the requested size."""
        resized = FontCollection(size=size)
        if not self._scaled or self._scaled[0].size != size:
            self._scaled = [font.font_variant(size=size) for font in self._fonts]
        resized._fonts = self._scaled.copy()
        resized._coverage = self._coverage.copy()
        return resized

    @property
    def fonts(self) -> Sequence[FreeTypeFont]:
        return self._fonts

    def add(self, font: str | Path | FreeTypeFont) -> None:
        """Append a font unless the collection already contains it."""
        if isinstance(font, FreeTypeFont):
            loaded = font if font.size == self.size else font.font_variant(size=self.size)
        else:
            loaded = ImageFont.truetype(str(Path(font).expanduser().absolute()), self.size)
        if any(f.path == loaded.path for f in self._fonts):
            return
        if isinstance(loaded.path, str | bytes | os.PathLike):
            source = os.fsdecode(loaded.path)
        else:
            source = BytesIO(loaded.font_bytes)
        with TTFont(source, fontNumber=loaded.index) as face:
            self._coverage.append(frozenset(face.getBestCmap() or {}))
        self._fonts.append(loaded)
        self._scaled.clear()

    def get_font(self, for_text: str) -> FreeTypeFont:
        """Return the first font covering all characters or the primary font."""
        if not self._fonts:
            raise ValueError("Provide at least one font to render text.")
        for font, coverage in zip(self._fonts, self._coverage, strict=True):
            if all(ord(char) in coverage for char in for_text):
                return font
        return self._fonts[0]
