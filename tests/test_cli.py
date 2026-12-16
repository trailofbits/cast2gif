import subprocess
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

CAST = b'{"version":2,"width":10,"height":2}\n[0,"o","ok"]\n'


def test_piped_cast() -> None:
    result = subprocess.run(["cast2gif"], input=CAST, capture_output=True, check=True)
    assert result.stderr == b""
    with Image.open(BytesIO(result.stdout)) as image:
        assert image.format == "GIF"


def test_conflicting_input() -> None:
    result = subprocess.run(["cast2gif", "-", "--exec", "echo"], capture_output=True)
    assert result.returncode != 0
    assert b"--exec" in result.stderr


def _run(*args: str, data: bytes = CAST) -> subprocess.CompletedProcess[bytes]:
    result = subprocess.run(["cast2gif", *args], input=data, capture_output=True, timeout=10)
    assert b"Traceback" not in result.stderr
    return result


def test_v3_stdin_screenshot_and_height_override() -> None:
    data = b'{"version":3,"term":{"cols":12,"rows":8}}\n[0,"r","10x6"]\n[0,"o","abc"]'
    auto = _run("--screenshot", "--auto-size", "--height", "3", "-", data=data)
    fixed = _run("--screenshot", "--width", "3", "--height", "3", "-", data=data)
    assert auto.returncode == fixed.returncode == 0
    with Image.open(BytesIO(auto.stdout)) as image, Image.open(BytesIO(fixed.stdout)) as expected:
        assert image.format == "PNG"
        assert image.size == expected.size


@pytest.mark.parametrize("option", ["--width", "--height", "--font-size", "--fps"])
def test_positive_options(option: str) -> None:
    result = _run(option, "0", "-")
    assert result.returncode == 2
    assert option.encode() in result.stderr


@pytest.mark.parametrize(
    ("flag", "value"),
    [
        ("--fps", "101"),
        ("--loop", "-1"),
        ("--loop", "65536"),
        ("--idle-time-limit", "nan"),
        ("--idle-time-limit", "-1"),
    ],
)
def test_out_of_range_options(flag: str, value: str) -> None:
    result = _run(flag, value, "-")
    assert result.returncode == 2
    assert flag.encode() in result.stderr


def test_bad_file_and_malformed_input(tmp_path: Path) -> None:
    missing = str(tmp_path / "absent.cast")
    assert missing.encode() in _run(missing).stderr
    assert missing.encode() in _run("--font", missing, "-").stderr
    for payload in (b"bad", b"\xff", b'[1e300,"o","text"]'):
        result = _run("-", data=CAST + payload)
        assert result.returncode == 1
        assert result.stderr
        assert not result.stdout


def test_file_defaults_and_safe_replacement(tmp_path: Path) -> None:
    source = tmp_path / "recording.cast"
    source.write_bytes(CAST)
    png = Path(f"{source}.png")
    assert _run("--screenshot", str(source)).returncode == 0
    with Image.open(png) as image:
        assert image.format == "PNG"
    previous = png.read_bytes()
    assert _run("-o", str(png), "-").returncode == 1
    bad = b'{"version":2,"width":12,"height":3}\n[0,"r","9000000000x12"]'
    result = _run("--force", "-o", str(png), "-", data=bad)
    assert result.returncode == 1
    assert png.read_bytes() == previous
    assert _run("--force", "-o", str(source), str(source)).returncode == 1
    assert source.read_bytes() == CAST
    assert sorted(tmp_path.iterdir()) == [source, png]


def test_preflight_precedes_command(tmp_path: Path) -> None:
    destination = tmp_path / "exists.gif"
    destination.write_bytes(b"existing")
    marker = tmp_path / "called"
    result = _run("-o", str(destination), "--exec", "touch", str(marker))
    assert result.returncode == 1
    assert not marker.exists()
    assert destination.read_bytes() == b"existing"


def test_output_directories_and_missing_parent(tmp_path: Path) -> None:
    for path in (tmp_path, tmp_path / "absent" / "result.gif"):
        result = _run("--force", "-o", str(path), "-")
        assert result.returncode == 1
        assert result.stderr


def test_hard_link_alias_preserves_source(tmp_path: Path) -> None:
    source = tmp_path / "input.cast"
    source.write_bytes(CAST)
    alias = tmp_path / "alias"
    alias.hardlink_to(source)
    result = _run("--force", "-o", str(alias), str(source))
    assert result.returncode == 1
    assert alias.samefile(source)
    assert source.read_bytes() == CAST


def test_forced_replacement_publishes_valid_gif(tmp_path: Path) -> None:
    destination = tmp_path / "result.gif"
    destination.write_bytes(b"previous")
    assert _run("--force", "-o", str(destination), "-").returncode == 0
    with Image.open(destination) as image:
        assert image.format == "GIF"
        image.load()
