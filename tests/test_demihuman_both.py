"""Demihumans "Both options" (PB p13, p18): each player decides the method.

Under ``demihumans == "both"`` a method step follows abilities: "Race and
class" goes on to the race step; "Demihuman class" replaces race and class
with one demihuman class, whose character never gets lifted restrictions,
human racial abilities or multiclassing even when the ruleset has them on.
"""
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, load_draft, save_draft
from aose.data.games import Games
from aose.data.loader import GameData
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.web.app import create_app
from tests.settings_helpers import SPA, start_draft, use_ruleset
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
ABILITIES = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}


@pytest.fixture(scope="module")
def game_data():
    return GameData.load(DATA_DIR)


def _make_client(tmp_path, ruleset):
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir(parents=True)
    settings_path = tmp_path / "settings.json"
    use_ruleset(settings_path, ruleset)
    app = create_app(data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=examples_dir,
                     settings_path=settings_path)
    client = TestClient(app, follow_redirects=False)
    client._drafts_dir = tmp_path / "drafts"
    client._characters_dir = tmp_path / "characters"
    return client


@pytest.fixture
def client(tmp_path):
    return _make_client(tmp_path, RuleSet(demihumans="both"))


def _rolled(client):
    """A draft past the preset step with abilities rolled and confirmed."""
    draft_id = start_draft(client)
    draft = load_draft(draft_id, client._drafts_dir)
    draft["abilities"] = dict(ABILITIES)
    save_draft(draft_id, draft, client._drafts_dir)
    r = client.post(f"/wizard/{draft_id}/abilities")
    assert r.status_code == 303
    return draft_id, r.headers["location"]


def _steps(client, draft_id, step):
    page = client.get(f"/wizard/{draft_id}/{step}", headers=SPA)
    assert page.status_code == 200, page.text
    return page.json()["data"]


def _finish(client, draft_id, class_id, name="Durin", alignment="law"):
    assert client.post(f"/wizard/{draft_id}/class", data={"class_id": class_id}).status_code == 303
    client.post(f"/wizard/{draft_id}/hp/roll")
    client.post(f"/wizard/{draft_id}/hp")
    client.post(f"/wizard/{draft_id}/identity", data={"name": name, "alignment": alignment})
    r = client.post(f"/wizard/{draft_id}/finalize")
    assert r.status_code == 303, r.text
    return load_character(r.headers["location"].split("/")[-1], client._characters_dir)


def test_method_step_only_under_both(tmp_path, client):
    draft_id, location = _rolled(client)
    assert location.endswith("/method")
    data = _steps(client, draft_id, "method")
    ids = [s["id"] for s in data["step_states"]]
    # Before a method is picked the race step is shown pending, so the
    # breadcrumb doesn't jump once the player picks.
    assert ids[ids.index("abilities"):ids.index("class") + 1] == ["abilities", "method", "race", "class"]
    assert {m["id"] for m in data["methods"]} == {"race_and_class", "demihuman_class"}
    for fixed in ("race_and_class", "demihuman_classes"):
        other = _make_client(tmp_path / fixed, RuleSet(demihumans=fixed))
        other_id, other_next = _rolled(other)
        assert not other_next.endswith("/method")
        assert "method" not in [s["id"] for s in _steps(other, other_id, other_next.rsplit("/", 1)[-1])["step_states"]]
        assert other.get(f"/wizard/{other_id}/method").status_code == 303
        assert other.post(f"/wizard/{other_id}/method",
                          data={"race_method": "demihuman_class"}).status_code == 400


def test_method_step_gates_race_and_class(client):
    draft_id, _ = _rolled(client)
    for step in ("race", "class"):
        r = client.get(f"/wizard/{draft_id}/{step}")
        assert r.status_code == 303 and r.headers["location"].endswith("/method")
    assert client.post(f"/wizard/{draft_id}/method", data={"race_method": "nope"}).status_code == 400


def test_demihuman_class_path_skips_race_and_offers_dwarf(client):
    draft_id, _ = _rolled(client)
    r = client.post(f"/wizard/{draft_id}/method", data={"race_method": "demihuman_class"})
    assert r.headers["location"].endswith("/class")
    data = _steps(client, draft_id, "class")
    assert "race" not in [s["id"] for s in data["step_states"]]
    offered = {c["id"] for c in data["classes"]}
    assert {"dwarf", "elf", "halfling", "fighter"} <= offered
    assert data["race_as_class_mode"] is True
    assert client.get(f"/wizard/{draft_id}/race").status_code == 303


def test_race_and_class_path_shows_race_step(client):
    draft_id, _ = _rolled(client)
    r = client.post(f"/wizard/{draft_id}/method", data={"race_method": "race_and_class"})
    assert r.headers["location"].endswith("/race")
    assert client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"}).status_code == 303
    data = _steps(client, draft_id, "class")
    offered = {c["id"] for c in data["classes"]}
    assert "dwarf" not in offered and "fighter" in offered
    assert data["race_as_class_mode"] is False


def test_changing_method_clears_race_and_class(client):
    draft_id, _ = _rolled(client)
    client.post(f"/wizard/{draft_id}/method", data={"race_method": "race_and_class"})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    # Re-posting the same method keeps the picks.
    client.post(f"/wizard/{draft_id}/method", data={"race_method": "race_and_class"})
    draft = load_draft(draft_id, client._drafts_dir)
    assert (draft["race_id"], draft["class_id"]) == ("dwarf", "fighter")
    r = client.post(f"/wizard/{draft_id}/method", data={"race_method": "demihuman_class"})
    assert r.headers["location"].endswith("/class")
    draft = load_draft(draft_id, client._drafts_dir)
    assert draft["race_method"] == "demihuman_class"
    assert "race_id" not in draft and "class_id" not in draft
    assert draft["abilities"] == ABILITIES


def test_demihuman_class_ignores_lift_and_multiclass(tmp_path, game_data):
    """Review Focus 4: lifted restrictions, human racial abilities and
    multiclassing are on, but a demihuman-class character gets none of them."""
    client = _make_client(tmp_path, RuleSet(
        demihumans="both", lift_demihuman_restrictions=True,
        human_racial_abilities=True, multiclassing=True))
    draft_id, _ = _rolled(client)
    client.post(f"/wizard/{draft_id}/method", data={"race_method": "demihuman_class"})
    data = _steps(client, draft_id, "class")
    assert data["multiclass_enabled"] is False
    assert client.post(f"/wizard/{draft_id}/class",
                       data={"class_id": ["fighter", "thief"]}).status_code == 400
    # A human fighter by demihuman class is not Blessed (no HP roll-twice)
    # and gets no optional +1 CHA / +1 CON.
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust")
    setup = _steps(client, draft_id, "class_setup")
    assert setup["hp_best_of"] is None
    client.post(f"/wizard/{draft_id}/method", data={"race_method": "race_and_class"})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust")
    assert _steps(client, draft_id, "class_setup")["hp_best_of"] == "Blessed"   # control
    client.post(f"/wizard/{draft_id}/method", data={"race_method": "demihuman_class"})
    spec = _finish(client, draft_id, "dwarf")
    assert spec.race_method == "demihuman_class" and spec.race_id == "dwarf"
    assert spec.abilities == {**ABILITIES}   # demihuman class: no racial modifiers
    assert spec.ruleset.lift_demihuman_restrictions is True

    from aose.engine.leveling import class_advancement
    from aose.sheet.view import build_sheet
    # The finalised dwarf's own level cap (12) holds on the sheet.
    capped = spec.model_copy(deep=True)
    capped.classes[0].level, capped.classes[0].xp = 12, 10_000_000
    sheet = build_sheet(capped, game_data)
    assert sheet is not None
    assert class_advancement(capped, game_data, capped.classes[0]).at_max
    # A race-side cap on a demihuman-class character still binds although the
    # ruleset lifts restrictions (they only apply to race-and-class characters).
    race = game_data.races["dwarf"].model_copy(update={"class_level_caps": {"dwarf": 2}})
    patched = replace(game_data, races={**game_data.races, "dwarf": race})
    two = spec.model_copy(deep=True)
    two.classes[0].level, two.classes[0].xp = 2, 10_000_000
    assert class_advancement(two, patched, two.classes[0]).at_max
    split = two.model_copy(update={"race_method": "race_and_class"})
    assert not class_advancement(split, patched, split.classes[0]).at_max


def test_finalised_character_records_method(client):
    draft_id, _ = _rolled(client)
    client.post(f"/wizard/{draft_id}/method", data={"race_method": "race_and_class"})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    spec = _finish(client, draft_id, "fighter")
    assert (spec.race_method, spec.race_id, spec.ruleset.demihumans) == ("race_and_class", "dwarf", "both")
    draft_id, _ = _rolled(client)
    client.post(f"/wizard/{draft_id}/method", data={"race_method": "demihuman_class"})
    spec = _finish(client, draft_id, "fighter")
    assert (spec.race_method, spec.race_id) == ("demihuman_class", "human")


def test_retainer_follows_hiring_method(game_data, monkeypatch):
    from aose.engine import retainers
    from aose.engine.retainers import generate_retainer, retainer_class_ids
    monkeypatch.setattr(retainers, "roll_abilities", lambda rng: {a: 10 for a in ABILITIES})
    pc = CharacterSpec(name="Gimli", abilities=ABILITIES, race_id="dwarf", alignment="law",
                       classes=[ClassEntry(class_id="dwarf", level=3, hp_rolls=[8, 8, 8])],
                       ruleset=RuleSet(demihumans="both", human_racial_abilities=True),
                       race_method="demihuman_class")
    assert "elf" in retainer_class_ids(pc, game_data)
    hired = generate_retainer(name="Hal", class_ids=["fighter"], level=1, race_id="human",
                              alignment="law", hiring_spec=pc, data=game_data)
    assert hired.spec.race_method == "demihuman_class"
    # No optional human +1 CHA / +1 CON for a demihuman-class hire.
    assert hired.spec.abilities["CHA"] == 10 and hired.spec.abilities["CON"] == 10
    split = pc.model_copy(update={"race_method": "race_and_class", "race_id": "human",
                                  "classes": [ClassEntry(class_id="fighter", hp_rolls=[8])]})
    assert "elf" not in retainer_class_ids(split, game_data)


# ── Campaign policy grandfathering (Review Focus 5) ───────────────────────

@pytest.fixture
def referee_db(tmp_path, game_data):
    from aose.campaigns.service import CampaignService
    from aose.characters.database import Database
    return CampaignService(Database(tmp_path / "campaigns.sqlite3"), Games.from_packs({"ose": game_data}))


def _assign(service, campaign_id, spec):
    from uuid import uuid4
    identity = uuid4().hex
    with service.database.transaction() as conn:
        conn.execute("INSERT INTO characters(id,owner_uid,spec,revision) VALUES(?,?,?,1)",
                     (identity, "referee", spec.model_dump_json()))
    rules = service.creation_rules(campaign_id, "referee")
    with service.database.transaction() as conn:
        return service.complete_creation(conn, campaign_id, "referee", identity, rules["rules_revision"])


def test_policy_both_to_fixed_grandfathers(referee_db, game_data):
    from aose.sheet.view import build_sheet
    from tests.conftest import create_campaign_as
    service = referee_db
    both = RuleSet(demihumans="both")
    campaign = create_campaign_as(service, "referee", "Keep", "Ref", ruleset=both)
    dwarf = CharacterSpec(name="Gimli", abilities=ABILITIES, race_id="dwarf", alignment="law",
                          classes=[ClassEntry(class_id="dwarf", hp_rolls=[8])],
                          ruleset=both, race_method="demihuman_class")
    split = CharacterSpec(name="Bard", abilities=ABILITIES, race_id="human", alignment="law",
                          classes=[ClassEntry(class_id="fighter", hp_rolls=[8])],
                          ruleset=both, race_method="race_and_class")
    dwarf_assignment = _assign(service, campaign["id"], dwarf)
    split_assignment = _assign(service, campaign["id"], split)

    service.update_rules(campaign["id"], "referee", RuleSet(demihumans="race_and_class"))
    result = service.sheet(campaign["id"], "referee", dwarf_assignment["id"])
    assert result["assignment"]["rules_overrides"] == {"demihumans": "both"}
    assert result["spec"].race_method == "demihuman_class"
    assert result["spec"].ruleset.demihumans == "both"
    assert build_sheet(result["spec"], game_data) is not None
    # The matching character needs no exception.
    assert service.sheet(campaign["id"], "referee", split_assignment["id"])["assignment"]["rules_overrides"] == {}
    assert service.creation_rules(campaign["id"], "referee")["ruleset"].demihumans == "race_and_class"

    # Back to "both": the exception is no longer needed.
    service.update_rules(campaign["id"], "referee", both)
    assert service.sheet(campaign["id"], "referee", dwarf_assignment["id"])["assignment"]["rules_overrides"] == {}


def test_policy_grandfather_reason(game_data):
    from aose.campaigns.policy import RETAINABLE_CHOICES, grandfather_reasons
    assert "demihumans" in RETAINABLE_CHOICES
    spec = CharacterSpec(name="Bard", abilities=ABILITIES, race_id="human", alignment="law",
                         classes=[ClassEntry(class_id="fighter", hp_rolls=[8])],
                         ruleset=RuleSet(demihumans="both"), race_method="race_and_class")
    reasons = grandfather_reasons(spec, spec.ruleset, RuleSet(demihumans="demihuman_classes"), game_data)
    assert reasons == {"demihumans": "The existing character was made with the other demihuman method."}


def test_policy_ignores_lift_and_human_abilities_for_demihuman_class(game_data):
    """Turning lift / human racial abilities off never grandfathers them for a
    demihuman-class character, which never had them."""
    from aose.campaigns.policy import derive_effective_rules
    old = RuleSet(demihumans="both", lift_demihuman_restrictions=True, human_racial_abilities=True)
    new = old.model_copy(update={"lift_demihuman_restrictions": False, "human_racial_abilities": False})
    for class_id, race_id in (("dwarf", "dwarf"), ("fighter", "human")):
        spec = CharacterSpec(name="X", abilities=ABILITIES, race_id=race_id, alignment="law",
                             classes=[ClassEntry(class_id=class_id, hp_rolls=[8])],
                             ruleset=old, race_method="demihuman_class")
        assert derive_effective_rules(spec, old, new, game_data) == new


def test_admission_requires_matching_method(game_data):
    from aose.campaigns.content import CampaignContentError, validate_campaign_creation
    spec = CharacterSpec(name="Gimli", abilities=ABILITIES, race_id="dwarf", alignment="law",
                         classes=[ClassEntry(class_id="dwarf", hp_rolls=[8])],
                         ruleset=RuleSet(demihumans="both"), race_method="demihuman_class")
    validate_campaign_creation(spec, RuleSet(demihumans="both"), game_data)
    validate_campaign_creation(spec, RuleSet(demihumans="demihuman_classes"), game_data)
    with pytest.raises(CampaignContentError):
        validate_campaign_creation(spec, RuleSet(demihumans="race_and_class"), game_data)
    human = spec.model_copy(update={"race_id": "human", "race_method": "race_and_class",
                                    "classes": [ClassEntry(class_id="fighter", hp_rolls=[8])]})
    validate_campaign_creation(human, RuleSet(demihumans="both"), game_data)
    with pytest.raises(CampaignContentError):
        validate_campaign_creation(human, RuleSet(demihumans="demihuman_classes"), game_data)


def test_method_page_renders_two_cards(client):
    draft_id, _ = _rolled(client)
    html = client.get(f"/wizard/{draft_id}/method").text
    assert 'action="/wizard/' + draft_id + '/method"' in html
    assert 'name="race_method"' in html
    assert 'value="race_and_class"' in html and 'value="demihuman_class"' in html
    assert "Race and class" in html and "Demihuman class" in html


# ── Retainers of a grandfathered character (fix round 1) ───────────────────

def _grandfathered_split_pc(game_data):
    """A race-and-class PC after its campaign switched to demihuman classes:
    its effective rules keep "both" (grandfathered), canonical is fixed."""
    from aose.campaigns.policy import derive_effective_rules
    pc = CharacterSpec(name="Bard", abilities=ABILITIES, race_id="human", alignment="law",
                       classes=[ClassEntry(class_id="fighter", level=3, hp_rolls=[8, 8, 8])],
                       ruleset=RuleSet(), race_method="race_and_class")
    canonical = RuleSet(demihumans="demihuman_classes")
    effective = derive_effective_rules(pc, pc.ruleset, canonical, game_data)
    assert effective.demihumans == "both"
    return pc.model_copy(update={"ruleset": effective}), canonical


def test_grandfathered_pc_can_hire_a_retainer(game_data):
    from aose.campaigns.content import validate_campaign_acquisitions
    from aose.engine.retainers import generate_retainer
    pc, canonical = _grandfathered_split_pc(game_data)
    hired = generate_retainer(name="Hal", class_ids=["thief"], level=1, race_id="human",
                              alignment="law", hiring_spec=pc, data=game_data)
    assert hired.spec.race_method == "race_and_class"
    after = pc.model_copy(deep=True)
    after.retainers.append(hired)
    validate_campaign_acquisitions(pc, after, pc.ruleset, game_data, canonical_rules=canonical)


def test_retainer_with_another_method_is_refused(game_data):
    from aose.campaigns.content import CampaignContentError, validate_campaign_acquisitions
    from aose.engine.retainers import generate_retainer
    pc, canonical = _grandfathered_split_pc(game_data)
    hired = generate_retainer(name="Hal", class_ids=["thief"], level=1, race_id="human",
                              alignment="law", hiring_spec=pc, data=game_data)
    # Forged: the hire claims the canonical method rather than its PC's.
    hired.spec.race_method = "demihuman_class"
    after = pc.model_copy(deep=True)
    after.retainers.append(hired)
    with pytest.raises(CampaignContentError, match="demihumans"):
        validate_campaign_acquisitions(pc, after, pc.ruleset, game_data, canonical_rules=canonical)
