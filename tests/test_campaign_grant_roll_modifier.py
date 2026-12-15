"""The referee's Rune Granted modifier (4c Task 1, Ruling A83).

Under Strict Mode the player can't pick the modifier on a grant roll (DPB
p92: "The Referee may optionally apply additional modifiers ... usually from
-2 to +2"); the referee sets it per character on the campaign character page,
and the player's roll uses it. Outside a campaign (or out of Strict Mode) the
player's select works as before."""
import re
import sqlite3
from unittest.mock import patch

import pytest

from aose.campaigns.service import CampaignError, CampaignService
from aose.characters.database import Database, HostedCharacters
from aose.characters.storage import load_character, new_character_id, save_character
from aose.models import CharacterSpec, ClassEntry, RuleSet
from tests.conftest import create_campaign_as, request_join_as
from tests.test_campaign_dolmenwood import SPA, both  # noqa: F401  (fixture)
from tests.test_campaign_routes import complete_created_character

ABILITIES = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 13}


def _enchanter(level=2):
    return CharacterSpec(
        name="Wren", abilities=dict(ABILITIES), race_id="human", alignment="neutral",
        classes=[ClassEntry(class_id="enchanter", level=level, hp_rolls=[4] * level)],
        ruleset=RuleSet(game="dolmenwood"))


def _csrf(client, url="/campaigns"):
    return re.search(r'name="csrf" value="([^"]+)"', client.get(url).text).group(1)


class Party:
    def __init__(self, app, clients, cid, character_id, aid):
        self.app, self.cid, self.character_id, self.aid = app, cid, character_id, aid
        self.referee, self.player = clients["bob"], clients["eve"]
        self.service = CampaignService(app.state.database, app.state.games)
        self.owner = HostedCharacters(app.state.database, "uid-eve", games=app.state.games)

    def spec(self):
        return load_character(self.character_id, self.owner)

    def stamp(self):
        page = self.player.get(f"/character/{self.character_id}", headers=SPA).json()
        version = page["versions"][self.character_id]
        return {"revision": version["revision"], "character_identity": version["identity"]}

    def roll(self, modifier):
        return self.player.post(f"/character/{self.character_id}/grant-roll",
                                data={**self.stamp(), "roll_id": "rune_granted",
                                      "modifier": str(modifier)})

    def set_modifier(self, client, value):
        return client.post(f"/campaigns/{self.cid}/characters/{self.aid}/grant-roll-modifier",
                           data={"csrf": _csrf(client), "modifier": str(value)})


def _party(both, strict, spec=None):  # noqa: F811
    app, clients = both
    service = CampaignService(app.state.database, app.state.games)
    cid = create_campaign_as(service, "uid-bob", "The Wood", "Bob", game="dolmenwood",
                             strict=strict)["id"]
    token = service.invite(cid, "uid-bob")["token"]
    service.review_join(cid, "uid-bob", request_join_as(service, token, "uid-eve", "Eve")["id"], True)
    owner = HostedCharacters(app.state.database, "uid-eve", games=app.state.games)
    character_id = new_character_id()
    save_character(character_id, spec or _enchanter(), owner)
    complete_created_character(app, cid, "uid-eve", character_id)
    with app.state.database.connect() as conn:
        aid = conn.execute("SELECT id FROM assignments WHERE character_id=?",
                           (character_id,)).fetchone()["id"]
    return Party(app, clients, cid, character_id, aid)


@pytest.fixture
def strict_party(both):  # noqa: F811
    return _party(both, strict=True)


def test_strict_grant_roll_uses_the_referees_modifier(strict_party):
    p = strict_party
    assert p.roll(2).status_code == 400            # the player can't pick it (A83)
    assert p.set_modifier(p.referee, 1).status_code == 303
    sheet = p.player.get(f"/character/{p.character_id}", headers=SPA).json()["data"]["sheet"]
    assert sheet["strict_mode"] is True and sheet["grant_roll_modifier"] == 1
    html = p.player.get(f"/character/{p.character_id}").text
    assert "Referee&#39;s modifier: +1" in html or "Referee's modifier: +1" in html
    assert 'aria-label="Referee modifier"' not in html
    with patch("aose.engine.grant_rolls.roll_dice", return_value=5):
        assert p.roll(0).status_code == 303
    # 2d6 5, no Level bonus at Level 2 (DPB p92), the referee's +1
    assert p.spec().grant_rolls["rune_granted"][2] == 6


def test_the_referee_sees_the_select_named_from_data(strict_party):
    p = strict_party
    page = p.referee.get(f"/campaigns/{p.cid}/characters/{p.aid}", headers=SPA).json()["data"]
    assert page["grant_roll"] == {"label": "Rune Granted", "modifier": 0}
    p.set_modifier(p.referee, -2)
    page = p.referee.get(f"/campaigns/{p.cid}/characters/{p.aid}", headers=SPA).json()["data"]
    assert page["grant_roll"]["modifier"] == -2
    html = p.referee.get(f"/campaigns/{p.cid}/characters/{p.aid}").text
    assert "Rune Granted modifier" in html and "/grant-roll-modifier" in html
    # the player's view of the campaign sheet carries no control
    mine = p.player.get(f"/campaigns/{p.cid}/characters/{p.aid}", headers=SPA).json()["data"]
    assert mine.get("grant_roll") is None


def test_only_the_referee_sets_the_modifier(strict_party):
    p = strict_party
    revision = lambda: p.service.detail(p.cid, "uid-bob")["campaign"]["revision"]  # noqa: E731
    before = revision()
    assert p.set_modifier(p.player, 1).status_code == 403
    r = p.set_modifier(p.referee, 3)
    assert r.status_code == 400 and "The modifier runs from −2 to +2." in r.text
    assert p.service.grant_roll_modifier_for_character(p.character_id) == 0
    assert revision() == before
    with pytest.raises(CampaignError) as e:
        p.service.set_grant_roll_modifier(p.cid, "uid-eve", p.aid, 1)
    assert e.value.status_code == 403
    assert p.service.set_grant_roll_modifier(p.cid, "uid-bob", p.aid, -1) == \
        {"id": p.aid, "grant_roll_modifier": -1}
    assert p.service.grant_roll_modifier_for_character(p.character_id) == -1
    assert revision() == before + 1


def test_outside_strict_mode_the_players_select_still_works(both):  # noqa: F811
    p = _party(both, strict=False)
    p.set_modifier(p.referee, -2)                  # stored, but only Strict Mode reads it
    sheet = p.player.get(f"/character/{p.character_id}", headers=SPA).json()["data"]["sheet"]
    assert "grant_roll_modifier" not in sheet
    with patch("aose.engine.grant_rolls.roll_dice", return_value=5):
        assert p.roll(2).status_code == 303
    assert p.spec().grant_rolls["rune_granted"][2] == 7


def test_a_character_with_no_grant_rolls_takes_no_modifier(both):  # noqa: F811
    """Phase 4c review M7: a fighter makes no grant rolls, so a posted
    modifier (the page offers no select) is refused and nothing changes."""
    fighter = CharacterSpec(
        name="Ysolde", abilities=dict(ABILITIES), race_id="human", alignment="neutral",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        ruleset=RuleSet(game="dolmenwood"))
    p = _party(both, strict=True, spec=fighter)
    before = p.service.detail(p.cid, "uid-bob")["campaign"]["revision"]
    r = p.set_modifier(p.referee, 1)
    assert r.status_code == 400 and "makes no grant rolls" in r.text
    assert p.service.grant_roll_modifier_for_character(p.character_id) == 0
    assert p.service.detail(p.cid, "uid-bob")["campaign"]["revision"] == before


def _forge_rune(p, total):
    spec = p.spec()
    spec.grant_rolls = {"rune_granted": {2: total}}
    save_character(p.character_id, spec, p.owner)


def test_strict_content_check_holds_the_referees_modifier(strict_party):
    """Phase 4c review M7: under Strict Mode a new grant-roll total must be
    one the dice, the Level bonus and the referee's stored modifier make.
    2d6 at Level 2 with +1: 3 to 13."""
    from aose.campaigns.content import CampaignContentError
    p = strict_party
    assert p.set_modifier(p.referee, 1).status_code == 303
    with pytest.raises(CampaignContentError, match="not a grant roll the dice can make"):
        _forge_rune(p, 2)                          # would need a -1
    _forge_rune(p, 13)                             # 12 + 1
    assert p.spec().grant_rolls["rune_granted"][2] == 13


def test_outside_strict_the_content_check_keeps_the_referees_range(both):  # noqa: F811
    p = _party(both, strict=False)
    p.set_modifier(p.referee, 1)                   # not read outside Strict Mode
    _forge_rune(p, 0)                              # 2 - 2: the player may pick -2
    assert p.spec().grant_rolls["rune_granted"][2] == 0


_OLD_ASSIGNMENTS = """CREATE TABLE assignments (
        id TEXT PRIMARY KEY,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        character_id TEXT NOT NULL UNIQUE REFERENCES characters(id) ON DELETE CASCADE,
        peer_shared INTEGER NOT NULL DEFAULT 0 CHECK(peer_shared IN (0,1)),
        rules_overrides TEXT NOT NULL DEFAULT '{}',
        grandfathered_items TEXT NOT NULL DEFAULT '[]')"""


def test_assignment_column_migrates_idempotently(tmp_path):
    """A hosted DB from before the column: two starts add it once, default 0,
    keeping the row; an older build's insert (naming its own columns) still
    works on the new table."""
    from aose.campaigns.repository import ensure_schema
    path = tmp_path / "old.sqlite3"
    ensure_schema(Database(path))
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA foreign_keys = OFF")
    raw.execute("DROP TABLE assignments")
    raw.execute(_OLD_ASSIGNMENTS)
    raw.execute("INSERT INTO assignments(id,campaign_id,character_id) VALUES('a1','c1','ch1')")
    raw.commit()
    assert "grant_roll_modifier" not in {r[1] for r in raw.execute("PRAGMA table_info(assignments)")}
    raw.close()
    for _ in range(2):
        database = Database(path)
    with database.connect() as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(assignments)")]
        assert cols.count("grant_roll_modifier") == 1
        assert conn.execute("SELECT grant_roll_modifier FROM assignments WHERE id='a1'"
                            ).fetchone()[0] == 0
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("INSERT INTO assignments(id,campaign_id,character_id,peer_shared,"
                     "rules_overrides,grandfathered_items) VALUES('a2','c1','ch2',0,'{}','[]')")
        assert conn.execute("SELECT grant_roll_modifier FROM assignments WHERE id='a2'"
                            ).fetchone()[0] == 0
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE assignments SET grant_roll_modifier=3 WHERE id='a1'")


def test_a_fresh_database_has_the_column(tmp_path):
    from aose.campaigns.repository import ensure_schema
    database = Database(tmp_path / "fresh.sqlite3")
    ensure_schema(database)
    with database.connect() as conn:
        assert "grant_roll_modifier" in {r[1] for r in conn.execute("PRAGMA table_info(assignments)")}
