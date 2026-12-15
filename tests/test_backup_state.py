"""Restore real backup artifacts, including committed rows still in WAL."""
import sqlite3
import tarfile
from contextlib import closing

import pytest


def test_backup_restores_committed_wal_rows_and_remaining_state(tmp_path):
    from deploy.backup_state import create_backup
    state = tmp_path / 'data'
    (state / 'users' / 'player' / 'drafts').mkdir(parents=True)
    (state / 'users' / 'player' / 'drafts' / 'draft.json').write_text('{"step":"hp"}', encoding='utf-8')
    (state / 'settings.json').write_text('{"strict_mode":true}', encoding='utf-8')
    (state / 'whitelist.txt').write_bytes(b'player@example.org\n')
    archive = tmp_path / 'backup.tar.gz'
    with closing(sqlite3.connect(state / 'aose.sqlite3')) as conn:
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('PRAGMA wal_autocheckpoint=0')
        conn.execute('CREATE TABLE characters(id TEXT PRIMARY KEY,name TEXT)')
        conn.execute("INSERT INTO characters VALUES('immutable-id','Thorin')")
        conn.commit()
        assert (state / 'aose.sqlite3-wal').stat().st_size > 0
        create_backup(state, archive)
    with tarfile.open(archive, 'r:gz') as saved:
        names = saved.getnames()
        assert 'data/aose.sqlite3' in names
        assert not any(name.endswith(('-wal', '-shm', '-journal')) for name in names)
        assert saved.extractfile('data/settings.json').read() == b'{"strict_mode":true}'
        assert saved.extractfile('data/users/player/drafts/draft.json').read() == b'{"step":"hp"}'
        assert saved.extractfile('data/whitelist.txt').read() == b'player@example.org\n'
        restored = tmp_path / 'restored.sqlite3'
        restored.write_bytes(saved.extractfile('data/aose.sqlite3').read())
    with closing(sqlite3.connect(restored)) as conn:
        assert conn.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
        assert conn.execute('SELECT * FROM characters').fetchall() == [('immutable-id', 'Thorin')]


def test_local_backup_has_no_database_and_preserves_character_files(tmp_path):
    from deploy.backup_state import create_backup
    state = tmp_path / 'local-state'
    (state / 'characters').mkdir(parents=True)
    (state / 'characters' / 'thorin.json').write_text('{"name":"Thorin"}', encoding='utf-8')
    # A leftover sidecar must not be treated as an independent state file.
    (state / 'aose.sqlite3-wal').write_bytes(b'not a portable database')
    archive = tmp_path / 'local.tar.gz'
    create_backup(state, archive)
    with tarfile.open(archive, 'r:gz') as saved:
        assert saved.extractfile('local-state/characters/thorin.json').read() == b'{"name":"Thorin"}'
        assert 'local-state/aose.sqlite3' not in saved.getnames()
        assert 'local-state/aose.sqlite3-wal' not in saved.getnames()


def test_backup_refuses_destination_inside_state(tmp_path):
    from deploy.backup_state import create_backup
    state = tmp_path / 'data'
    state.mkdir()
    with pytest.raises(ValueError, match='outside'):
        create_backup(state, state / 'recursive-backup.tar.gz')
    assert list(state.iterdir()) == []


def test_corrupt_database_does_not_leave_an_archive_or_overwrite_prior_backup(tmp_path):
    from deploy.backup_state import create_backup
    state = tmp_path / 'data'
    state.mkdir()
    (state / 'aose.sqlite3').write_bytes(b'not a database')
    archive = tmp_path / 'failed.tar.gz'
    with pytest.raises(sqlite3.DatabaseError):
        create_backup(state, archive)
    assert not archive.exists()
    archive.write_bytes(b'previous good backup')
    with pytest.raises(FileExistsError):
        create_backup(state, archive)
    assert archive.read_bytes() == b'previous good backup'


def test_backup_rejects_symbolic_links_instead_of_following_external_files(tmp_path):
    from deploy.backup_state import create_backup
    state = tmp_path / 'data'
    state.mkdir()
    external = tmp_path / 'private-key'
    external.write_text('secret outside state', encoding='utf-8')
    try:
        (state / 'linked-key').symlink_to(external)
    except OSError:
        pytest.skip('Creating symlinks requires Windows developer mode or elevation.')
    archive = tmp_path / 'unsafe.tar.gz'
    with pytest.raises(ValueError, match='link'):
        create_backup(state, archive)
    assert not archive.exists()
