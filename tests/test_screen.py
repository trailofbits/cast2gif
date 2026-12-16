import pytest
from hypothesis import given
from hypothesis import strategies as st

from cast2gif.terminal import ANSITerminal


def lines(term: ANSITerminal) -> list[str]:
    return ["".join(c.value if c else " " for c in row) for row in term.screen]


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ("abcde\r\nx", ["abcde", "x    "]),
        ("abcde12345", ["abcde", "12345"]),
        ("abcdef", ["abcde", "f    "]),
        ("abcde\rZ", ["Zbcde", "     "]),
        ("ab\b", ["ab   ", "     "]),
        ("abc\bX", ["abX  ", "     "]),
        ("a\tZ", ["a   Z", "     "]),
        ("abc\r\x1b[1K", [" bc  ", "     "]),
        ("abc\r\n123\x1b[2;2H\x1b[1J", ["     ", "  3  "]),
        ("abc\r\n123\x1b[1;2H\x1b[J", ["a    ", "     "]),
        ("\x1b[999;999H\x1b[KX", ["     ", "    X"]),
        ("\x1b[1;2H\x1b[2JA", [" A   ", "     "]),
        ("\x1b[1;2fA\x1b[2dB", [" A   ", "  B  "]),
        ("a\x1b[0Cb", ["a b  ", "     "]),
        ("\x1b[5Gz\x1b[2GX", [" X  z", "     "]),
    ],
)
def test_cursor_and_erasure(data: str, expected: list[str]) -> None:
    term = ANSITerminal(5, 2)
    term.write(data)
    assert lines(term) == expected


def test_history_at_right_margin() -> None:
    term = ANSITerminal(1, 1, scrollback=2)
    term.write("abc")
    assert len(term.scroll_buffer) == 2
    assert lines(term) == ["c"]
    term.write("\r\nd")
    previous = term.scroll_buffer[0][0]
    assert previous is not None and previous.value == "b"
    term.write("\x1b[3J")
    assert term.scroll_buffer == []
    assert lines(term) == ["d"]


@pytest.mark.parametrize(("width", "height"), [(0, 2), (1, -1)])
def test_invalid_dimensions(width: int, height: int) -> None:
    with pytest.raises(ValueError, match="positive"):
        ANSITerminal(width, height)


@given(
    st.integers(1, 16),
    st.integers(1, 8),
    st.lists(
        st.sampled_from(
            ["X", "\t", "\b", "\r", "\n", "\x1b[1K", "\x1b[1J", "\x1b[999;0H", "\x1b[2C"]
        ),
        max_size=50,
    ),
)
def test_cursor_stays_inside_grid(width: int, height: int, events: list[str]) -> None:
    term = ANSITerminal(width, height)
    for event in events:
        term.write(event)
        assert len(term.screen) == height
        assert all(len(row) == width for row in term.screen)
        assert 0 <= term.row < height and 0 <= term.col < width
