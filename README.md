# Dungeon Crawl Character Builder

[![CI](https://github.com/PaulWRoberts/osr-builder/actions/workflows/ci.yml/badge.svg)](https://github.com/PaulWRoberts/osr-builder/actions/workflows/ci.yml)

*An unofficial character builder for Old-School Essentials.*
Try it at **[builder.dungeoncrawl.quest](https://builder.dungeoncrawl.quest)**.

This repository is a license-clean copy of a private repository that has the
full history: the code, and the game data with the books' text taken out. A
daily pull request refreshes it, which is why its history is short.

**Requires Old-School Essentials.** This app names the classes, races,
spells, items, monsters and rules of the Old-School Essentials books, with
their numbers and page references, but holds none of the books' text: every
description points to the book and page where you can read it.

Roll up a character in a step-by-step wizard, then play from a sheet that
tracks hit points, XP and levelling, spells, equipment and encumbrance,
retainers, strongholds and more, with every number derived from the rules and
the options your table uses.

## Quick start

You need Python 3.11+ and Node.js 22.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[web,dev]"
npm --prefix frontend install
npm --prefix frontend run build
.venv/bin/python -m uvicorn aose.web.app:app --reload
```

Then open <http://localhost:8000>. On Windows, use `.venv\Scripts\python.exe`
in place of `.venv/bin/python`.

## Documentation

- [`AGENTS.md`](AGENTS.md): commands, conventions and where things live.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): how each subsystem works.
- [`docs/STYLE-GUIDE.md`](docs/STYLE-GUIDE.md): the sheet's design system.

## Tests

```bash
.venv/bin/python -m playwright install chromium
.venv/bin/python -m pytest tests/ -q -n auto
```

The suite here is the private repository's suite minus what this copy can't
run: tests that quote the books (the golden sheet snapshots among them) are
left out, and tests that need a game pack this copy doesn't ship are listed in
[`tests/private_only.txt`](tests/private_only.txt) and skipped. CI runs it on
every pull request. The design notes stay in the private repository.

## License and game content

The application's code is released under the [MIT License](LICENSE). The MIT
License does not cover any Old-School Essentials material in any file: the
names of classes, races, spells, items, monsters, demon lords, places and
other terms, the game data in `data/`, or the example characters in
`examples/`. That material belongs to Necrotic Gnome and is used under the
Old-School Essentials Third-Party License; it is not open content.

Old-School Essentials is a trademark of Necrotic Gnome. The trademark and
Old-School Essentials logo are used with permission of Necrotic Gnome, under
license. This is an independent product not affiliated with Necrotic Gnome.
