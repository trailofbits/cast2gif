import pytest
from hypothesis import given
from hypothesis import strategies as st

from cast2gif.screen import CGAColor
from cast2gif.terminal import ANSITerminal, InfiniteWidthTerminal


def test_split_ansi_write() -> None:
    term = ANSITerminal(5, 2)
    term.write("x&\x1b[9")
    term.write("1;104my\x1b[0m")
    first, second, third = term.screen[0][:3]
    assert first is not None and first.value == "x"
    assert second is not None and second.value == "&"
    assert third is not None and third.value == "y"
    assert (third.foreground, third.background) == (CGAColor.LIGHT_RED, CGAColor.LIGHT_BLUE)
    assert term.foreground == CGAColor.GRAY


def test_auto_width_honors_positioning() -> None:
    term = InfiniteWidthTerminal()
    term.write("a\x1b[3Cbc\b\nx")
    assert term.maximum_width == 6


def test_split_controls_skip_unsupported_payloads() -> None:
    controls = (
        "\x1b[?1h\x1b[?1l\x1b[?2004h\x1b[?12l"
        "\x1b[6n\x1b[22;0;0t\x1b[!p\x1b[123~"
        "\x1b=\x1b>\x1b(B\x1b%G"
        "\x1bP1;2|payload\x1b\\\x1b]title\x07\x1b]title\x1b\\"
        "\x1b_ignored\x1b\\\x1b^secret\x1b\\\x1bXtext\x1b\\"
        "\x90hidden\x9c\x9dtitle\x9c\x9b?1h"
    )
    for term in (ANSITerminal(3, 2), InfiniteWidthTerminal()):
        for char in f"A{controls}B":
            term.write(char)
        assert (term.col, term.row) == (2, 0)
        if isinstance(term, InfiniteWidthTerminal):
            assert term.maximum_width == 2
        else:
            a, b = term.screen[0][:2]
            assert a is not None and a.value == "A"
            assert b is not None and b.value == "B"


def test_oversized_or_interrupted_controls() -> None:
    term = ANSITerminal(6, 2)
    term.write("\x1b[" + "1;" * 5000 + "31mA")
    term.write("\x1b[999\x18B\x1bPunused\x1aC\x1b[3\x1b[32mD")
    assert [c.value for c in term.screen[0] if c] == list("ABCD")
    assert [c.foreground for c in term.screen[0] if c] == [CGAColor.GRAY] * 3 + [CGAColor.GREEN]


def test_cursor_modes_and_saved_position() -> None:
    term = ANSITerminal(4, 2)
    term.write("ab\x1b7\x1b[?1;25;7l")
    assert term.hide_cursor
    term.write("cdefg")
    assert (term.col, term.row) == (3, 0)
    term.write("\x1b8X\x1b[?25;7h")
    assert not term.hide_cursor
    assert [c.value for c in term.screen[0] if c] == list("abXg")
    term.write("AB")
    assert (term.col, term.row) == (1, 1)


def test_scrolling_controls() -> None:
    term = ANSITerminal(3, 3)
    term.write("a\r\nb\r\nc\x1b[S\x1b[T")
    assert [row[0].value if row[0] else None for row in term.screen] == [None, "b", "c"]
    term.write("\x1b[999T")
    assert all(not any(row) for row in term.screen)


def test_scroll_region_preserves_surrounding_lines() -> None:
    term = ANSITerminal(2, 4, scrollback=None)
    term.write("a\r\nb\r\nc\r\nd\x1b[2;3r\x1b[3;1H\x1bD")
    assert [row[0].value if row[0] else None for row in term.screen] == ["a", "c", None, "d"]
    term.write("\x1b[2;1H\x1bM")
    assert [row[0].value if row[0] else None for row in term.screen] == ["a", None, "c", "d"]
    assert term.scroll_buffer == []


def test_automatic_width_measures_both_buffers() -> None:
    term = InfiniteWidthTerminal()
    term.write("abc\x1b[?1049h123456\x1b[?1049ld")
    assert term.maximum_width == 6
    assert term.col == 4


def test_sgr_resets_and_bright_colors() -> None:
    term = ANSITerminal(12, 1)
    term.write("\x1b[1;31;104mA\x1b[22;42mB\x1b[1;39;49mC\x1b[91;22mD\x1b[32mE\x1b[mF")
    assert [(c.foreground, c.background) for c in term.screen[0] if c] == [
        (CGAColor.LIGHT_RED, CGAColor.LIGHT_BLUE),
        (CGAColor.RED, CGAColor.GREEN),
        (CGAColor.WHITE, CGAColor.BLACK),
        (CGAColor.LIGHT_RED, CGAColor.BLACK),
        (CGAColor.GREEN, CGAColor.BLACK),
        (CGAColor.GRAY, CGAColor.BLACK),
    ]


def test_extended_colors_do_not_reinterpret_components_as_attributes() -> None:
    term = ANSITerminal(8, 1)
    term.write("\x1b[32;41mA\x1b[38;5;130mB\x1b[48;2;0;7;1mC\x1b[38:2::5:1:0mD")
    term.write("\x1b[38;5;9;49mE")
    assert [(c.foreground, c.background) for c in term.screen[0] if c] == [
        (CGAColor.GREEN, CGAColor.RED),
        (CGAColor.GREEN, CGAColor.RED),
        (CGAColor.GREEN, (0, 7, 1)),
        ((5, 1, 0), (0, 7, 1)),
        (CGAColor.LIGHT_RED, CGAColor.BLACK),
    ]
    assert all(not c.attr for c in term.screen[0] if c)


@given(st.integers(0, 255), st.integers(0, 255), st.integers(0, 255))
def test_split_rgb_channels(r: int, g: int, b: int) -> None:
    term = ANSITerminal(4, 1)
    for char in f"\x1b[1;38;2;{r};{g};{b};48:2:{b}:{g}:{r}mA\x1b[22mB":
        term.write(char)
    colors = [(c.foreground, c.background) for c in term.screen[0] if c]
    assert colors == [((r, g, b), (b, g, r))] * 2


def test_rgb_restoration_and_resets() -> None:
    term = ANSITerminal(6, 1)
    term.write("\x1b[38:2::1:2:3;48;2;255;0;4mA\x1b[?1049h\x1b[31;42mZ\x1b[?1049lB")
    term.write("\x1b[39mC\x1b[38;2;1;2;3;49mD\x1b[48:2:0:255:0:4mE\x1b[0mF")
    assert [(c.foreground, c.background) for c in term.screen[0] if c] == [
        ((1, 2, 3), (255, 0, 4)),
        ((1, 2, 3), (255, 0, 4)),
        (CGAColor.GRAY, (255, 0, 4)),
        ((1, 2, 3), CGAColor.BLACK),
        ((1, 2, 3), (255, 0, 4)),
        (CGAColor.GRAY, CGAColor.BLACK),
    ]


@pytest.mark.parametrize(
    "payload",
    [
        "38;2;7;1",
        "48;2;0;;7",
        "38;2;256;7;0",
        "48:2::0:7:999",
        "38:2::1:7",
        "48:2:?:31:7:0",
        "38:2::1:2:3:4",
        "58;2;1;7;0",
        "58;5;1",
        "58:2::1:7:0",
    ],
)
def test_invalid_or_unsupported_rgb_does_not_change_style(payload: str) -> None:
    term = ANSITerminal(4, 1)
    term.write(f"\x1b[32;41m\x1b[{payload}mX")
    assert (term.foreground, term.background) == (CGAColor.GREEN, CGAColor.RED)
    assert not term.attr
    assert term.col == 1


def test_terminal_reset_restores_defaults() -> None:
    term = ANSITerminal(3, 2)
    term.write("old\x1b[?25l\x1b[31;47;7;1m\x1bcX")
    assert not term.hide_cursor
    assert term.foreground == CGAColor.GRAY
    assert term.background == CGAColor.BLACK
    assert not term.attr
    assert [c.value for c in term.screen[0] if c] == ["X"]
