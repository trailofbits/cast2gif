import argparse
import math
import os
import shutil
import sys
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path
from tempfile import mkstemp
from typing import BinaryIO, cast

from fontTools.ttLib import TTLibError

from cast2gif import __version_name__
from cast2gif.asciicast import AsciiCast
from cast2gif.fonts import FontCollection
from cast2gif.recording import (
    AutoTerminalSize,
    InheritedTerminalSize,
    TerminalRecording,
    TerminalSize,
)


class StatusLogger:
    """Write rendering progress to stderr."""

    def __init__(self, width: int | None = None) -> None:
        self.last_percent = -1.0
        self.width = max(width or shutil.get_terminal_size().columns, 30)

    def log_frame(self, frame: int, num_frames: int) -> None:
        percent = round(100 * frame / max(1, num_frames), 1)
        if percent <= self.last_percent:
            return
        width = self.width - 2
        filled = round(width * percent / 100)
        label = f"{percent:.1f}%"
        start = (width - len(label)) // 2
        bar = "=" * filled + "-" * (width - filled)
        sys.stderr.write(f"\r[{bar[:start]}{label}{bar[start + len(label) :]}]")
        sys.stderr.flush()
        self.last_percent = percent

    def clear(self) -> None:
        sys.stderr.write(f"\r{' ' * self.width}\r")
        sys.stderr.flush()


def _positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Convert terminal recordings to animated GIFs")
    parser.add_argument("-v", "--version", action="version", version=__version_name__)
    parser.add_argument("ASCIICAST", nargs="?", help="asciicast v2 or v3 file or '-' for stdin")
    parser.add_argument(
        "--exec", "-c", nargs=argparse.REMAINDER, help="Run the following command and arguments"
    )
    parser.add_argument(
        "--ignore-nonzero-exits",
        action="store_true",
        help="Return success after saving the image even if the command failed",
    )
    parser.add_argument("--hide-prompt", action="store_true", help="Omit the command prompt")
    parser.add_argument("--ps1", help="Set the command prompt (default $PS1 or a green '$ ')")
    parser.add_argument("-o", "--output", help="Output path or '-' for stdout")
    parser.add_argument("--force", action="store_true", help="Overwrite an existing output file")
    parser.add_argument("--screenshot", "-sc", action="store_true", help="Render a PNG screenshot")
    parser.add_argument("--font", action="append", help="Font path. Repeat to supply fallbacks")
    parser.add_argument(
        "-s", "--font-size", type=_positive, default=12, help="Font size (default 12)"
    )
    parser.add_argument(
        "--fps", type=_positive, help="Group updates at 1–100 fps (default recording timing)"
    )
    parser.add_argument(
        "--idle-time-limit",
        type=float,
        help="Override the recording idle limit in seconds (0 disables it)",
    )
    parser.add_argument("--loop", type=int, default=0, help="Loop count (default 0 for infinite)")
    parser.add_argument("--quiet", action="store_true", help="Suppress progress and warnings")
    parser.add_argument("--width", type=_positive, help="Set the number of columns")
    parser.add_argument("--height", type=_positive, help="Set the number of rows")
    parser.add_argument(
        "--auto-size", action="store_true", help="Fit all lines, overriding --width"
    )
    return parser


def _font(args: argparse.Namespace) -> FontCollection:
    if args.font:
        fonts = FontCollection(size=args.font_size)
        for path in args.font:
            try:
                fonts.add(path)
            except (OSError, TTLibError) as exc:
                raise ValueError(f"Cannot load font {path}: {exc}") from exc
        return fonts
    directory = Path(__file__).parent / "fonts"
    return FontCollection(
        directory / "FiraCode" / "Fira Code Regular Nerd Font Complete Mono.otf",
        directory / "Hack" / "Hack Regular Nerd Font Complete Mono.ttf",
        directory / "SourceCodePro" / "SourceCodePro-Regular.ttf",
        size=args.font_size,
    )


def _load(args: argparse.Namespace) -> TerminalRecording:
    size: TerminalSize
    if args.auto_size:
        size = AutoTerminalSize(height=args.height)
    else:
        size = InheritedTerminalSize(width=args.width, height=args.height)
    if args.exec:
        ps1 = args.ps1 if args.ps1 is not None else os.getenv("PS1", "\x1b[32m$\x1b[0m ")
        return TerminalRecording.record(
            args.exec,
            ps1=None if args.hide_prompt else ps1,
            terminal_size=size,
            echo=args.output != "-",
        )
    if args.ASCIICAST == "-":
        return AsciiCast.load(sys.stdin.buffer, terminal_size=size)
    with open(args.ASCIICAST, "rb") as stream:
        return AsciiCast.load(stream, terminal_size=size)


def _render(
    args: argparse.Namespace, recording: TerminalRecording, output: BinaryIO, font: FontCollection
) -> None:
    status = StatusLogger() if sys.stderr.isatty() and not args.quiet else None

    def progress(current: int, total: int) -> None:
        if status is not None:
            status.log_frame(current, total)

    try:
        if args.screenshot:
            recording.screenshot(output, font, progress)
        else:
            recording.render(
                output,
                font,
                fps=args.fps,
                idle_time_limit=args.idle_time_limit,
                loop=args.loop,
                frame_callback=progress,
            )
    finally:
        if status is not None:
            status.clear()


def _validate_output(args: argparse.Namespace, path: Path) -> None:
    if not os.path.lexists(path):
        return
    if not args.force:
        raise ValueError(f"Output file {path} already exists. Use --force to overwrite it.")
    if not path.is_file():
        raise ValueError(f"Output {path} must be a regular file.")
    if args.ASCIICAST not in (None, "-") and path.samefile(args.ASCIICAST):
        raise ValueError(f"Output {path} is also the input. Choose another destination.")


@contextmanager
def _destination(args: argparse.Namespace) -> Generator[BinaryIO]:
    if args.output == "-":
        stream = cast(BinaryIO, sys.stdout.buffer)
        yield stream
        stream.flush()
        return
    path = Path(args.output)
    _validate_output(args, path)
    descriptor, name = mkstemp(dir=path.parent)
    staged = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as temporary:
            yield temporary
        if args.force:
            staged.replace(path)
        else:
            os.link(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def _check_arguments(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    if args.fps is not None and args.fps > 100:
        parser.error("--fps cannot exceed 100 for GIF output")
    if not 0 <= args.loop <= 65535:
        parser.error("--loop must be between 0 and 65535")
    idle = args.idle_time_limit
    if idle is not None and (not math.isfinite(idle) or idle < 0):
        parser.error("--idle-time-limit must be a finite, nonnegative number")
    if args.exec == []:
        parser.error("--exec requires a command")
    if args.ignore_nonzero_exits and not args.exec:
        parser.error("--ignore-nonzero-exits requires --exec")
    if args.ASCIICAST is not None and args.exec:
        parser.error("choose either a recording or --exec")


def _command_status(args: argparse.Namespace, recording: TerminalRecording) -> int:
    result = recording.return_value
    if not args.exec or result is None or result == 0:
        return 0
    if not args.quiet:
        if result < 0:
            sys.stderr.write(f"Warning: command terminated by signal {-result}\n")
        else:
            sys.stderr.write(f"Warning: command exited with status {result}\n")
    if args.ignore_nonzero_exits:
        return 0
    return 128 - result if result < 0 else result


def main(argv: Sequence[str] | None = None) -> int:
    """Convert a terminal recording using arguments including the program name."""
    parser = _parser()
    args = parser.parse_args((sys.argv if argv is None else argv)[1:])
    _check_arguments(args, parser)
    if args.ASCIICAST is None and not args.exec:
        if sys.stdin.isatty():
            parser.error("provide a recording or use --exec")
        args.ASCIICAST = "-"
    if args.output is None:
        suffix = ".png" if args.screenshot else ".gif"
        args.output = "-" if args.ASCIICAST == "-" else (args.ASCIICAST or "cast2gif") + suffix
    try:
        with _destination(args) as output:
            font = _font(args)
            recording = _load(args)
            _render(args, recording, output, font)
    except KeyboardInterrupt:
        parser.exit(130, "cast2gif: interrupted\n")
    except (OSError, OverflowError, ValueError, TTLibError) as exc:
        parser.exit(1, f"cast2gif: {exc}\n")
    if args.output != "-" and sys.stderr.isatty() and not args.quiet:
        sys.stderr.write(f"Saved recording to {args.output}\n")
    return _command_status(args, recording)


if __name__ == "__main__":
    raise SystemExit(main())
