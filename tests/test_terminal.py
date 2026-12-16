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
