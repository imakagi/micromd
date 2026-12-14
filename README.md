# micromd

GitHub-style Markdown in your terminal. Colors, tables, syntax-highlighted code, task lists,
`> [!NOTE]` alerts, clickable links, and inline images (true-color half-block pixels).

```
micromd README.md
micromd https://github.com/imakagi/micromd        # fetches the repo README, images included
cat notes.md | micromd
```

## Install

```
git clone https://github.com/imakagi/micromd.git && cd micromd && ./install.sh
```

Installs `micromd` to `~/.local/bin` (or `/usr/local/bin` as root) and sets up Pillow in a private venv
for images. Uninstall with `./install.sh --uninstall`.

## Options

| flag | what |
|---|---|
| `-w N` | content width (default: terminal width, max 110) |
| `--no-images` | skip image fetching/rendering |
| `--no-pager` | print straight to stdout |
| `--light` / `--dark` | theme (auto-detected via `COLORFGBG`, or `MICROMD_THEME=light`) |
| `--256` | 256-color palette (auto when truecolor isn't detected) |
| `--color` | keep colors when piping |
| `--img-width N` / `--img-height N` | cap image size (cols / rows) |
| `--debug` | print image fetch/decode errors to stderr |

Output longer than the screen opens in `less -R`. Piped output is plain text.
Remote images are cached in `~/.cache/micromd`. SVG images and badges (shields.io etc.) show as `[alt]` chips.
