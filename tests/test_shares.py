"""Sharing is a per-character flag: one address, owner-scoped switches."""
from pathlib import Path

import pytest

from aose.characters import shares
from aose.characters.database import Database, HostedCharacters
from aose.characters.storage import load_character, new_character_id, save_character

EXAMPLES = Path(__file__).parent.parent / "examples"


def _example():
    return load_character(sorted(EXAMPLES.glob("*.json"))[0].stem, EXAMPLES)


def _db_with(tmp_path, *owners):
    db = Database(tmp_path / "aose.sqlite3")
    ids = {}
    for uid in owners:
        cid = new_character_id()
        save_character(cid, _example(), HostedCharacters(db, uid))
        ids[uid] = cid
    return db, ids


def test_new_character_is_not_shared(tmp_path):
    db, ids = _db_with(tmp_path, "uid-alice")
    assert shares.is_shared(db, "uid-alice", ids["uid-alice"]) is False
    assert shares.load_shared(db, ids["uid-alice"]) is None


def test_set_shared_on_and_off(tmp_path):
    db, ids = _db_with(tmp_path, "uid-alice")
    cid = ids["uid-alice"]
    shares.set_shared(db, "uid-alice", cid, True)
    assert shares.is_shared(db, "uid-alice", cid) is True
    assert shares.load_shared(db, cid).name == _example().name
    shares.set_shared(db, "uid-alice", cid, False)
    assert shares.is_shared(db, "uid-alice", cid) is False
    assert shares.load_shared(db, cid) is None


def test_set_shared_is_idempotent(tmp_path):
    db, ids = _db_with(tmp_path, "uid-alice")
    cid = ids["uid-alice"]
    shares.set_shared(db, "uid-alice", cid, True)
    shares.set_shared(db, "uid-alice", cid, True)
    assert shares.is_shared(db, "uid-alice", cid)


def test_set_shared_on_a_foreign_id_raises(tmp_path):
    db, ids = _db_with(tmp_path, "uid-alice", "uid-bob")
    with pytest.raises(FileNotFoundError):
        shares.set_shared(db, "uid-bob", ids["uid-alice"], True)
    assert shares.is_shared(db, "uid-alice", ids["uid-alice"]) is False


def test_set_shared_on_a_missing_id_raises(tmp_path):
    db, _ = _db_with(tmp_path)
    with pytest.raises(FileNotFoundError):
        shares.set_shared(db, "uid-alice", "no-such-id", True)


def test_is_shared_is_owner_scoped(tmp_path):
    db, ids = _db_with(tmp_path, "uid-alice")
    shares.set_shared(db, "uid-alice", ids["uid-alice"], True)
    assert shares.is_shared(db, "uid-bob", ids["uid-alice"]) is False


def test_shared_character_ids_lists_only_the_owners_shared(tmp_path):
    db, ids = _db_with(tmp_path, "uid-alice", "uid-bob")
    extra = new_character_id()
    save_character(extra, _example(), HostedCharacters(db, "uid-alice"))
    shares.set_shared(db, "uid-alice", ids["uid-alice"], True)
    shares.set_shared(db, "uid-bob", ids["uid-bob"], True)
    assert shares.shared_character_ids(db, "uid-alice") == frozenset({ids["uid-alice"]})
    assert shares.shared_character_ids(db, "uid-nobody") == frozenset()


def test_load_shared_unknown_id_is_none(tmp_path):
    db, _ = _db_with(tmp_path)
    assert shares.load_shared(db, "../../settings") is None


def test_saving_a_character_keeps_its_shared_flag(tmp_path):
    db, ids = _db_with(tmp_path, "uid-alice")
    cid = ids["uid-alice"]
    owner = HostedCharacters(db, "uid-alice")
    shares.set_shared(db, "uid-alice", cid, True)
    spec = load_character(cid, owner)
    spec.name = "Renamed"
    save_character(cid, spec, owner)
    assert shares.load_shared(db, cid).name == "Renamed"
