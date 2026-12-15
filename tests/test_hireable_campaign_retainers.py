"""Hireable characters in a campaign: an offer stays the referee's, locked
while it serves, and comes back on dismissal or when its employer leaves
(spec 2026-12-11-hireable-characters)."""
import random

import pytest

from aose.campaigns.retainer_pool import RetainerPoolService
from aose.campaigns.service import CampaignService
from aose.characters import hiring
from aose.characters.database import HostedCharacters
from aose.characters.storage import CharacterEmployed, save_character
from aose.data.games import Games
from aose.engine import retainers as engine
from aose.models import CharacterSpec
from tests.test_campaign_awards import character, data, error_status, party  # noqa: F401


@pytest.fixture
def pool(party, data):
    database, _ = party
    return database, RetainerPoolService(database, data)


def owner(database, data, uid):
    return HostedCharacters(database, uid, Games.from_packs({"ose": data}))


def offer_row(database, offer_id):
    with database.connect() as conn:
        return conn.execute(
            "SELECT r.*, ch.spec AS record, ch.owner_uid AS record_owner FROM campaign_retainers r "
            "LEFT JOIN characters ch ON ch.id=r.character_id WHERE r.id=?", (offer_id,)).fetchone()


def hire_sten(database, service, data):
    offer = service.generate("camp", "ref", name="Sten", class_id="fighter", race_id="human",
                             level=1, alignment="law", rng=random.Random(1))
    service.hire(owner(database, data, "alice"), "camp", "char-alice", offer)
    return offer


def test_a_hired_offer_is_locked_and_comes_back_on_dismissal(pool, data):
    database, service = pool
    offer = hire_sten(database, service, data)
    row = offer_row(database, offer)
    record = CharacterSpec.model_validate_json(row["record"])
    assert row["status"] == "hired" and record.for_hire and record.employment.offer_id == offer
    referee = owner(database, data, "ref")
    with pytest.raises(CharacterEmployed):
        save_character(row["character_id"], record, referee)
    error_status(lambda: service.withdraw("camp", "ref", offer), 409)
    # Alice's retainer earns XP, then she dismisses it
    alice = owner(database, data, "alice")
    spec, _ = character(database, "alice")
    [retainer] = spec.retainers
    engine.grant_retainer_xp(retainer, data, 300)
    earned = retainer.spec.classes[0].xp
    assert earned > 0
    where = hiring.dismiss("char-alice", spec, retainer.id, alice, data, database=database)
    assert where == hiring.REFEREE and spec.retainers == []
    row = offer_row(database, offer)
    back = CharacterSpec.model_validate_json(row["record"])
    assert row["status"] == "offered" and row["record_owner"] == "ref"
    assert back.employment is None and back.classes[0].xp == earned
    assert not back.ruleset.training                    # the offer's own rules
    save_character(row["character_id"], back, referee)  # unlocked


def test_leaving_the_campaign_gives_the_retainer_back(pool, data):
    database, service = pool
    offer = hire_sten(database, service, data)
    CampaignService(database, data).withdraw("camp", "alice", "pc-alice")
    assert character(database, "alice")[0].retainers == []
    assert offer_row(database, offer)["status"] == "offered"


def test_a_legacy_hire_goes_back_to_the_referee(pool, data):
    database, service = pool
    offer = hire_sten(database, service, data)
    # As hired before 2026-12-11: the referee's character gone, a snapshot kept.
    spec, _ = character(database, "alice")
    spec.retainers[0].character_id = None
    with database.transaction() as conn:
        old = conn.execute("SELECT character_id FROM campaign_retainers WHERE id=?", (offer,)).fetchone()[0]
        conn.execute("UPDATE campaign_retainers SET character_id=NULL WHERE id=?", (offer,))
        conn.execute("DELETE FROM characters WHERE id=?", (old,))
        conn.execute("UPDATE characters SET spec=? WHERE id='char-alice'", (spec.model_dump_json(),))
    where = hiring.dismiss("char-alice", spec, spec.retainers[0].id,
                           owner(database, data, "alice"), data, database=database)
    assert where == hiring.REFEREE
    row = offer_row(database, offer)
    assert row["status"] == "offered" and row["record_owner"] == "ref"
    assert CharacterSpec.model_validate_json(row["record"]).name == "Sten"


def test_players_own_for_hire_characters_follow_the_campaign_setting(pool, data):
    database, _ = party_db = pool
    alice = owner(database, data, "alice")
    merc = character(database, "bob")[0].model_copy(deep=True, update={
        "name": "Wat", "for_hire": True, "classes": character(database, "bob")[0].classes})
    save_character("merc", merc, alice)
    employer, _ = character(database, "alice")
    names = lambda **kw: [c["id"] for c in hiring.roster_candidates(  # noqa: E731
        "char-alice", employer, alice, data, **kw)]
    assert "merc" in names()                                          # outside a campaign
    assert "merc" not in names(campaign_id="camp", players_hire_own=False)
    assert "merc" in names(campaign_id="camp", players_hire_own=True)
    merc.hire_campaign_id = "camp"                                    # rolled for this campaign
    save_character("merc", merc, alice)
    assert "merc" in names(campaign_id="camp", players_hire_own=False)
    del party_db
