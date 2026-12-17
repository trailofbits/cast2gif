# Cast2Gif

Cast2Gif renders asciicast terminal recordings as animated GIFs or screenshots.
You can also record a command directly without installing asciinema.

## Install

Use Python 3.13 or later on Linux or macOS. From the repository root,
[install uv](https://docs.astral.sh/uv/getting-started/installation/) and run

```sh
uv tool install .
cast2gif --version
```

To work from a checkout, run `uv sync --locked --all-groups` and use
`uv run cast2gif` for the commands below.

## Usage

Convert an [asciicast v2](https://docs.asciinema.org/manual/asciicast/v2/) or
[asciicast v3](https://docs.asciinema.org/manual/asciicast/v3/) file, or pipe a recording
through stdin.

```sh
cast2gif demo.cast
cast2gif --screenshot demo.cast
cast2gif - < demo.cast > demo.gif
```

The first two commands create `demo.cast.gif` and `demo.cast.png`. A screenshot includes
scrollback. Piped input defaults to binary stdout. Use `-o` to choose a file or `-o -` for
stdout. Use `--force` to replace an existing output file after conversion succeeds.

GIF playback uses the recording's timing and idle limit. Use `--idle-time-limit 2` to
shorten pauses to two seconds or `--idle-time-limit 0` to keep all pauses. Use `--fps` to
group updates at a rate of 1 to 100 frames per second. GIF delays have 10 ms precision.

Cast2Gif uses the recording's terminal theme when present. An eight-color palette
reuses its colors for bright text and backgrounds. ANSI 24-bit colors override the
palette until the application selects another color or resets it. GIFs approximate
colors that don't fit in a frame's palette.

Cast2Gif replays terminal resizes on a canvas large enough for the widest and tallest
recorded sizes. Use `--width` or `--height` to fix each dimension independently. Use
`--auto-size` to fit the output text, overriding `--width`. Reduce the dimensions or
font size if output exceeds 64 million pixels or GIF dimensions exceed 65,535 pixels.
Cast2Gif limits terminal grids to two million cells.

Replay and automatic sizing count wide characters as two columns and keep combining
marks with the preceding glyph. Use `--font` repeatedly to select fallback fonts in
order. By default, Cast2Gif tries Fira Code, Hack, and Source Code Pro. For text such
as Chinese characters, supply a font that covers those glyphs. Run `cast2gif --help`
for the full list of options.

## Record a command

Place all Cast2Gif options before `--exec` or `-c`. Everything that follows belongs to the
command. Cast2Gif runs the executable directly in a pseudoterminal. Use `--hide-prompt` to
omit the command line from the image, or set the prompt with `--ps1`.

```sh
cast2gif --screenshot --output ls.png --exec ls -l
cast2gif --hide-prompt -o - --exec python --version > version.gif
cast2gif --ignore-nonzero-exits --exec git diff --exit-code
```

The default destination is `cast2gif.gif` or `cast2gif.png` for a screenshot. When you save to
a file, Cast2Gif also shows live command output. With `-o -`, stdout contains only the image.
Interactive input uses normal terminal echo. Cast2Gif disables echo for redirected input
so that the recording includes only what the command prints.

If the command fails, Cast2Gif still saves the image, warns on stderr, and returns the
command's exit code. If a signal ends the command, the exit code is 128 plus the signal number.
Use `--quiet` to suppress warnings and progress. Use `--ignore-nonzero-exits` to return success
after saving the image. This option keeps the warning and still reports errors when the
command cannot start or the conversion fails.

## Development

```sh
uv sync --locked --all-groups
uv run prek install
uv run prek run --all-files
uv run pytest -q
uv build --no-sources
```

See [the contributor instructions](AGENTS.md) for the code layout and testing expectations.

## License

Cast2Gif is licensed and distributed under the [AGPLv3](LICENSE) license.
[Contact us](mailto:opensource@trailofbits.com) to request an exception.

Cast2Gif includes these fonts under their respective licenses.

- **Fira Code Nerd Font**: Copyright © 2014, The Fira Code Project Authors and distributed under the
  [SIL Open Font License, Version 1.1](cast2gif/fonts/FiraCode/LICENSE)
- **Hack Nerd Font**: Copyright © 2018, Source Foundry Authors and distributed under the
  [MIT License](cast2gif/fonts/Hack/LICENSE.md)
- **Adobe Source Code Pro** (copyright © 2010, 2012 Adobe Systems Incorporated) uses the
  [SIL Open Font License, Version 1.1](cast2gif/fonts/SourceCodePro/OFL.txt)
