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

Convert an asciicast v2 file or pipe a recording through stdin.

```sh
cast2gif demo.cast
cast2gif - < demo.cast > demo.gif
```

The first command creates `demo.cast.gif`. Use `-o` to choose a destination,
`--force` to overwrite an existing file, or `--screenshot` to capture a still image.

To save a screenshot of a command, place all Cast2Gif options before `--exec`.
Everything that follows it belongs to the command.

```sh
cast2gif --screenshot --output ls.png --exec ls -l
```

Use `--font` repeatedly to select fallback fonts in order. By default, Cast2Gif
tries Fira Code, Hack, and Source Code Pro. Run `cast2gif --help` for the full
list of options.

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
