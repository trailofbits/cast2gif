import argparse
import os
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import BinaryIO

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


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Convert terminal recordings to animated GIFs")
    parser.add_argument("-v", "--version", action="version", version=__version_name__)
    parser.add_argument("ASCIICAST", nargs="?", help="asciicast v2 file or '-' for stdin")
    parser.add_argument(
        "--exec", "-c", nargs=argparse.REMAINDER, help="Run the following command and arguments"
    )
    parser.add_argument("--hide-prompt", action="store_true", help="Omit the command prompt")
    parser.add_argument("--ps1", help="Set the command prompt (default $PS1 or a green '$ ')")
    parser.add_argument("-o", "--output", help="Output path or '-' for stdout")
    parser.add_argument("--force", action="store_true", help="Overwrite an existing output file")
    parser.add_argument("--screenshot", "-sc", action="store_true", help="Render a screenshot")
    parser.add_argument("--font", action="append", help="Font path. Repeat to supply fallbacks")
    parser.add_argument("-s", "--font-size", type=int, default=12, help="Font size (default 12)")
    parser.add_argument("--fps", type=int, help="Frames per second (default automatic)")
    parser.add_argument("--idle-time-limit", type=float, help="Maximum idle time in seconds")
    parser.add_argument("--loop", type=int, default=0, help="Loop count (default 0 for infinite)")
    parser.add_argument("--quiet", action="store_true", help="Suppress progress and warnings")
    parser.add_argument("--width", type=int, help="Set the number of columns")
    parser.add_argument("--height", type=int, help="Set the number of rows")
    parser.add_argument(
        "--auto-size", action="store_true", help="Fit all lines, overriding --width"
    )
    return parser


def _font(args: argparse.Namespace) -> FontCollection:
    if args.font:
        return FontCollection(*args.font, size=args.font_size)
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
        size = AutoTerminalSize()
    else:
        size = InheritedTerminalSize(width=args.width, height=args.height)
    if args.exec:
        ps1 = args.ps1 if args.ps1 is not None else os.getenv("PS1", "\x1b[32m$\x1b[0m ")
        recording = TerminalRecording.record(
            args.exec, ps1=None if args.hide_prompt else ps1, terminal_size=size
        )
        if recording.return_value != 0 and not args.quiet:
            sys.stderr.write(f"Warning: command exited with status {recording.return_value}\n")
        return recording
    if args.ASCIICAST == "-":
        return AsciiCast.load(sys.stdin, terminal_size=size)
    return AsciiCast.load(Path(args.ASCIICAST).read_bytes(), terminal_size=size)


def _render(args: argparse.Namespace, recording: TerminalRecording, output: BinaryIO) -> None:
    font = _font(args)
    status = StatusLogger() if sys.stderr.isatty() and not args.quiet else None

    def progress(current: int, total: int) -> None:
        if status is not None:
            status.log_frame(current, total)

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
    if status is not None:
        status.clear()
        if not output.isatty():
            sys.stderr.write(f"Saved recording to {output.name}\n")


def main(argv: Sequence[str] | None = None) -> None:
    """Convert a terminal recording using arguments including the program name."""
    parser = _parser()
    args = parser.parse_args((sys.argv if argv is None else argv)[1:])
    if args.exec == []:
        parser.error("--exec requires a command")
    if args.ASCIICAST is not None and args.exec:
        parser.error("choose either a recording or --exec")
    if args.ASCIICAST is None and not args.exec:
        if sys.stdin.isatty():
            parser.error("provide a recording or use --exec")
        args.ASCIICAST = "-"
    if args.output is None:
        suffix = ".png" if args.screenshot else ".gif"
        args.output = "-" if args.ASCIICAST == "-" else (args.ASCIICAST or "cast2gif") + suffix
    recording = _load(args)
    if args.output == "-":
        _render(args, recording, sys.stdout.buffer)
        return
    try:
        with open(args.output, "wb" if args.force else "xb") as output:
            _render(args, recording, output)
    except FileExistsError:
        parser.error(f"output file {args.output} already exists. Use --force to overwrite it")


if __name__ == "__main__":
    main()
