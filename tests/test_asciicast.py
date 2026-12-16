from cast2gif.asciicast import AsciiCast


def test_casts_have_independent_dimensions() -> None:
    first = AsciiCast.load('{"version":2,"width":80,"height":24}')
    second = AsciiCast.load(b'{"version":2,"width":50,"height":10}')
    assert (first.size.width, first.size.height) == (80, 24)
    assert (second.size.width, second.size.height) == (50, 10)
