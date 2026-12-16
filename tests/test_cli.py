import subprocess
from io import BytesIO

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
