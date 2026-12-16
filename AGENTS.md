# Cast2Gif contributor instructions

## Set up and verify changes

Use Python 3.13 for development. Keep the package compatible with the Python versions in CI on
Linux and macOS. Create a separate environment in each Git worktree.

- Run `uv sync --locked --all-groups`. Install the shared hooks once with `uv run prek install`
  in the main checkout before starting parallel work.
- Run `uv run --locked pytest -q tests/test_<module>.py` for affected behavior. Use
  `uv run --locked pytest -q` for integration checks.
- Run `uv run --locked ruff format --check`, `uv run --locked ruff check`, and
  `uv run --locked ty check`. Resolve all diagnostics. Keep functions small and typed, use
  absolute imports, and wrap lines at 100 characters.
- Run `uv run --locked prek run` before every commit. Commit incrementally, with one logical
  change and its regression tests per commit. Use imperative subjects of at most 72 characters.
- Run `uv build --no-sources` for packaging changes. Test the wheel in a clean environment
  outside the source tree. Verify the command, fonts, and licenses.
- Pin dependencies in `pyproject.toml`, refresh `uv.lock` with `uv lock`, and commit both files.
  Respect the seven-day publication delay. Pin actions by SHA with version comments, and run
  `actionlint` and `zizmor` after editing workflows.

## Preserve behavior

- `cast2gif/__main__.py` owns argument parsing and streams. Keep diagnostics on stderr and
  binary image bytes on stdout when requested. Test both command entry points.
- `asciicast.py` parses recordings. Test synthetic JSON lines, including fragmented output,
  without storing sensitive terminal sessions in the repository.
- `recording.py` timestamps output with monotonic elapsed seconds and schedules rendering.
  Never execute commands from recording metadata.
- `_pty.py` starts the child, relays terminal bytes, restores the caller's terminal, and reaps
  the child. Test real PTYs on Linux and macOS. Distinguish startup errors from a recorded
  command's exit status. Publish the image before propagating that status.
- `gif.py` rounds elapsed times to centiseconds and streams changed image regions. Test both
  decoded frame durations and peak memory on repeated updates. Keep large samples out of Git.
- `terminal.py` processes control sequences across writes. `screen.py` manages the grid,
  cursor, scrollback, and drawing. Keep dimensions positive, rows fixed-width, and the cursor
  inside the active screen. Exercise these invariants with property tests.
- `fonts.py` selects glyphs in fallback order. Preserve font files and their licenses together
  under `cast2gif/fonts/`. Decode generated images to check dimensions, content, and timing
  instead of comparing compressed bytes or platform-specific glyph rasters.
