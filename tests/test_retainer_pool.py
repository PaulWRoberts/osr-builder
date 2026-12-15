"""Retainers for hire: the referee's pool and a player's hire, atomically."""
import random

import pytest

from aose.campaigns.retainer_pool import RetainerPoolService
from aose.characters.database import HostedCharacters
from aose.data.games import Games
from aose.engine.alignment import allowed_alignments
from aose.engine.sources import class_allowed_for_race
from aose.models import CharacterSpec, RuleSet
from tests.test_campaign_awards import character, data, error_status, party  # noqa: F401


@pytest.fixture
def pool(party, data):
    database, _ = party
    return database, RetainerPoolService(database, data)


def owner(database, data, uid):
    return HostedCharacters(database, uid, Games.from_packs({"ose": data}))


def offers(database):
    """Every row, with ``npc``: the offered character's spec, or the hired snapshot."""
    with database.connect() as conn:
        return conn.execute(
            """SELECT r.*, COALESCE(ch.spec, r.spec) AS npc, ch.owner_uid AS npc_owner
               FROM campaign_retainers r LEFT JOIN characters ch ON ch.id=r.character_id
               ORDER BY r.created_at, r.rowid""").fetchall()


def test_only_the_referee_makes_offers_and_players_see_no_numbers(pool, data):
    database, service = pool
    offer = service.generate("camp", "ref", name="Sten", class_id="fighter", race_id="human",
                             level=1, alignment="law", note="1 gp a day",
                             rng=random.Random(1))
    error_status(lambda: service.generate("camp", "alice", class_id="fighter"), 403)
    ref_view = service.view("camp", "ref")
    [row] = ref_view["offered"]
    assert row["id"] == offer and row["name"] == "Sten" and row["note"] == "1 gp a day"
    assert row["stats"]["hp"] >= 1 and len(row["stats"]["abilities"]) == 6
    assert ref_view["options"]["classes"]
    player_view = service.view("camp", "alice")
    assert "stats" not in player_view["offered"][0] and "options" not in player_view
    assert [e["name"] for e in player_view["employers"]] == ["Ada"]
    error_status(lambda: service.view("camp", "stranger"), 404)


def test_a_random_offer_is_a_legal_retainer_under_the_campaign_rules(pool, data):
    database, service = pool
    for seed in range(12):
        service.generate("camp", "ref", class_id="random", race_id="random",
                         race_method=("race_and_class", "demihuman_class")[seed % 2],
                         level=2, alignment="random", rng=random.Random(seed))
    with database.connect() as conn:
        rules = RuleSet.model_validate_json(
            conn.execute("SELECT ruleset FROM campaigns WHERE id='camp'").fetchone()[0])
    for row in offers(database):
        spec = CharacterSpec.model_validate_json(row["npc"])
        cls = data.classes[spec.classes[0].class_id]
        assert not spec.ruleset.training and spec.retainers == []
        assert spec.alignment in allowed_alignments([cls])
        assert all(spec.abilities[ab.value] >= v for ab, v in cls.ability_requirements.items())
        if cls.race_locked:
            assert spec.race_id == cls.race_locked
        elif spec.race_method == "race_and_class":
            assert class_allowed_for_race(cls.id, data.races[spec.race_id], rules)
        assert spec.name                      # a blank name becomes race and class


def test_a_normal_human_offer_rolls_abilities_and_d4_hp(pool, data):
    database, service = pool
    service.generate("camp", "ref", class_id="normal_human", alignment="neutral",
                     rng=random.Random(5))
    spec = CharacterSpec.model_validate_json(offers(database)[0]["npc"])
    assert spec.monster.monster_id == "normal_human" and 1 <= spec.monster.hp_roll <= 4
    assert spec.name and spec.name != "Normal Human"   # a blank name is rolled for the race


def test_hiring_moves_the_offer_into_the_character_once(pool, data):
    database, service = pool
    offer = service.generate("camp", "ref", name="Sten", class_id="fighter", race_id="human",
                             level=1, alignment="law", rng=random.Random(1))
    [offered] = offers(database)
    assert offered["npc_owner"] == "ref"                         # the referee's own character
    rolled = CharacterSpec.model_validate_json(offered["npc"])
    _, before = character(database, "alice")
    assert service.hire(owner(database, data, "alice"), "camp", "char-alice", offer) == "Sten"
    spec, revision = character(database, "alice")
    [hired] = spec.retainers
    assert revision == before + 1
    assert hired.spec.abilities == rolled.abilities                # the referee's roll, kept
    assert hired.spec.classes[0].hp_rolls == rolled.classes[0].hp_rolls
    assert hired.spec.ruleset == spec.ruleset.model_copy(update={"training": False})
    assert hired.loyalty == 7                                      # CHA 10
    [row] = offers(database)
    assert row["status"] == "hired" and row["hired_by"] == "Ada"
    # the referee's copy stays, locked while it serves (hireable characters)
    assert row["character_id"] == offered["character_id"] and row["npc_owner"] == "ref"
    record = CharacterSpec.model_validate_json(row["npc"])
    assert record.employment.employer_id == "char-alice" and record.employment.offer_id == offer
    assert hired.character_id == offered["character_id"]
    assert service.view("camp", "alice")["offered"] == []
    assert service.view("camp", "ref")["hired"][0]["hired_by"] == "Ada"
    # a second hire of the same retainer is refused, and changes nothing
    error_status(lambda: service.hire(owner(database, data, "bob"), "camp", "char-bob", offer), 409)
    assert character(database, "bob")[0].retainers == []


def test_hire_is_only_into_your_own_campaign_character(pool, data):
    database, service = pool
    offer = service.generate("camp", "ref", class_id="fighter", race_id="human",
                             alignment="law", rng=random.Random(1))
    # bob's handle naming alice's character
    error_status(lambda: service.hire(owner(database, data, "bob"), "camp", "char-alice", offer), 404)
    with database.transaction() as conn:
        conn.execute("DELETE FROM assignments WHERE id='pc-alice'")
    error_status(lambda: service.hire(owner(database, data, "alice"), "camp", "char-alice", offer), 404)
    assert offers(database)[0]["status"] == "offered"


def test_hire_follows_the_sheet_rules(pool, data):
    """No retainer above the employer's level; none past the CHA limit."""
    database, service = pool
    high = service.generate("camp", "ref", name="Vet", class_id="fighter", race_id="human",
                            level=3, alignment="law", rng=random.Random(1))
    view = service.view("camp", "alice")
    assert "lower-level" in view["employers"][0]["refusals"][high]
    error_status(lambda: service.hire(owner(database, data, "alice"), "camp", "char-alice", high), 400)
    from aose.engine.ability_mods import max_retainers
    for _ in range(max_retainers(10)):
        offer = service.generate("camp", "ref", class_id="normal_human", alignment="law",
                                 rng=random.Random(2))
        service.hire(owner(database, data, "bob"), "camp", "char-bob", offer)
    one_more = service.generate("camp", "ref", class_id="normal_human", alignment="law",
                                rng=random.Random(3))
    error_status(lambda: service.hire(owner(database, data, "bob"), "camp", "char-bob", one_more), 400)


def test_referee_sets_terms_and_withdraws(pool, data):
    database, service = pool
    offer = service.generate("camp", "ref", name="Sten", class_id="fighter", race_id="human",
                             alignment="law", rng=random.Random(1))
    service.edit("camp", "ref", offer, 1, note="Half share")
    [row] = service.view("camp", "alice")["offered"]
    assert (row["name"], row["note"], row["revision"]) == ("Sten", "Half share", 2)
    error_status(lambda: service.edit("camp", "ref", offer, 1, note=""), 409)
    error_status(lambda: service.edit("camp", "alice", offer, 2, note=""), 403)
    error_status(lambda: service.withdraw("camp", "alice", offer), 403)
    character_id = offers(database)[0]["character_id"]
    service.withdraw("camp", "ref", offer)                       # the sheet goes too
    assert offers(database) == []
    with database.connect() as conn:
        assert conn.execute("SELECT 1 FROM characters WHERE id=?", (character_id,)).fetchone() is None
    error_status(lambda: service.hire(owner(database, data, "alice"), "camp", "char-alice", offer), 404)


def test_the_offer_is_the_referees_sheet_until_hired(pool, data):
    """The referee manages the offer on its own sheet (here: a rename) and the
    hire takes it as it then stands; deleting the sheet withdraws the offer."""
    from aose.characters.storage import delete_character, load_character, save_character
    database, service = pool
    offer = service.generate("camp", "ref", name="Sten", class_id="fighter", race_id="human",
                             alignment="law", rng=random.Random(1))
    character_id = offers(database)[0]["character_id"]
    assert service.offered_character_ids("ref") == {character_id}
    assert service.offer_for_character(character_id)["campaign"] == "Delvers"
    referee = owner(database, data, "ref")
    spec = load_character(character_id, referee)
    spec.name = "Sten the Bold"
    save_character(character_id, spec, referee)
    service.hire(owner(database, data, "bob"), "camp", "char-bob", offer)
    assert character(database, "bob")[0].retainers[0].spec.name == "Sten the Bold"
    service.generate("camp", "ref", class_id="fighter", race_id="human",
                     alignment="law", rng=random.Random(2))
    assert service.offered_count("camp") == 1
    delete_character(offers(database)[-1]["character_id"], referee)
    assert service.offered_count("camp") == 0 and len(offers(database)) == 1   # the hired row stays


def test_a_referee_handover_hands_over_the_offered_sheets(pool, data):
    from aose.campaigns.service import CampaignService
    database, service = pool
    service.generate("camp", "ref", class_id="fighter", race_id="human", alignment="law",
                     rng=random.Random(1))
    with database.transaction() as conn:
        conn.execute("INSERT INTO nominations(id,campaign_id,nominee_uid,expires_at,status) "
                     "VALUES ('nom','camp','alice',9999999999,'pending')")
    CampaignService(database).respond_nomination("camp", "alice", "nom", True)
    assert offers(database)[0]["npc_owner"] == "alice"
    assert service.offered_character_ids("alice") and not service.offered_character_ids("ref")


def test_bad_picks_are_refused(pool, data):
    database, service = pool
    error_status(lambda: service.generate("camp", "ref", class_id="no_such_class"), 400)
    error_status(lambda: service.generate("camp", "ref", class_id="fighter", level=0), 400)
    with database.transaction() as conn:        # the rules leave the method open: it is picked
        conn.execute("UPDATE campaigns SET ruleset=? WHERE id='camp'",
                     (RuleSet(demihumans="both").model_dump_json(),))
    error_status(lambda: service.generate("camp", "ref", class_id="fighter",
                                          race_method="random"), 400)
    service.generate("camp", "ref", class_id="fighter", race_method="demihuman_class",
                     alignment="law")
    assert CharacterSpec.model_validate_json(offers(database)[-1]["npc"]).race_method == "demihuman_class"
    with database.transaction() as conn:
        conn.execute("UPDATE campaigns SET status='archived' WHERE id='camp'")
    error_status(lambda: service.generate("camp", "ref", class_id="fighter"), 409)


# ── the pool by game (two games, Phase 4a Task 6) ──────────────────────────

@pytest.fixture(scope="module")
def dw_data():
    from aose.data.games import Games
    from aose.paths import DATA_ROOT
    return Games.load(DATA_ROOT).get("dolmenwood")


@pytest.fixture
def dw_campaign(tmp_path, dw_data):
    from aose.campaigns.service import CampaignService
    from aose.characters.database import Database
    from aose.data.games import apply_pins          # as a campaign is made
    database = Database(tmp_path / "dw.sqlite3")
    CampaignService(database)
    with database.transaction() as conn:
        conn.execute("INSERT INTO campaigns(id,name,referee_uid,status,revision,ruleset,game) "
                     "VALUES ('wood','The Wood','ref','active',1,?,'dolmenwood')",
                     (apply_pins(RuleSet(game="dolmenwood"), dw_data).model_dump_json(),))
        conn.execute("INSERT INTO members(id,campaign_id,uid,display_name) "
                     "VALUES ('m-ref','wood','ref','Ref')")
    return database, RetainerPoolService(database, dw_data)


def test_dolmenwood_pool_offer_uses_the_offers(dw_campaign):
    """DPB p135: the referee picks one of the wage offers, read by kind:
    townsfolk take its daily rate and no share, a classed hire its share."""
    database, service = dw_campaign
    error_status(lambda: service.generate(
        "wood", "ref", class_id="townsfolk", race_method="race_and_class",
        alignment="neutral", wage_gp="1", share="half", rng=random.Random(1)), 400)
    hob = service.generate("wood", "ref", class_id="townsfolk", race_method="race_and_class",
                           alignment="neutral", offer="mean", rng=random.Random(1))
    tib = service.generate("wood", "ref", class_id="fighter", race_id="human",
                           race_method="race_and_class", alignment="neutral",
                           offer="poor", rng=random.Random(2))
    view = {o["id"]: o for o in service.view("wood", "ref")["offered"]}
    assert view[hob]["terms_text"] == "0.2gp a day · no share"
    assert (view[hob]["wage_gp"], view[hob]["offer"]) == (0.2, "mean")
    assert view[tib]["terms_text"] == "no fee · third share"
    assert view[tib]["offer"] == "poor"
    service.edit("wood", "ref", tib, 1, note="", offer="decent")
    rows = {r["id"]: r for r in offers(database)}
    assert (rows[tib]["wage_cp"], rows[tib]["share"]) == (0, "two_thirds")
    assert (rows[hob]["wage_cp"], rows[hob]["wage_gp"]) == (20, 0)
    service.edit("wood", "ref", hob, 1, note="keen")                   # terms left as they are
    assert {r["id"]: r for r in offers(database)}[hob]["wage_cp"] == 20
    error_status(lambda: service.edit("wood", "ref", tib, 2, note="", offer="princely"), 400)
    error_status(lambda: service.edit("wood", "ref", tib, 2, note="", wage_gp="3"), 400)


def test_ose_pool_terms_unchanged(pool, data):
    database, service = pool
    offer = service.generate("camp", "ref", name="Sten", class_id="fighter", race_id="human",
                             alignment="law", wage_gp="3", share="full", rng=random.Random(1))
    [row] = offers(database)
    assert (row["wage_cp"], row["wage_gp"], row["share"]) == (300, 3, "full")
    [view] = service.view("camp", "ref")["offered"]
    assert view["terms_text"] == "3gp a day · full share" and view["wage_gp"] == 3
    error_status(lambda: service.edit("camp", "ref", offer, 1, note="", share="third"), 400)
    error_status(lambda: service.edit("camp", "ref", offer, 1, note="", wage_gp="1.5"), 400)
    error_status(lambda: service.generate("camp", "ref", class_id="fighter", race_id="human",
                                          alignment="law", offer="mean"), 400)


def test_pool_alignments_come_from_the_engine(pool, data):
    import aose.campaigns.retainer_pool as retainer_pool
    from aose.engine import alignment
    _, service = pool
    assert not hasattr(retainer_pool, "ALIGNMENTS")
    for options in service.view("camp", "ref")["options"]["classes"].values():
        for c in options:
            assert c["alignments"] == [a for a in alignment.ORDER
                                       if a in allowed_alignments([data.classes[c["id"]]])]


def test_the_method_message_names_the_games_terms(dw_campaign, dw_data):
    _, service = dw_campaign
    from aose.campaigns.service import CampaignError
    with pytest.raises(CampaignError) as error:
        service.generate("wood", "ref", class_id="fighter", race_method="random", offer="standard")
    terms = dw_data.game.terms
    assert str(error.value) == (f"Choose {terms.race.lower()} and class, "
                                f"or a {terms.race_class.lower()}.")
