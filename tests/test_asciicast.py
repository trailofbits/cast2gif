import json

import pytest
from hypothesis import given
from hypothesis import strategies as st

from cast2gif.asciicast import AsciiCast
from cast2gif.recording import AutoTerminalSize, InheritedTerminalSize, TerminalOutput

V2 = '{"version":2,"width":80,"height":24}'
V3 = '{"version":3,"term":{"cols":50,"rows":10}}'


@pytest.mark.parametrize(("version", "field"), [(2, "theme"), (3, "term.theme")])
@pytest.mark.parametrize(
    ("theme", "suffix"),
    [
        (None, ""),
        ([], ""),
        ({}, ".fg"),
        ({"fg": "123456"}, ".fg"),
        ({"fg": "#123456", "bg": "#abc"}, ".bg"),
        ({"fg": "#123456", "bg": None}, ".bg"),
        ({"fg": "#123456", "bg": "#abcdef"}, ".palette"),
        ({"fg": "#123456", "bg": "#abcdef", "palette": []}, ".palette"),
        ({"fg": "#123456", "bg": "#abcdef", "palette": "#123456:" * 8}, ".palette"),
        ({"fg": "#123456", "bg": "#abcdef", "palette": "#123456:" * 7 + "#xyzxyz"}, ".palette"),
    ],
)
def test_invalid_theme_reports_field(version: int, field: str, theme: object, suffix: str) -> None:
    header = json.loads(V2 if version == 2 else V3)
    target = header if version == 2 else header["term"]
    target["theme"] = theme
    with pytest.raises(ValueError, match=f"line 1: {field}{suffix}"):
        AsciiCast.load(json.dumps(header))


def test_casts_have_independent_dimensions() -> None:
    first = AsciiCast.load(V2)
    second = AsciiCast.load(b'{"version":2,"width":50,"height":10}')
    assert (first.size.width, first.size.height) == (80, 24)
    assert (second.size.width, second.size.height) == (50, 10)


def test_v3_elapsed_time_and_metadata() -> None:
    cast = AsciiCast.load(
        [
            V3,
            "# note",
            '[0.1,"o","a"]',
            '[0.4,"i","secret"]',
            '[1,"m","end"]',
            '[1,"r","80x24"]',
            '[1,"o","b"]',
            '[1,"x","42"]',
        ]
    )
    assert (cast.size.width, cast.size.height) == (50, 10)
    assert cast.metadata == json.loads(V3)
    assert cast.return_value == 42
    assert cast.duration == 4.5
    assert [event.time for event in cast.events] == [0.1, 2.5, 3.5]
    assert [e.data for e in cast.events if isinstance(e, TerminalOutput)] == ["a", "b"]


def test_override_and_auto_size() -> None:
    size = InheritedTerminalSize(width=8)
    assert AsciiCast.load(V2, size).size.width == 8
    assert AsciiCast.load(V3, size).size.height == 10
    assert AsciiCast.load(V3, InheritedTerminalSize(height=9)).size.height == 9
    automatic = AsciiCast.load(V3 + '\n[0,"o","abc"]', AutoTerminalSize())
    assert (automatic.size.width, automatic.size.height) == (3, 10)


def test_v2_absolute_times_and_unknown_events() -> None:
    cast = AsciiCast.load(
        [
            b'{"version":2,"width":1,"height":1,"idle_time_limit":2,"duration":9}',
            b'[1,"o","abc"]',
            b'[1.5,"other",{}]',
            b'[2,"o","def"]',
        ]
    )
    assert [e.time for e in cast.events] == [1, 2]
    assert cast.idle_time_limit == 2
    assert cast.duration == 9


@given(st.lists(st.integers(0, 50), max_size=15), st.text())
def test_v3_deltas_are_equivalent_to_absolute_times(deltas: list[int], text: str) -> None:
    lines = [json.dumps([delta, "o", text], ensure_ascii=False) for delta in deltas]
    cast = AsciiCast.load("\n".join([V3, *lines]))
    assert [e.time for e in cast.events] == [sum(deltas[: i + 1]) for i in range(len(deltas))]
    assert all(isinstance(e, TerminalOutput) and e.data == text for e in cast.events)


@pytest.mark.parametrize(
    ("source", "line"),
    [
        ("", 1),
        ("[]", 1),
        ("not json", 1),
        ("{}", 1),
        ('{"version":1}', 1),
        ('{"version":3,"term":[]}', 1),
        ('{"version":2,"width":0,"height":5}', 1),
        (V2.replace("80", "true"), 1),
        (V2[:-1] + ',"idle_time_limit":-1}', 1),
        (V2 + "\n[0]", 2),
        (V2 + '\n[0,"o",7]', 2),
        (V2 + '\n[-1,"o","a"]', 2),
        (V3 + '\n[NaN,"o","a"]', 2),
        (V2 + '\n[1,"i","a"]\n[0,"o","a"]', 3),
        (V3 + '\n[0,"r","1x0"]', 2),
        (V3 + '\n[0,"r","abc"]', 2),
        (V3 + '\n[0,"x","foo"]', 2),
        (V3 + '\n[0,2,"o"]', 2),
        (V3.encode() + b"\n\xff", 2),
        (V2 + '\n[0,"o","\\ud800"]', 2),
    ],
)
def test_invalid_data_reports_line(source: bytes | str, line: int) -> None:
    with pytest.raises(ValueError, match=f"line {line}"):
        AsciiCast.load(source)
