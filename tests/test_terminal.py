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
    for c in term.screen[0][:4]:
        assert c is not None
        assert c.foreground == CGAColor.GREEN and c.background == CGAColor.RED
        assert not c.attr
    last = term.screen[0][4]
    assert last is not None
    assert last.foreground == CGAColor.LIGHT_RED and last.background == CGAColor.BLACK


def test_terminal_reset_restores_defaults() -> None:
    term = ANSITerminal(3, 2)
    term.write("old\x1b[?25l\x1b[31;47;7;1m\x1bcX")
    assert not term.hide_cursor
    assert term.foreground == CGAColor.GRAY
    assert term.background == CGAColor.BLACK
    assert not term.attr
    assert [c.value for c in term.screen[0] if c] == ["X"]
