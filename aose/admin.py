"""Admin commands for the hosted site, run on the box.

    docker compose exec app python -m aose.admin access list
    docker compose exec app python -m aose.admin access grant someone@gmail.com --note "Thursday group"
    docker compose exec app python -m aose.admin access grant you@gmail.com --packs '*' --admin
    docker compose exec app python -m aose.admin access revoke someone@gmail.com
    docker compose exec app python -m aose.admin access confirm someone@gmail.com
    docker compose exec app python -m aose.admin access import-whitelist --force
    docker compose exec -T app python -m aose.admin health --deep

It opens the hosted database directly (``$AOSE_STATE_DIR/aose.sqlite3``) with a
plain connection: it never builds the web app and never runs the app's
startup migrations, so it is safe beside the running site. Grants take effect
on the user's next page load (the app reads the table on every request).
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

from aose.characters import access
from aose.paths import state_dir

DB_NAME = "aose.sqlite3"


def database_path() -> Path:
    return state_dir() / DB_NAME


def whitelist_path() -> Path:
    return state_dir() / os.environ.get("AOSE_WHITELIST", "whitelist.txt")


def _connect(path: Path, *, read_only: bool = False) -> sqlite3.Connection:
    if not path.is_file():
        raise SystemExit(f"no database at {path} (set AOSE_STATE_DIR?)")
    uri = f"file:{path}?mode=ro" if read_only else f"file:{path}"
    conn = sqlite3.connect(uri, uri=True, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


class _Plain:
    """The slice of ``Database`` that :func:`access.import_whitelist` uses."""

    def __init__(self, conn):
        self._conn = conn

    def transaction(self):
        conn = self._conn

        class _Tx:
            def __enter__(self):
                conn.execute("BEGIN IMMEDIATE")
                return conn

            def __exit__(self, kind, value, tb):
                conn.execute("ROLLBACK" if kind else "COMMIT")
                return False
        return _Tx()


def _write(conn, fn):
    conn.execute("BEGIN IMMEDIATE")
    try:
        access.ensure_access_schema(conn)
        result = fn(conn)
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
    return result


def _drop_from_whitelist(email: str) -> None:
    """Remove ``email`` from the old whitelist.txt too, so rolling back to an
    image that still reads the file can't undo a revoke."""
    path = whitelist_path()
    if not path.is_file():
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    kept = [line for line in lines if access.normalise_email(line) != email]
    if len(kept) != len(lines):
        path.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")


def cmd_list(args) -> int:
    conn = _connect(database_path(), read_only=True)
    rows = access.list_grants(conn)
    if not rows:
        print("no grants")
    for r in rows:
        flags = " admin" if r["is_admin"] else ""
        seen = r["last_sign_in"] or "never signed in"
        note = f"  ({r['note']})" if r["note"] else ""
        print(f"{r['email']}: {r['tier']} {r['packs']}{flags}; last sign-in {seen}{note}")
    pending = access.grandfather_pending(conn)
    if pending:
        print(f"\n{len(pending)} existing users will be granted on their next visit "
              "(whitelist.txt held '*'); their uids:")
        for uid in pending:
            print(f"  {uid}")
    return 0


def cmd_grant(args) -> int:
    packs = [p.strip() for p in args.packs.split(",") if p.strip()]
    conn = _connect(database_path())
    if args.public and args.admin:
        print("an admin always has full access; drop --public or --admin")
        return 2
    tier = "public" if args.public else "full"
    _write(conn, lambda c: access.grant(c, args.email, packs=packs, tier=tier,
                                        is_admin=args.admin, actor="script", note=args.note))
    print(f"granted {access.normalise_email(args.email)}: {tier} {access.format_packs(packs)}"
          + (" admin" if args.admin else ""))
    return 0


def cmd_revoke(args) -> int:
    email = access.normalise_email(args.email)
    conn = _connect(database_path())
    removed = _write(conn, lambda c: access.revoke(c, email))
    _drop_from_whitelist(email)
    print(f"revoked {email}" if removed else f"{email} had no grant")
    return 0 if removed else 1


def cmd_confirm(args) -> int:
    email = access.normalise_email(args.email)
    conn = _connect(database_path())
    cleared = _write(conn, lambda c: access.confirm(c, email))
    print(f"{email}: the next sign-in pins its account" if cleared
          else f"{email} had no pinned account")
    return 0


def cmd_import(args) -> int:
    conn = _connect(database_path())
    path = Path(args.path) if args.path else whitelist_path()
    packs = [p.strip() for p in args.packs.split(",") if p.strip()]
    marker = access.import_whitelist(_Plain(conn), path, packs, force=args.force)
    if marker is None:
        print("nothing imported (already imported, or no file); use --force to re-read")
        return 1
    print(json.dumps(marker, indent=2))
    return 0


def cmd_health(args) -> int:
    """Exit 0 when the database opens and has its tables; with ``--deep``,
    also parse a sample of stored characters (failures are warnings, since
    the index already skips a character that won't load)."""
    try:
        conn = _connect(database_path(), read_only=True)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    except (sqlite3.Error, SystemExit) as exc:
        print(f"health: database unreadable: {exc}", file=sys.stderr)
        return 1
    missing = {"characters", "hosted_users", "access_grants"} - tables
    if missing:
        print(f"health: missing tables {sorted(missing)}", file=sys.stderr)
        return 1
    if args.deep:
        from aose.models import CharacterSpec
        rows = conn.execute("SELECT id, spec FROM characters ORDER BY rowid DESC LIMIT 5").fetchall()
        bad = 0
        for row in rows:
            try:
                CharacterSpec.model_validate_json(row["spec"])
            except ValueError as exc:
                bad += 1
                print(f"health: warning: character {row['id']} doesn't load: "
                      f"{str(exc).splitlines()[0]}", file=sys.stderr)
        print(f"health: ok ({len(rows) - bad}/{len(rows)} sampled characters load)")
    else:
        print("health: ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m aose.admin",
                                     description="Admin commands for the hosted site.")
    top = parser.add_subparsers(dest="command", required=True)

    acc = top.add_parser("access", help="the full-access list").add_subparsers(dest="action",
                                                                                 required=True)
    acc.add_parser("list", help="every grant, and users awaiting a grandfathered grant"
                   ).set_defaults(fn=cmd_list)
    g = acc.add_parser("grant", help="add or replace a grant")
    g.add_argument("email")
    g.add_argument("--packs", default="ose",
                   help="comma-separated game packs, or '*' for every pack (default: ose)")
    g.add_argument("--admin", action="store_true", help="also an admin")
    g.add_argument("--public", action="store_true",
                   help="the safe view only: names, mechanics and book references, no book "
                        "text or private sources (needs AOSE_PUBLIC_TIER=1 on the site)")
    g.add_argument("--note", default="")
    g.set_defaults(fn=cmd_grant)
    r = acc.add_parser("revoke", help="remove a grant (and the address from whitelist.txt)")
    r.add_argument("email")
    r.set_defaults(fn=cmd_revoke)
    c = acc.add_parser("confirm", help="let an email's next sign-in pin a new account")
    c.add_argument("email")
    c.set_defaults(fn=cmd_confirm)
    i = acc.add_parser("import-whitelist", help="import whitelist.txt (once, or again with --force)")
    i.add_argument("--path", default="")
    i.add_argument("--packs", default="ose")
    i.add_argument("--force", action="store_true")
    i.set_defaults(fn=cmd_import)

    h = top.add_parser("health", help="check the database (exit 1 on failure)")
    h.add_argument("--deep", action="store_true", help="also load a sample of characters")
    h.set_defaults(fn=cmd_health)

    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
