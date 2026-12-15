"""Hosted persistence must never fall back to an owner's legacy JSON files."""
from pathlib import Path
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from aose.characters import shares
from aose.characters.storage import (
    delete_character, list_character_ids, load_character, new_character_id, save_character,
)


def _repository(tmp_path, uid="alice"):
    from aose.characters.database import Database, HostedCharacters
    return Database(tmp_path / "aose.sqlite3"), uid, HostedCharacters


def _example():
    examples = Path(__file__).parent.parent / "examples"
    return load_character(sorted(examples.glob("*.json"))[0].stem, examples)


def test_new_character_id_is_uuid_hex():
    first, second = new_character_id(), new_character_id()
    assert re.fullmatch(r"[0-9a-f]{32}", first)
    assert re.fullmatch(r"[0-9a-f]{32}", second)
    assert first != second


def test_same_name_two_characters_distinct_ids(tmp_path):
    db, _, handle = _repository(tmp_path)
    owner = handle(db, "alice")
    for _ in range(2):
        spec = _example()
        spec.name = "Bob"
        save_character(new_character_id(), spec, owner)
    ids = list_character_ids(owner)
    assert len(ids) == 2 and len(set(ids)) == 2


def test_foreign_owner_cannot_overwrite(tmp_path):
    db, _, handle = _repository(tmp_path)
    alice, bob = handle(db, "a"), handle(db, "b")
    save_character("x", _example(), alice)
    before = load_character("x", alice).model_dump()
    intruder = _example()
    intruder.name = "Intruder"
    with pytest.raises(FileNotFoundError):
        save_character("x", intruder, bob)
    assert load_character("x", alice).model_dump() == before


def test_owners_never_see_each_others_characters(tmp_path):
    db, _, handle = _repository(tmp_path)
    alice, bob = handle(db, "alice"), handle(db, "bob")
    alice_id, bob_id = new_character_id(), new_character_id()
    save_character(alice_id, _example(), alice)
    other = _example()
    other.name = "Bob's hero"
    save_character(bob_id, other, bob)
    assert load_character(alice_id, alice).name != "Bob's hero"
    assert load_character(bob_id, bob).name == "Bob's hero"
    assert list_character_ids(alice) == [alice_id]
    assert list_character_ids(bob) == [bob_id]
    with pytest.raises(FileNotFoundError):
        load_character(bob_id, alice)
    with pytest.raises(FileNotFoundError):
        load_character("missing", alice)


def test_nested_storage_writes_roll_back_with_the_unit_of_work(tmp_path):
    db, _, handle = _repository(tmp_path)
    owner = handle(db, "alice")
    with pytest.raises(RuntimeError):
        with db.transaction() as conn:
            save_character("hero", _example(), owner)
            with db.transaction() as nested:
                assert conn is nested
                assert load_character("hero", owner).name
            raise RuntimeError("abort")
    assert list_character_ids(owner) == []


def test_revisions_increment_and_reimport_does_not_revive_a_share(tmp_path):
    db, _, handle = _repository(tmp_path)
    owner = handle(db, "alice")
    save_character("hero", _example(), owner)
    shares.set_shared(db, "alice", "hero", True)
    with db.connect() as conn:
        old = dict(conn.execute("SELECT * FROM characters").fetchone())
    changed = load_character("hero", owner)
    changed.name = "Updated"
    save_character("hero", changed, owner)
    with db.connect() as conn:
        assert conn.execute("SELECT revision FROM characters").fetchone()[0] == old["revision"] + 1
    delete_character("hero", owner)
    save_character(new_character_id(), _example(), owner)
    assert shares.load_shared(db, "hero") is None
    assert shares.shared_character_ids(db, "alice") == frozenset()
    with db.connect() as conn:
        assert conn.execute("SELECT id FROM characters").fetchone()[0] != old["id"]


def test_hosted_login_seeds_database_once_even_when_legacy_files_exist(tmp_path):
    from tests.test_share_routes import _make
    legacy = tmp_path / "users/uid-alice/characters"
    save_character("legacy", _example(), legacy)
    app, client = _make(tmp_path)
    client.post("/login/session", json={"idToken": "tok-alice"})
    from aose.characters.database import HostedCharacters
    owner = HostedCharacters(app.state.database, "uid-alice")
    ids = list_character_ids(owner)
    assert ids and "legacy" not in ids
    for slug in ids:
        delete_character(slug, owner)
    client.get("/")
    client.post("/login/session", json={"idToken": "tok-alice"})
    assert list_character_ids(owner) == []
    assert (legacy / "legacy.json").exists()
    assert list(legacy.glob("*.json")) == [legacy / "legacy.json"]


def test_owner_forms_reject_missing_or_stale_revision_and_keep_current_state(tmp_path):
    from tests.test_share_routes import _make
    from aose.characters.database import HostedCharacters
    app, client = _make(tmp_path)
    client.post("/login/session", json={"idToken": "tok-alice"})
    owner = HostedCharacters(app.state.database, "uid-alice")
    slug = list_character_ids(owner)[0]
    page = client.get(f"/character/{slug}")
    assert 'name="revision" value="1"' in page.text
    identity = owner.row(slug)["id"]
    assert f'name="character_identity" value="{identity}"' in page.text
    url = f"/character/{slug}/gold"
    assert client.post(url, data={"amount": "5"}, follow_redirects=False).status_code == 409
    assert client.post(url, data={"amount": "5", "revision": "1"}, follow_redirects=False).status_code == 409
    assert client.post(url, data={"amount": "5", "revision": "1", "character_identity": identity}, follow_redirects=False).status_code == 303
    current = load_character(slug, owner).model_dump()
    assert client.post(url, data={"amount": "100", "revision": "1", "character_identity": identity}, follow_redirects=False).status_code == 409
    assert load_character(slug, owner).model_dump() == current
    assert 'name="revision" value="2"' in client.get(f"/character/{slug}").text


def test_public_share_uses_database_and_portable_export_omits_hosted_identity(tmp_path):
    from tests.test_share_routes import _make
    from aose.characters.database import HostedCharacters
    app, client = _make(tmp_path)
    client.post("/login/session", json={"idToken": "tok-alice"})
    owner = HostedCharacters(app.state.database, "uid-alice")
    slug = list_character_ids(owner)[0]
    shares.set_shared(app.state.database, "uid-alice", slug, True)
    from tests.test_share_routes import _bob
    public = _bob(app).get(f"/character/{slug}")
    assert public.status_code == 200
    assert "<form" not in public.text
    exported = client.get(f"/character/{slug}/export").json()
    assert "revision" not in exported and "owner_uid" not in exported
    imported = client.post("/import", files={"file": ("hero.json", __import__("json").dumps(exported))}, follow_redirects=False)
    assert imported.status_code == 303
    assert len(list_character_ids(owner)) == 2


def test_existing_user_workspace_resolution_does_not_need_a_write_lock(tmp_path):
    from aose.web.auth.workspace import seed_user_workspace
    db, _, handle = _repository(tmp_path)
    owner = handle(db, "alice")
    base = tmp_path / "users/alice"
    seed_user_workspace(base, owner, None)
    # Another request may be awaiting its body while holding its write lock.
    with sqlite3.connect(db.path) as writer:
        writer.execute("BEGIN IMMEDIATE")
        seed_user_workspace(base, owner, None)


def test_owner_post_rolls_back_writes_when_the_handler_fails(tmp_path):
    from tests.test_share_routes import _make
    from aose.characters.database import HostedCharacters
    from fastapi import Request
    app, client = _make(tmp_path)
    client.post("/login/session", json={"idToken": "tok-alice"})
    owner = HostedCharacters(app.state.database, "uid-alice")
    slug = list_character_ids(owner)[0]
    before = load_character(slug, owner).model_dump()

    @app.post("/character/{character_id}/failing-change")
    async def failing_change(request: Request, character_id: str):
        spec = load_character(character_id, request.state.characters_dir)
        spec.name = "Must roll back"
        save_character(character_id, spec, request.state.characters_dir)
        raise RuntimeError("failed after write")

    with pytest.raises(RuntimeError, match="failed after write"):
        client.post(f"/character/{slug}/failing-change", data={"revision": 1, "character_identity": owner.row(slug)["id"]})
    assert load_character(slug, owner).model_dump() == before
    assert owner.revision(slug) == 1


def test_form_revision_matches_the_character_that_was_rendered(tmp_path):
    from tests.test_share_routes import _make
    from aose.characters.database import HostedCharacters
    from fastapi import Request
    from fastapi.responses import HTMLResponse
    app, client = _make(tmp_path)
    client.post("/login/session", json={"idToken": "tok-alice"})
    owner = HostedCharacters(app.state.database, "uid-alice")
    slug = list_character_ids(owner)[0]

    @app.get("/revision-race")
    async def revision_race(request: Request):
        displayed = load_character(slug, request.state.characters_dir)
        # A referee edit lands after the owner sheet was assembled.
        changed = displayed.model_copy(deep=True)
        changed.name = "Newer state"
        save_character(slug, changed, HostedCharacters(app.state.database, "uid-alice"))
        return HTMLResponse(f'<h1>{displayed.name}</h1><form method="post" action="/character/{slug}/gold"></form>')

    response = client.get("/revision-race")
    assert 'name="revision" value="1"' in response.text
    assert owner.revision(slug) == 2


def test_old_owner_form_cannot_mutate_a_reimported_character(tmp_path):
    from tests.test_share_routes import _make
    from aose.characters.database import HostedCharacters
    app, client = _make(tmp_path)
    client.post("/login/session", json={"idToken": "tok-alice"})
    owner = HostedCharacters(app.state.database, "uid-alice")
    slug = list_character_ids(owner)[0]
    old_id = owner.row(slug)["id"]
    old_spec = load_character(slug, owner)
    delete_character(slug, owner)
    reimported = new_character_id()
    save_character(reimported, old_spec, owner)
    response = client.post(f"/character/{slug}/gold", data={
        "amount": 100, "revision": 1, "character_identity": old_id,
    }, follow_redirects=False)
    assert response.status_code in (404, 409)
    assert load_character(reimported, owner).model_dump() == old_spec.model_dump()


def test_hosted_wizard_completion_writes_database_and_keeps_local_files_out(tmp_path):
    from tests.test_share_routes import _make
    from aose.characters.database import HostedCharacters
    from aose.characters.drafts import save_draft
    app, client = _make(tmp_path)
    client.post("/login/session", json={"idToken": "tok-alice"})
    drafts = tmp_path / "users/uid-alice/drafts"
    save_draft("ready", {
        "name": "New Hero", "race_id": "human", "class_id": "fighter",
        "alignment": "law", "hp_roll": 5,
        "abilities": {"STR": 12, "INT": 12, "WIS": 12, "DEX": 12, "CON": 12, "CHA": 12},
    }, drafts)
    response = client.post("/wizard/ready/finalize", follow_redirects=False)
    assert response.status_code == 303
    assert re.fullmatch(r"/character/[0-9a-f]{32}", response.headers["location"])
    owner = HostedCharacters(app.state.database, "uid-alice")
    new_id = response.headers["location"].rsplit("/", 1)[1]
    assert load_character(new_id, owner).name == "New Hero"
    assert not (drafts / "ready.json").exists()
    assert not (tmp_path / "users/uid-alice/characters").exists()


def _ready_hosted_draft(app, tmp_path, draft_id="ready"):
    from aose.characters.drafts import save_draft
    drafts = tmp_path / "users/uid-alice/drafts"
    save_draft(draft_id, {
        "name": "Finalize Hero", "race_id": "human", "class_id": "fighter",
        "alignment": "law", "hp_roll": 5,
        "abilities": {"STR": 12, "INT": 12, "WIS": 12, "DEX": 12, "CON": 12, "CHA": 12},
    }, drafts)
    return drafts / f"{draft_id}.json"


def test_failed_hosted_finalize_commit_preserves_the_draft_for_retry(tmp_path):
    from tests.test_share_routes import _make
    from aose.characters.database import HostedCharacters
    app, client = _make(tmp_path)
    client.post("/login/session", json={"idToken": "tok-alice"})
    draft_path = _ready_hosted_draft(app, tmp_path)
    owner = HostedCharacters(app.state.database, "uid-alice")
    with sqlite3.connect(app.state.database.path, isolation_level=None) as reader:
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM characters").fetchall()
        response = client.post("/wizard/ready/finalize", follow_redirects=False)
        assert response.status_code == 503
        assert draft_path.exists()
        reader.rollback()
    before = set(list_character_ids(owner))
    retry = client.post("/wizard/ready/finalize", follow_redirects=False)
    assert retry.status_code == 303
    new_id = retry.headers["location"].rsplit("/", 1)[1]
    assert new_id not in before
    assert set(list_character_ids(owner)) == before | {new_id}
    assert load_character(new_id, owner).name == "Finalize Hero"
    assert not draft_path.exists()


def test_finalize_cleanup_failure_and_retries_never_duplicate_the_character(tmp_path, monkeypatch):
    from tests.test_share_routes import _make
    from aose.characters.database import HostedCharacters
    from aose.characters.drafts import delete_draft
    app, client = _make(tmp_path)
    client.post("/login/session", json={"idToken": "tok-alice"})
    draft_path = _ready_hosted_draft(app, tmp_path)
    owner = HostedCharacters(app.state.database, "uid-alice")

    def blocked_cleanup(*args):
        raise PermissionError("draft file temporarily locked")

    monkeypatch.setattr("aose.web.wizard.delete_draft", blocked_cleanup)
    first = client.post("/wizard/ready/finalize", follow_redirects=False)
    assert first.status_code == 303
    assert re.fullmatch(r"/character/[0-9a-f]{32}", first.headers["location"])
    assert draft_path.exists()
    new_id = first.headers["location"].rsplit("/", 1)[1]
    ids_after_first = list_character_ids(owner)
    assert new_id in ids_after_first
    monkeypatch.setattr("aose.web.wizard.delete_draft", delete_draft)
    second = client.post("/wizard/ready/finalize", follow_redirects=False)
    assert second.status_code == 303
    assert second.headers["location"] == first.headers["location"]
    assert list_character_ids(owner) == ids_after_first
    assert not draft_path.exists()
    # A retry arriving after successful cleanup is idempotent as well.
    assert client.post("/wizard/ready/finalize", follow_redirects=False).headers["location"] == first.headers["location"]


def test_nested_rollback_discards_only_its_post_commit_cleanup(tmp_path):
    db, _, _ = _repository(tmp_path)
    ran = []
    with db.transaction():
        db.after_commit(lambda: ran.append("outer"))
        with pytest.raises(RuntimeError):
            with db.transaction():
                db.after_commit(lambda: ran.append("rolled back"))
                raise RuntimeError("cancel nested operation")
        assert ran == []
    assert ran == ["outer"]


def test_finalize_retry_never_targets_a_reimported_character(tmp_path, monkeypatch):
    from tests.test_share_routes import _make
    from aose.characters.database import HostedCharacters
    app, client = _make(tmp_path)
    client.post("/login/session", json={"idToken": "tok-alice"})
    _ready_hosted_draft(app, tmp_path)
    owner = HostedCharacters(app.state.database, "uid-alice")
    monkeypatch.setattr("aose.web.wizard.delete_draft", lambda *args: None)
    first = client.post("/wizard/ready/finalize", follow_redirects=False)
    assert first.status_code == 303
    finalized = first.headers["location"].rsplit("/", 1)[1]
    delete_character(finalized, owner)
    replacement = _example()
    replacement.name = "Private replacement"
    replacement_id = new_character_id()
    save_character(replacement_id, replacement, owner)
    ids = list_character_ids(owner)
    response = client.post("/wizard/ready/finalize", follow_redirects=False)
    assert response.status_code == 409
    assert load_character(replacement_id, owner).name == "Private replacement"
    assert list_character_ids(owner) == ids


def test_new_hosted_draft_cannot_reuse_a_completed_draft_id(tmp_path, monkeypatch):
    from tests.test_share_routes import _make
    app, client = _make(tmp_path)
    client.post("/login/session", json={"idToken": "tok-alice"})
    _ready_hosted_draft(app, tmp_path)
    assert client.post("/wizard/ready/finalize", follow_redirects=False).status_code == 303
    ids = iter(["ready", "fresh"])
    monkeypatch.setattr("aose.web.wizard.new_draft_id", lambda: next(ids))
    response = client.get("/wizard/new", follow_redirects=False)
    assert response.headers["location"] == "/wizard/fresh/abilities"
    assert not (tmp_path / "users/uid-alice/drafts/ready.json").exists()


def test_concurrent_owner_forms_serialize_before_revision_validation(tmp_path):
    from tests.test_share_routes import _make, _owner_form
    from aose.characters.database import HostedCharacters
    app, client = _make(tmp_path)
    client.post("/login/session", json={"idToken": "tok-alice"})
    owner = HostedCharacters(app.state.database, "uid-alice")
    slug = list_character_ids(owner)[0]
    form = _owner_form(app, slug, amount=5)
    barrier = Barrier(2)

    def submit():
        competing = TestClient(app, cookies=dict(client.cookies))
        barrier.wait()
        return competing.post(f"/character/{slug}/gold", data=form, follow_redirects=False).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: submit(), range(2)))
    assert sorted(statuses) == [303, 409]
    assert owner.revision(slug) == 2
