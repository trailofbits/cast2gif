import subprocess
import sys
from importlib.metadata import version
from importlib.resources import as_file, files

import pytest
from PIL import ImageFont


@pytest.mark.parametrize("command", [["cast2gif"], [sys.executable, "-m", "cast2gif"]])
def test_version(command: list[str]) -> None:
    result = subprocess.run([*command, "--version"], check=True, capture_output=True, text=True)
    assert result.stdout.strip() == f"ToB/v{version('cast2gif')}/source/Cast2Gif"
    assert result.stderr == ""


@pytest.mark.parametrize(
    ("family", "font", "license_file"),
    [
        ("FiraCode", "Fira Code Regular Nerd Font Complete Mono.otf", "LICENSE"),
        ("Hack", "Hack Regular Nerd Font Complete Mono.ttf", "LICENSE.md"),
        ("SourceCodePro", "SourceCodePro-Regular.ttf", "OFL.txt"),
    ],
)
def test_bundled_font(family: str, font: str, license_file: str) -> None:
    directory = files("cast2gif") / "fonts" / family
    assert (directory / license_file).read_bytes()
    with as_file(directory / font) as path:
        assert ImageFont.truetype(path, size=12).getlength("A") > 0
