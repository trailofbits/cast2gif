from itertools import pairwise

import pytest
from hypothesis import given
from hypothesis import strategies as st

from cast2gif.terminal import ANSITerminal, InfiniteWidthTerminal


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


@pytest.mark.parametrize(
    ("events", "columns"),
    [
        (["界X"], 3),
        (["e", "\u0301X"], 2),
        (["\u0301", "界", "\u0301\u0308", "X"], 3),
        (["e", "\x1b[31m\u0301", "\x1b[3C界", "X"], 7),
    ],
)
def test_terminal_cell_widths(events: list[str], columns: int) -> None:
    term = ANSITerminal(12, 2)
    measure = InfiniteWidthTerminal()
    for event in events:
        term.write(event)
        measure.write(event)
    assert term.col == measure.maximum_width == columns
    last = term.screen[0][columns - 1]
    assert last is not None and last.value == "X"


@pytest.mark.parametrize("mode", ["", "\x1b[?7l"])
@pytest.mark.parametrize("text", ["ab", "界"])
def test_combining_mark_on_last_column(text: str, mode: str) -> None:
    term = ANSITerminal(2, 2)
    term.write(mode + text)
    term.write("\u0301")
    assert lines(term) == [text + "\u0301", "  "]
    assert (term.col, term.row) == (1, 0)
    term.write("X")
    if mode:
        assert lines(term) == [("a" if text == "ab" else " ") + "X", "  "]
    else:
        assert lines(term) == [text + "\u0301", "X "]


def test_disabled_wrap_keeps_cursor_on_last_cell_after_resize() -> None:
    term = ANSITerminal(2, 1)
    term.write("\x1b[?7lab")
    term.resize(3, 1)
    term.write("X")
    assert lines(term) == ["aX "]


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ("abc界X", ["abc ", "界X "]),
        ("ab界X", ["ab界", "X   "]),
        ("\x1b[?7labc界", ["abc ", "    "]),
        ("a界b\x1b[2GX", ["aX b", "    "]),
        ("a界b\x1b[3GX", ["a Xb", "    "]),
        ("a界\bX", ["a X ", "    "]),
        ("界界\x1b[2G界", [" 界 ", "    "]),
        ("a界b\x1b[3G\x1b[K", ["a   ", "    "]),
        ("a界b\x1b[2G\x1b[1K", ["   b", "    "]),
    ],
)
def test_wide_character_edits(data: str, expected: list[str]) -> None:
    term = ANSITerminal(4, 2)
    term.write(data)
    assert lines(term) == expected


def test_wide_characters_during_scroll_and_resize() -> None:
    term = ANSITerminal(3, 1, scrollback=1)
    term.write("a界\u0301b界")
    assert [c.value for c in term.scroll_buffer[0] if c] == ["a", "界\u0301", ""]
    term.resize(2, 1)
    assert lines(term) == ["b "]
    term.resize(1, 1)
    term.write("界")
    assert lines(term) == ["b"]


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
            [
                "X",
                "界",
                "\u0301",
                "\t",
                "\b",
                "\r",
                "\n",
                "\x1b[1K",
                "\x1b[1J",
                "\x1b[999;0H",
                "\x1b[2C",
            ]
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
        for row in term.screen:
            values = [c.value if c else " " for c in row]
            assert values[0] and not values[-1].startswith("界")
            for left, right in pairwise(values):
                assert left.startswith("界") == (right == "")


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
