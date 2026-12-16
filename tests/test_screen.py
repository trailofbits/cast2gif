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


def test_alternate_screen_restores_cursor_style_and_history() -> None:
    term = ANSITerminal(4, 2, scrollback=None)
    term.write("old\r\n1\r\n\x1b[31m2\x1b[s\x1b[?1049h")
    assert lines(term) == ["    ", "    "]
    assert term.scroll_buffer == []
    term.write("a\x1b[?1049hb\x1b[32m\x1b[s\r\ncd\r\nef")
    assert lines(term) == ["cd  ", "ef  "]
    assert term.scroll_buffer == []
    term.write("\x1b[?1049l\x1b[?1049l\x1b[uX")
    assert lines(term) == ["1   ", "2X  "]
    assert len(term.scroll_buffer) == 1
    a, b = term.screen[1][:2]
    assert a is not None and b is not None and a.foreground == b.foreground


def test_shrinking_alternate_screen_resizes_both_grids() -> None:
    term = ANSITerminal(4, 3, scrollback=None)
    term.write("ABCD\r\nEF\r\nGH\x1b[?1049ha\r\nb\r\nc")
    term.resize(2, 2)
    assert lines(term) == ["b ", "c "]
    assert (term.col, term.row) == (1, 1)
    term.write("\x1b[?1049l")
    assert lines(term) == ["EF", "GH"]
    assert (term.col, term.row) == (1, 1)
    assert [cell.value for cell in term.scroll_buffer[0] if cell] == list("ABCD")
    term.resize(5, 3)
    assert lines(term) == ["EF   ", "GH   ", "     "]
    term.write("X")
    assert lines(term) == ["EF   ", "GX   ", "     "]


def test_resize_skips_empty_bottom_rows() -> None:
    term = ANSITerminal(4, 3, scrollback=None)
    term.write("ab")
    term.resize(3, 1)
    assert lines(term) == ["ab "]
    assert term.scroll_buffer == []
    with pytest.raises(ValueError, match="positive"):
        term.resize(0, 1)
    assert lines(term) == ["ab "]


def test_resizing_cancels_pending_wrap() -> None:
    term = ANSITerminal(3, 2)
    term.write("abc")
    term.resize(5, 2)
    term.write("d")
    assert lines(term) == ["abcd ", "     "]
