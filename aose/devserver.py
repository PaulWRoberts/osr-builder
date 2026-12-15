"""Run the app in hosted (signed-in) mode on this machine, for trying hosted-only UI.

    .venv\\Scripts\\python.exe -m aose.devserver            # port 8139, seeded
    .venv\\Scripts\\python.exe -m aose.devserver --reset    # wipe and re-seed

Sets ``AOSE_AUTH`` with the dev sign-in route on (no Google, no emulator),
keeps every write in a throwaway state folder (``.devstate/`` by default) so
local characters are untouched, and on a fresh folder seeds the campaign from
:func:`aose.web.auth.dev_login.seed_dev_campaign`. Then sign in by visiting
``/dev/login?as=Referee`` (or ``Player``, ``Player2``, or any new name).

The session is a cookie, and tabs of one browser share cookies per host name.
To be two users at once, give each its own host: Chromium resolves every
``*.localhost`` name to this machine, so ``http://referee.localhost:8139`` and
``http://player.localhost:8139`` hold separate sign-ins side by side.
"""
from __future__ import annotations

import argparse
import os
import shutil
import stat
import sys
from pathlib import Path

from aose.paths import DATA_ROOT, PROJECT_ROOT

DEFAULT_PORT = 8139
DEFAULT_STATE = PROJECT_ROOT / ".devstate"


def _clear_read_only_and_retry(func, path, _exc) -> None:
    """Windows refuses to delete a read-only file or folder, and OneDrive marks
    synced folders read-only, so clear the flag and try once more."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


def _make_writable(path: Path) -> None:
    """Give the owner full access to ``path`` and everything under it, top
    down (a POSIX folder without read and execute can't even be listed, and a
    file in a folder without write can't be deleted). Links aren't followed."""
    if path.is_symlink():
        return
    if path.is_dir():
        os.chmod(path, stat.S_IRWXU)
        for child in path.iterdir():
            _make_writable(child)
    else:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)


def remove_state_dir(state_dir: Path) -> None:
    """Delete the throwaway state folder (``--reset``), read-only parts too."""
    if not state_dir.exists():
        return
    _make_writable(state_dir)
    if sys.version_info >= (3, 12):
        shutil.rmtree(state_dir, onexc=_clear_read_only_and_retry)
    else:  # Python 3.11 has only ``onerror`` (deprecated from 3.12)
        shutil.rmtree(state_dir, onerror=_clear_read_only_and_retry)


# localhost and 127.0.0.1 (and any *.localhost) serve OSE; *.dolmenwood.localhost
# serves Dolmenwood. Every dev user is granted every pack (dev_login).
DEV_SITES = ("localhost=ose,127.0.0.1=ose,*.localhost=ose,"
             "dolmenwood.localhost=dolmenwood,*.dolmenwood.localhost=dolmenwood")


def dev_environment(state_dir: Path) -> dict[str, str]:
    return {
        "AOSE_AUTH": "1",
        "AOSE_DEV_LOGIN": "1",
        "AOSE_COOKIE_INSECURE": "1",
        "AOSE_SESSION_SECRET": "dev-only-session-secret",
        "AOSE_STATE_DIR": str(state_dir),
        # The login page renders a Firebase config; dev sign-in never uses it.
        "AOSE_FIREBASE_PROJECT_ID": "demo-aose",
        "AOSE_FIREBASE_API_KEY": "demo-key",
        "AOSE_FIREBASE_AUTH_DOMAIN": "localhost",
        # Each host serves one game, as the hosted site does. One user per
        # subdomain keeps two users apart in one browser (cookies are per host).
        "AOSE_SITES": DEV_SITES,
    }


def seed(state_dir: Path) -> dict:
    from aose.characters.database import Database
    from aose.data.games import Games
    from aose.web.auth.dev_login import seed_dev_campaign

    return seed_dev_campaign(Database(state_dir / "aose.sqlite3"), state_dir / "users",
                             PROJECT_ROOT / "examples", Games.load(DATA_ROOT))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m aose.devserver", description="Run the app locally in signed-in mode, with /dev/login.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--state-dir", type=Path, default=DEFAULT_STATE,
                        help="throwaway state folder (default: .devstate/)")
    parser.add_argument("--reset", action="store_true", help="delete the state folder first")
    parser.add_argument("--no-seed", action="store_true", help="don't seed the dev campaign")
    parser.add_argument("--reload", action="store_true", help="restart on code changes")
    args = parser.parse_args(argv)

    state_dir = args.state_dir.resolve()
    if args.reset:
        remove_state_dir(state_dir)
    fresh = not (state_dir / "aose.sqlite3").exists()
    state_dir.mkdir(parents=True, exist_ok=True)
    # Before any aose.web import: the app module builds its config at import.
    os.environ.update(dev_environment(state_dir))

    if not (PROJECT_ROOT / "aose/web/static/app").exists():
        print("warning: front end not built; run `npm --prefix frontend run build`", file=sys.stderr)
    if fresh and not args.no_seed:
        seeded = seed(state_dir)
        if seeded["campaign_id"] is None:
            print("seeded Referee, Player and Player2; no Dev Campaign (the default game has no example)")
        else:
            print(f"seeded Dev Campaign {seeded['campaign_id']} (Referee, Player, Player2 pending)")
    for name in ("Referee", "Player", "Player2"):
        print(f"sign in as {name}: http://{name.lower()}.localhost:{args.port}/dev/login?as={name}")
    print(f"Dolmenwood: http://referee.dolmenwood.localhost:{args.port}/dev/login?as=Referee")

    import uvicorn
    uvicorn.run("aose.web.app:app", host="127.0.0.1", port=args.port, reload=args.reload,
                reload_dirs=[str(PROJECT_ROOT / "aose")] if args.reload else None)


if __name__ == "__main__":
    main()
