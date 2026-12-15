"""Write-back pins (Phase 2a Task 12, Call 23, user decision D5).

The campaign services (awards, XP, the party stash) read a stored character
through its game's pins and save what they loaded, pinned. A pinned pack's
character is therefore stored with its pins, and the hosted GM-control guard
(which compares pinned rules) never mistakes a service write for a player's
rules change. OSE pins only values omitted from dumps, so OSE storage is
unchanged.
"""
import json

import pytest

from aose.campaigns.awards import AwardsService
from aose.campaigns.party_stash import PartyStashService
from aose.campaigns.service import CampaignService
from aose.campaigns.treasure_xp import XpService
from aose.characters.database import Database, HostedCharacters
from aose.characters.storage import CharacterRulesConflict, load_character, save_character
from aose.data.games import load_pinned, pinned_spec
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import PROJECT_ROOT
from tests.content_helpers import every_book
from tests.twin import TWIN_ID, twin_games

BOOKS = every_book("canonical-blocked", "campaign-blocked", "campaign_primary", "campaign_alternate")
PINNED = {"ac_system": "ascending"}
ORC = [{"name": "Orc", "hd": "1", "count": 6}]


def _spec(game, name):
    return CharacterSpec(
        name=name, race_id="human", alignment="neutral",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        classes=[ClassEntry(class_id="fighter", hp_rolls=[8])],
        items=[{"instance_id": "arr", "catalog_id": "arrow", "count": 20}],
        ruleset=RuleSet(game=game, content_sources=BOOKS))


@pytest.fixture(scope="module")
def games():
    return twin_games(pinned_rules=PINNED)


def _party(tmp_path, games, game):
    """A campaign of ``game`` with Ada (alice) and Bram (bob), stored unpinned
    (``ac_system`` at its default, ``descending_thac0``)."""
    database = Database(tmp_path / f"{game}.sqlite3")
    CampaignService(database)
    with database.transaction() as conn:
        conn.execute("INSERT INTO campaigns(id,name,referee_uid,status,revision,ruleset,game) "
                     "VALUES ('camp','Delvers','ref','active',1,?,?)",
                     (RuleSet(game=game, content_sources=BOOKS).model_dump_json(), game))
        for uid in ("ref", "alice", "bob"):
            conn.execute("INSERT INTO members(id,campaign_id,uid,display_name) VALUES (?,?,?,?)",
                         ("member-" + uid, "camp", uid, uid.title()))
        for uid, name in (("alice", "Ada"), ("bob", "Bram")):
            conn.execute("INSERT INTO characters(id,owner_uid,spec,revision) VALUES (?,?,?,1)",
                         ("char-" + uid, uid, _spec(game, name).model_dump_json()))
            conn.execute("INSERT INTO assignments(id,campaign_id,character_id,peer_shared) "
                         "VALUES (?,?,?,1)", ("pc-" + uid, "camp", "char-" + uid))
    return database


def _stored(database, uid="alice"):
    with database.connect() as conn:
        return conn.execute("SELECT spec FROM characters WHERE id=?", ("char-" + uid,)).fetchone()["spec"]


def _owner(database, games, uid="alice"):
    return HostedCharacters(database, uid, games)


def _player_save_ok(database, games, uid="alice"):
    """The player's own route path: load, pin (``spec_and_game``), save."""
    owner = _owner(database, games, uid)
    spec = pinned_spec(load_character("char-" + uid, owner), games.get(TWIN_ID))
    spec.notes = "a player edit"
    save_character("char-" + uid, spec, owner)


def test_load_pinned_reads_text_or_mapping(games):
    data = games.get(TWIN_ID)
    raw = _spec(TWIN_ID, "Ada").model_dump_json()
    assert load_pinned(raw, data).ruleset.ac_system == "ascending"
    assert load_pinned(json.loads(raw), data).ruleset.ac_system == "ascending"


def test_xp_award_writes_the_pins_and_never_trips_the_guard(tmp_path, games):
    data = games.get(TWIN_ID)
    database = _party(tmp_path, games, TWIN_ID)
    assert json.loads(_stored(database))["ruleset"].get("ac_system", "descending_thac0") == "descending_thac0"
    xp = XpService(database, data)
    preview = xp.encounter_preview("camp", "ref", participants=["a:pc-alice", "a:pc-bob"], monsters=ORC)
    AwardsService(database, data).confirm("camp", "ref", preview["id"])
    stored = json.loads(_stored(database))
    assert stored["ruleset"]["ac_system"] == "ascending"
    assert stored["classes"][0]["xp"] == 30          # 6 orcs × 10 XP, split two ways
    _player_save_ok(database, games)


def test_award_health_and_reversal_write_pinned_specs(tmp_path, games):
    data = games.get(TWIN_ID)
    database = _party(tmp_path, games, TWIN_ID)
    awards = AwardsService(database, data)
    preview = awards.preview("camp", "ref", [{"assignment_id": "pc-bob", "xp": 0,
                                              "coins": {"gp": 5}, "grants": []}])
    receipt = awards.confirm("camp", "ref", preview["id"])
    assert json.loads(_stored(database, "bob"))["ruleset"]["ac_system"] == "ascending"
    awards.health("camp", "ref", "pc-alice", "damage", 1, 1, "hurt-1")
    assert json.loads(_stored(database))["ruleset"]["ac_system"] == "ascending"
    awards.reverse("camp", "ref", receipt["id"], "undo-1")
    bob = json.loads(_stored(database, "bob"))
    assert bob["ruleset"]["ac_system"] == "ascending" and not bob.get("coins")
    _player_save_ok(database, games, "bob")


def test_party_stash_moves_write_pinned_specs_and_never_trip_the_guard(tmp_path, games):
    data = games.get(TWIN_ID)
    database = _party(tmp_path, games, TWIN_ID)
    stash = PartyStashService(database, data)
    stash.move(_owner(database, games), "char-alice", deposit=True, category="item",
               ref_id="arr", count=8)
    stored = json.loads(_stored(database))
    assert stored["ruleset"]["ac_system"] == "ascending" and stored["items"][0]["count"] == 12
    from aose.models.storage import StorageLocation
    contents, _ = stash.stash("camp")
    stash.move(_owner(database, games, "bob"), "char-bob", deposit=False, category="item",
               ref_id=contents.items[0].instance_id, dest=StorageLocation(kind="carried"), count=8)
    assert json.loads(_stored(database, "bob"))["ruleset"]["ac_system"] == "ascending"
    _player_save_ok(database, games)


def test_a_real_player_rules_change_is_still_refused(tmp_path, games):
    database = _party(tmp_path, games, TWIN_ID)
    PartyStashService(database, games.get(TWIN_ID)).move(
        _owner(database, games), "char-alice", deposit=True, category="item", ref_id="arr", count=1)
    owner = _owner(database, games)
    spec = pinned_spec(load_character("char-alice", owner), games.get(TWIN_ID))
    spec.ruleset = spec.ruleset.model_copy(update={"encumbrance": "none"})
    with pytest.raises(CharacterRulesConflict):
        save_character("char-alice", spec, owner)


def test_ose_characters_store_unchanged(tmp_path, games):
    ose = games.get("ose")
    from aose.web.auth.workspace import examples_by_game
    for path in examples_by_game(PROJECT_ROOT / "examples")["ose"]:
        text = CharacterSpec.model_validate_json(path.read_text(encoding="utf-8")).model_dump_json()
        assert load_pinned(text, ose).model_dump_json() == text, path.name
    database = _party(tmp_path, games, "ose")
    original = json.loads(_stored(database))["ruleset"]
    preview = XpService(database, ose).encounter_preview(
        "camp", "ref", participants=["a:pc-alice"], monsters=ORC)
    AwardsService(database, ose).confirm("camp", "ref", preview["id"])
    PartyStashService(database, ose).move(_owner(database, games), "char-alice", deposit=True,
                                          category="item", ref_id="arr", count=1)
    assert json.loads(_stored(database))["ruleset"] == original


def test_dolmenwood_examples_store_unchanged(tmp_path):
    """Phase 4c review M10: Ysolde (and any later Dolmenwood example) is
    unchanged by Dolmenwood's pins, and an XP award and a player's save write
    her back with the same rules."""
    from aose.data.games import Games
    from aose.paths import DATA_ROOT
    from aose.web.auth.workspace import examples_by_game
    real = Games.load(DATA_ROOT)
    dw = real.get("dolmenwood")
    paths = examples_by_game(PROJECT_ROOT / "examples")["dolmenwood"]
    assert [p.stem for p in paths] == ["ysolde_fennick"]
    for path in paths:
        text = CharacterSpec.model_validate_json(path.read_text(encoding="utf-8")).model_dump_json()
        assert load_pinned(text, dw).model_dump_json() == text, path.name

        database = Database(tmp_path / f"{path.stem}.sqlite3")
        CampaignService(database)
        spec = CharacterSpec.model_validate_json(text)
        with database.transaction() as conn:
            conn.execute("INSERT INTO campaigns(id,name,referee_uid,status,revision,ruleset,game) "
                         "VALUES ('camp','The Wood','ref','active',1,?,'dolmenwood')",
                         (spec.ruleset.model_dump_json(),))
            for uid in ("ref", "alice"):
                conn.execute("INSERT INTO members(id,campaign_id,uid,display_name) VALUES (?,?,?,?)",
                             ("member-" + uid, "camp", uid, uid.title()))
            conn.execute("INSERT INTO characters(id,owner_uid,spec,revision) VALUES (?,?,?,1)",
                         ("char-alice", "alice", text))
            conn.execute("INSERT INTO assignments(id,campaign_id,character_id,peer_shared) "
                         "VALUES ('pc-alice','camp','char-alice',1)")
        preview = XpService(database, dw).encounter_preview(
            "camp", "ref", participants=["a:pc-alice"], monsters=[{"name": "Bog troll", "xp": 100}])
        AwardsService(database, dw).confirm("camp", "ref", preview["id"])
        stored = json.loads(_stored(database))
        assert stored["ruleset"] == json.loads(text)["ruleset"]
        # 100 XP and her XP modifiers (a human's +10%, her prime ability's +5%).
        assert stored["classes"][0]["xp"] == json.loads(text)["classes"][0].get("xp", 0) + 115
        owner = HostedCharacters(database, "alice", real)
        mine = pinned_spec(load_character("char-alice", owner), dw)
        mine.notes = "a player edit"
        save_character("char-alice", mine, owner)
        assert json.loads(_stored(database))["ruleset"] == json.loads(text)["ruleset"]
