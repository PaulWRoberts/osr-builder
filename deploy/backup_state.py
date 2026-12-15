#!/usr/bin/env python3
"""Create a portable state tarball using SQLite's online backup facility.

Usage: python3 deploy/backup_state.py STATE_DIRECTORY ARCHIVE.tar.gz
Requires only the Python standard library. Symbolic links and special files
are rejected so the archive cannot capture files outside the state directory.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import stat
import tarfile
import tempfile
import time


DATABASE_NAME = 'aose.sqlite3'
DATABASE_FILES = {DATABASE_NAME, DATABASE_NAME + '-wal', DATABASE_NAME + '-shm', DATABASE_NAME + '-journal'}


def _entries(state: Path):
    """Collect only regular state files and directories, without following links."""
    entries = [state]
    for directory, directories, files in os.walk(state, followlinks=False):
        for name in sorted(directories + files):
            path = Path(directory) / name
            info = path.lstat()
            junction = getattr(path, 'is_junction', lambda: False)()
            if stat.S_ISLNK(info.st_mode) or junction:
                raise ValueError(f'State backup does not follow links: {path}')
            if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                raise ValueError(f'State backup requires regular files: {path}')
            if path.parent == state and name in DATABASE_FILES:
                continue
            entries.append(path)
    return entries


def _snapshot(database: Path, destination: Path):
    deadline = time.monotonic() + 60

    def progress(status, remaining, total):
        if time.monotonic() > deadline:
            raise TimeoutError('SQLite backup remained busy for more than 60 seconds.')

    # mode=ro avoids creating a new empty source if the live database vanishes.
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=5)) as source:
        with closing(sqlite3.connect(destination)) as target:
            source.backup(target, pages=256, progress=progress, sleep=0.1)
            target.execute('PRAGMA journal_mode=DELETE')
            result = target.execute('PRAGMA quick_check').fetchall()
            if result != [('ok',)]:
                raise sqlite3.DatabaseError('SQLite backup failed its integrity check.')


def create_backup(state_directory: str | Path, archive_path: str | Path) -> Path:
    state = Path(state_directory)
    if state.is_symlink() or getattr(state, 'is_junction', lambda: False)():
        raise ValueError('State backup does not follow a linked state directory.')
    state = state.resolve(strict=True)
    if not state.is_dir() or not state.name:
        raise ValueError('State source must be a named directory.')
    archive = Path(archive_path).resolve()
    if archive.is_relative_to(state):
        raise ValueError('The backup archive must be outside the state directory.')
    if archive.exists():
        raise FileExistsError(archive)
    entries = _entries(state)
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='aose-backup-', dir=archive.parent) as temporary:
        snapshot = Path(temporary) / DATABASE_NAME
        database = state / DATABASE_NAME
        if database.exists():
            _snapshot(database, snapshot)
        # Exclusive creation keeps previous successful backups intact on a name
        # collision. Failed writes are removed and never rotated or uploaded.
        descriptor = os.open(archive, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600)
        try:
            with os.fdopen(descriptor, 'wb') as output:
                with tarfile.open(fileobj=output, mode='w:gz') as saved:
                    for entry in entries:
                        relative = entry.relative_to(state)
                        saved.add(entry, arcname=(Path(state.name) / relative).as_posix(), recursive=False)
                    if snapshot.exists():
                        saved.add(snapshot, arcname=state.name + '/' + DATABASE_NAME, recursive=False)
        except BaseException:
            archive.unlink(missing_ok=True)
            raise
    return archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('state_directory', type=Path)
    parser.add_argument('archive', type=Path)
    args = parser.parse_args()
    create_backup(args.state_directory, args.archive)


if __name__ == '__main__':
    main()
