"""Turning Using disallowed weapons and armour off with barred gear worn
(Phase 4b review I2). One behaviour covers every route: the rule stays in
force for a character while it wears gear the rule let it put on, as two
weapons does, so the penalties and the magic block keep applying until the
gear comes off. The routes: a referee turns the rule off, a character made
under the rule joins a campaign without it (the only way in is a hire: an
existing character can't be added), and a for-hire character is hired by an
employer without it."""
import pytest
from fastapi.testclient import TestClient

from aose.campaigns.policy import (derive_effective_rules, grandfather_equipment_ids,
                                   grandfather_reasons)
from aose.campaigns.service import CampaignError, CampaignService
from aose.characters.database import HostedCharacters
from aose.characters.storage import load_character, new_character_id, save_character
from aose.data.games import Games, pinned_spec
from aose.engine import retainers
from aose.engine.armor_class import armor_class
from aose.engine.proficiency import disallowed_gear, gear_blocks_magic
from aose.models import CharacterSpec, ClassEntry, ItemInstance, RuleSet
from aose.paths import DATA_ROOT
from aose.web.app import create_app
from tests.conftest import create_campaign_as, request_join_as
from tests.test_campaign_dolmenwood import both  # noqa: F401
from tests.test_campaign_routes import complete_created_character
from tests.twin import EXAMPLES_DIR

GAMES = Games.load(DATA_ROOT)
ABILITIES = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 13, "CON": 10, "CHA": 13}
SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}


@pytest.fixture(scope="module")
def dw():
    return GAMES.get("dolmenwood")


def rules(on: bool) -> RuleSet:
    return RuleSet(game="dolmenwood", disallowed_gear=on)


def thief(on=True, items=(("chainmail", "armor"),), name="Tibbet", **extra):
    """A grimalkin thief (leather only, no shield) wearing ``items``."""
    spec = CharacterSpec(
        name=name, race_id="grimalkin", alignment="neutral", abilities=dict(ABILITIES),
        race_method="race_and_class",
        classes=[ClassEntry(class_id="thief", level=1, hp_rolls=[4])],
        items=[ItemInstance(instance_id=f"i_{cid}", catalog_id=cid, equip=slot)
               for cid, slot in items],
        ruleset=rules(on), **extra)
    return pinned_spec(spec, GAMES.get("dolmenwood"))


def ac(spec, data):
    return armor_class(spec, data)


# ── the policy (a referee turns the rule off) ─────────────────────────────

def test_policy_keeps_the_rule_while_barred_gear_is_worn(dw):
    spec = thief()
    effective = derive_effective_rules(spec, rules(True), rules(False), dw)
    assert effective.disallowed_gear
    assert "disallowed_gear" in grandfather_reasons(spec, rules(True), rules(False), dw)
    under = spec.model_copy(update={"ruleset": effective})
    assert disallowed_gear(under, dw).armour and gear_blocks_magic(under, dw)
    assert ac(under, dw) == ac(spec, dw)                 # the −2 still applies
    spec.items[0].equip = None                            # put down: the rule goes
    assert not derive_effective_rules(spec, rules(True), rules(False), dw).disallowed_gear


def test_policy_doesnt_keep_the_rule_for_allowed_gear(dw):
    spec = thief(items=(("leather_armour", "armor"),))
    assert not derive_effective_rules(spec, rules(True), rules(False), dw).disallowed_gear


def test_barred_instances_are_grandfathered(dw):
    spec = thief(items=(("chainmail", "armor"), ("dagger", "main_hand")))
    ids = grandfather_equipment_ids(spec, rules(True), rules(False), [], dw)
    assert ids == ["i_chainmail"]


# ── route 1: the referee turns the rule off in a campaign ─────────────────

class Camp:
    def __init__(self, app, clients):
        self.app, self.eve = app, clients["eve"]
        self.service = CampaignService(app.state.database, app.state.games)
        self.cid = create_campaign_as(self.service, "uid-bob", "The Wood", "Bob",
                                      ruleset=rules(True))["id"]
        token = self.service.invite(self.cid, "uid-bob")["token"]
        self.service.review_join(self.cid, "uid-bob", request_join_as(
            self.service, token, "uid-eve", "Eve")["id"], True)
        self.owner = HostedCharacters(app.state.database, "uid-eve", games=app.state.games)
        self.data = app.state.games.get("dolmenwood")

    def turn_off(self):
        self.service.update_rules(self.cid, "uid-bob", rules(False))

    def stamp(self, character_id):
        page = self.eve.get(f"/character/{character_id}", headers=SPA).json()
        version = page["versions"][character_id]
        return {"revision": version["revision"], "character_identity": version["identity"]}

    def post(self, character_id, path, **form):
        return self.eve.post(f"/character/{character_id}{path}",
                             data={**self.stamp(character_id), **form})


@pytest.fixture
def camp(both):  # noqa: F811
    return Camp(*both)


def test_referee_turning_the_rule_off_keeps_it_for_barred_gear(camp):
    character_id = new_character_id()
    save_character(character_id, thief(items=(("chainmail", "armor"),)), camp.owner)
    complete_created_character(camp.app, camp.cid, "uid-eve", character_id)
    before = load_character(character_id, camp.owner)
    worn_ac = ac(before, camp.data)
    camp.turn_off()
    spec = load_character(character_id, camp.owner)
    assert spec.ruleset.disallowed_gear                       # kept for this character
    assert ac(spec, camp.data) == worn_ac                     # still −2 for the chainmail
    assert gear_blocks_magic(spec, camp.data)
    sheet = camp.eve.get(f"/character/{character_id}", headers=SPA).json()["data"]
    assert "DPB p119" in str(sheet)                           # the warning stays
    # The kept rule lets the old chainmail back on, but no new barred gear.
    shield = ItemInstance(instance_id="i_shield", catalog_id="shield")
    spec.items.append(shield)
    save_character(character_id, spec, camp.owner)
    r = camp.post(character_id, "/inventory/unequip", category="item", instance_id="i_chainmail")
    assert r.status_code == 303, r.text
    r = camp.post(character_id, "/inventory/equip", category="item", instance_id="i_chainmail",
                  slot="armor")
    assert r.status_code == 303, r.text
    r = camp.post(character_id, "/inventory/equip", category="item", instance_id="i_shield",
                  slot="off_hand")
    assert r.status_code == 403, r.text
    assert "only gear already worn under it" in r.text
    assert load_character(character_id, camp.owner).items[-1].equip is None


# ── route 2: joining a campaign without the rule ──────────────────────────

def test_an_existing_character_cant_join_a_campaign(camp):
    character_id = new_character_id()
    save_character(character_id, thief(), camp.owner)
    camp.turn_off()
    with pytest.raises(CampaignError) as e:
        camp.service.assign(camp.cid, "uid-eve", character_id)
    assert e.value.status == 403


def test_hired_into_a_campaign_without_the_rule_keeps_it(camp):
    pc_id = new_character_id()
    save_character(pc_id, thief(name="Ada", items=()), camp.owner)
    complete_created_character(camp.app, camp.cid, "uid-eve", pc_id)
    camp.turn_off()
    pc = load_character(pc_id, camp.owner)
    assert not pc.ruleset.disallowed_gear
    npc = thief(name="Mog", for_hire=True)
    worn_ac = ac(npc, camp.data)
    retainer = retainers.hire(npc, pc, camp.data)
    assert retainer.spec.ruleset.disallowed_gear
    assert ac(retainer.spec, camp.data) == worn_ac
    assert gear_blocks_magic(retainer.spec, camp.data)


# ── route 3: a for-hire character hired by an employer without the rule ───

@pytest.fixture
def client_dw(tmp_path):
    app = create_app(games=GAMES, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.characters_dir = tmp_path / "characters"
    return c


def test_a_hire_by_an_employer_without_the_rule_keeps_it(client_dw, dw):
    save_character("ada", thief(on=False, name="Ada", items=()), client_dw.characters_dir)
    npc = thief(name="Mog", for_hire=True)
    worn_ac = ac(npc, dw)
    save_character("mog", npc, client_dw.characters_dir)
    r = client_dw.post("/character/ada/retainer/hire", data={"record_id": "mog"})
    assert r.status_code == 303, r.text
    [retainer] = load_character("ada", client_dw.characters_dir).retainers
    assert retainer.spec.ruleset.disallowed_gear
    assert ac(retainer.spec, dw) == worn_ac                   # −2 for the chainmail
    assert gear_blocks_magic(retainer.spec, dw)
    # Allowed gear only: the employer's rules, unchanged.
    save_character("pim", thief(name="Pim", for_hire=True, items=(("leather_armour", "armor"),)),
                   client_dw.characters_dir)
    r = client_dw.post("/character/ada/retainer/hire", data={"record_id": "pim"})
    assert r.status_code == 303, r.text
    pim = load_character("ada", client_dw.characters_dir).retainers[1]
    assert not pim.spec.ruleset.disallowed_gear
