"""Dolmenwood kindred backgrounds (two-games Phase 4b Task 7): each kindred's
background table (DPB book pages 34, 38, 42, 46, 50, 54; d20, and d100 for
humans) runs on the secondary-skills engine. A background is optional (DPB
p19: "Optionally, select a background"): rolled or chosen, or left blank.
OSE's Secondary Skills rule is unchanged."""
import random
import shutil

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from aose.characters import load_character
from aose.characters.drafts import load_draft, save_draft
from aose.data.games import Games, pinned_spec
from aose.data.loader import GameData
from aose.engine.secondary_skills import entry_for, roll_step, selectable_names, table_for
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.models.race import BackgroundTable
from aose.paths import DATA_ROOT
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from tests.conftest import set_strict
from tests.twin import EXAMPLES_DIR, FIXTURE_PACK

SPA = {"X-AOSE-SPA": "1"}
ABILITIES = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 13}
KINDREDS = ("breggle", "elf", "grimalkin", "human", "mossling", "woodgrue")

D20 = {
    "breggle": ["Alchemist’s assistant", "Angler", "Beekeeper", "Blacksmith", "Brewer",
                "Chandler", "Devil goat handler", "Gambler", "Grave digger", "Merchant",
                "Onion farmer", "Page", "Pig farmer", "Servant", "Smuggler",
                "Sorcerer’s assistant", "Standard-bearer", "Thatcher", "Turnip farmer",
                "Vagrant"],
    "elf": ["Chronicler", "Coiffeur", "Confectioner", "Courtier", "Dream thief",
            "Elk hunter", "Explorer", "Frost sculptor", "Harpist", "Highway robber",
            "Librarian", "Mountebank", "Nut forager", "Peacock trainer", "Poet",
            "Swordsmith", "Tailor", "Thespian", "Unicorn handler", "Vintner"],
    "grimalkin": ["Alchemist’s aide", "Angler", "Barber", "Card-sharp", "Catnip brewer",
                  "Clothier", "Duellist", "Highway robber", "Knifemaker", "Libertine",
                  "Mariner", "Pheasant poacher", "Rat hunter", "Spy", "Stage magician",
                  "Swindler", "Thespian", "Trapper / furrier", "Vole farmer", "Weasel tamer"],
    "mossling": ["Bark tailor", "Boar hunter", "Cheesemaker", "Compost raker", "Fungologist",
                 "Fungus farmer", "Gambler", "Horn blower", "Moss brewer", "Moss farmer",
                 "Night forager", "Oracle’s apprentice", "Pipe maker", "Sausage maker",
                 "Squirrel trainer", "Swineherd", "Tavernkeep", "Vagrant", "Worm farmer",
                 "Yeast farmer"],
    "woodgrue": ["Circus performer", "Convicted arsonist", "Court jester", "Crow hunter",
                 "Dung collector", "Egg thief", "Errant piper", "Firework maker",
                 "Fungus trader", "Juggler", "Maggot farmer", "Mead brewer", "Moth trapper",
                 "Mushroom forager", "Pedlar", "Pipe carver", "Ragpicker", "Tent maker",
                 "Tomb robber", "Wizard’s servant"],
}
# DPB p46: (first d100 face, name); a row runs to the next row's first face.
HUMAN = [(1, "Actor"), (2, "Angler"), (6, "Animal trainer"), (7, "Apothecary"), (8, "Baker"),
         (11, "Barber"), (12, "Beekeeper"), (13, "Beggar"), (16, "Blacksmith"),
         (19, "Bookbinder"), (20, "Brewer"), (22, "Butcher"), (25, "Carpenter"),
         (29, "Cartographer"), (30, "Cattle farmer"), (33, "Chandler"), (34, "Cheesemaker"),
         (35, "Cobbler"), (36, "Cooper"), (37, "Dockhand"), (38, "Fortune-teller"),
         (39, "Fur trapper"), (40, "Gambler"), (42, "Glassblower"), (43, "Grave digger"),
         (44, "Hog farmer"), (46, "Hunter"), (50, "Jester"), (51, "Jeweller"),
         (52, "Leather worker"), (53, "Locksmith"), (54, "Merchant"), (55, "Miner"),
         (57, "Outlaw"), (59, "Pedlar"), (61, "Pilgrim"), (62, "Poacher"), (64, "Potter"),
         (65, "Roper"), (66, "Sailor"), (67, "Scribe"), (68, "Servant"),
         (72, "Sheep farmer"), (74, "Shipwright"), (75, "Smuggler"), (76, "Stable hand"),
         (77, "Stonemason"), (78, "Swindler"), (79, "Tailor"), (80, "Tax collector"),
         (81, "Thatcher"), (82, "Turnip farmer"), (85, "Unicorn hunter"), (86, "Vagrant"),
         (88, "Wainwright"), (89, "Wayfarer"), (91, "Weaver"), (93, "Wheat farmer"),
         (96, "Wizard’s assistant"), (97, "Woodcutter")]


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


@pytest.fixture(scope="module")
def ose(games):
    return games.get("ose")


# ── The tables ─────────────────────────────────────────────────────────────

def test_every_kindred_has_its_table(dw):
    assert {r: dw.races[r].backgrounds.die for r in KINDREDS} == {
        **{r: 20 for r in KINDREDS}, "human": 100}
    assert entry_for(dw.races["human"].backgrounds.entries, 85).name == "Unicorn hunter"
    assert entry_for(dw.races["breggle"].backgrounds.entries, 16).name == "Sorcerer’s assistant"
    for race_id, names in D20.items():
        table = dw.races[race_id].backgrounds
        assert [e.name for e in table.entries] == names, race_id
        assert all(e.weight == 1 for e in table.entries), race_id
        assert table.label == "Background"
    human = dw.races["human"].backgrounds.entries
    for (first, name), (after, _) in zip(HUMAN, HUMAN[1:] + [(101, None)]):
        for face in range(first, after):
            assert entry_for(human, face).name == name, face
    assert [e.name for e in human] == [n for _, n in HUMAN]
    assert {r: dw.races[r].backgrounds.page for r in KINDREDS} == {
        "breggle": "DPB p34", "elf": "DPB p38", "grimalkin": "DPB p42",
        "human": "DPB p46", "mossling": "DPB p50", "woodgrue": "DPB p54"}


def _entries(n, **extra):
    return [{"name": f"Trade {i}", "weight": 1, **extra} for i in range(n)]


def test_a_background_table_must_fill_its_die():
    BackgroundTable(page="x", die=20, entries=_entries(20))
    with pytest.raises(ValidationError, match="sum to 20"):
        BackgroundTable(page="x", die=20, entries=_entries(19))
    with pytest.raises(ValidationError, match="roll_twice"):
        BackgroundTable(page="x", die=20, entries=_entries(19) + [
            {"name": "Roll twice", "weight": 1, "roll_twice": True}])
    with pytest.raises(ValidationError):
        BackgroundTable(page="x", die=12, entries=_entries(12))


def test_loader_rejects_a_bad_background_table(tmp_path):
    pack = tmp_path / "dolmenwood"
    shutil.copytree(FIXTURE_PACK, pack)
    race = pack / "races" / "fx_moss.yaml"
    good = race.read_text(encoding="utf-8")
    rows = "".join(f"  - {{name: Trade {i}, weight: 1}}\n" for i in range(20))
    race.write_text(good + f"backgrounds:\n  page: FX p50\n  die: 20\n  entries:\n{rows}",
                    encoding="utf-8")
    assert GameData.load(pack).races["fx_moss"].backgrounds.die == 20
    race.write_text(good + "backgrounds:\n  page: FX p50\n  die: 20\n  entries:\n"
                    + rows.replace("weight: 1}", "weight: 2}", 1), encoding="utf-8")
    with pytest.raises(ValidationError, match="sum to 20"):
        GameData.load(pack)


# ── The engine ─────────────────────────────────────────────────────────────

def test_table_for_prefers_the_kindred(dw, ose):
    elf = table_for(dw.races["elf"], dw, RuleSet(game="dolmenwood"))
    assert (elf.die, elf.label, elf.optional) == (20, "Background", True)
    assert elf.entries == dw.races["elf"].backgrounds.entries
    # the kindred table wins even where the pack's rule were on
    assert table_for(dw.races["human"], dw, RuleSet(secondary_skills=True)).die == 100
    assert table_for(None, dw, RuleSet(game="dolmenwood")) is None
    rule = table_for(ose.races["human"], ose, RuleSet(secondary_skills=True))
    assert (rule.die, rule.label, rule.optional) == (100, "Secondary skill", False)
    assert rule.entries == ose.secondary_skills
    assert table_for(ose.races["elf"], ose, RuleSet()) is None


def test_roll_step_rolls_the_tables_die(dw):
    """No die argument: the weights fill the d20, so 1d(sum) is the die."""
    entries = dw.races["breggle"].backgrounds.entries
    rng = random.Random(7)
    values = {roll_step(entries, [], rng)["value"] for _ in range(400)}
    assert values == set(range(1, 21))
    step = roll_step(entries, [], random.Random(1))
    assert step["status"] == "kept" and step["name"] == entries[step["value"] - 1].name


def test_kindred_class_uses_its_kindred_table(dw):
    for class_id in ("breggle", "elf", "grimalkin", "mossling", "woodgrue"):
        race = dw.races[dw.classes[class_id].race_locked]
        assert table_for(race, dw, RuleSet(game="dolmenwood")).entries == race.backgrounds.entries


# ── The wizard ─────────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path, games):
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.tmp = tmp_path
    return c


def _draft(client, draft_id):
    return load_draft(draft_id, client.tmp / "drafts")


def to_identity(client, race_id, class_id, method="race_and_class") -> str:
    """A new Dolmenwood draft at the identity step, its age (and lifespan) rolled."""
    r = client.get("/wizard/new?game=dolmenwood")
    assert r.status_code == 303, r.text
    draft_id = r.headers["location"].strip("/").split("/")[1]
    draft = _draft(client, draft_id)
    draft["abilities"] = dict(ABILITIES)
    save_draft(draft_id, draft, client.tmp / "drafts")
    steps = [("abilities", {}), ("method", {"race_method": method})]
    if method == "race_and_class":
        steps.append(("race", {"race_id": race_id}))
    for step, form in steps:
        assert client.post(f"/wizard/{draft_id}/{step}", data=form).status_code == 303, step
    return after_race(client, draft_id, class_id)


def after_race(client, draft_id, class_id) -> str:
    """From the class step on, to the identity step."""
    for step, form in (("class", {"class_id": class_id}), ("adjust", {}), ("hp/roll", None),
                       ("hp", None), ("identity/age-roll", None)):
        assert client.post(f"/wizard/{draft_id}/{step}", data=form).status_code == 303, step
    draft = _draft(client, draft_id)
    for gid in draft.get("_feature_choice_group_ids", []):
        if gid not in draft.get("feature_choices", {}):
            client.post(f"/wizard/{draft_id}/feature-choices/roll", data={"group_id": gid})
    client.post(f"/wizard/{draft_id}/identity/lifespan-roll")   # 400 for immortal kindreds
    return draft_id


def identity_view(client, draft_id) -> dict:
    r = client.get(f"/wizard/{draft_id}/identity", headers=SPA)
    assert r.status_code == 200, r.text
    return r.json()["data"]


FORM = {"name": "Wren", "alignment": "neutral"}


@pytest.mark.parametrize("race_id", KINDREDS)
def test_wizard_offers_an_optional_background(client, dw, race_id):
    draft_id = to_identity(client, race_id, "fighter")
    view = identity_view(client, draft_id)
    table = dw.races[race_id].backgrounds
    assert view["show_skill"] is True
    assert (view["skill_label"], view["skill_die"], view["skill_optional"]) == (
        "Background", table.die, True)
    assert view["skills"] == selectable_names(table.entries)
    # a roll stores one background from the kindred's own table
    assert client.post(f"/wizard/{draft_id}/identity/skill-roll", data=FORM).status_code == 303
    draft = _draft(client, draft_id)
    [rolled] = draft["secondary_skill"]
    assert rolled == entry_for(table.entries, draft["skill_rolls"][0]["value"]).name
    assert 1 <= draft["skill_rolls"][0]["value"] <= table.die
    r = client.post(f"/wizard/{draft_id}/identity", data=FORM)
    assert r.status_code == 303 and r.headers["location"].endswith("/equipment"), r.text
    assert _draft(client, draft_id)["secondary_skill"] == [rolled]


def test_a_background_may_be_chosen_or_left_blank(client, dw):
    blank = to_identity(client, "human", "fighter")
    page = client.get(f"/wizard/{blank}/identity").text      # the SSR markup
    assert "<legend>Background</legend>" in page and "Roll background" in page
    assert "Choose a background" in page and "Secondary Skill" not in page
    r = client.post(f"/wizard/{blank}/identity", data=FORM)
    assert r.status_code == 303 and r.headers["location"].endswith("/equipment"), r.text
    assert "secondary_skill" not in _draft(client, blank)
    chosen = to_identity(client, "grimalkin", "fighter")
    r = client.post(f"/wizard/{chosen}/identity", data={**FORM, "secondary_skill": "Spy"})
    assert r.status_code == 303, r.text
    assert _draft(client, chosen)["secondary_skill"] == ["Spy"]
    # another kindred's background is refused
    other = to_identity(client, "elf", "fighter")
    r = client.post(f"/wizard/{other}/identity", data={**FORM, "secondary_skill": "Spy"})
    assert r.status_code == 400


def test_a_kindred_change_drops_the_old_background(client):
    draft_id = to_identity(client, "grimalkin", "fighter")
    assert client.post(f"/wizard/{draft_id}/identity",
                       data={**FORM, "secondary_skill": "Vole farmer"}).status_code == 303
    assert client.post(f"/wizard/{draft_id}/race", data={"race_id": "elf"}).status_code == 303
    after_race(client, draft_id, "fighter")
    view = identity_view(client, draft_id)
    assert view["current_skills"] == [] and view["skill_rolled"] is False
    assert "Vole farmer" not in view["skills"]



def test_changing_kindred_clears_the_background(client):
    """4b-7.2: the background belongs to the table it came from, so a name on
    both tables (breggle and human "Angler") still goes when the kindred changes."""
    draft_id = to_identity(client, "breggle", "fighter")
    assert client.post(f"/wizard/{draft_id}/identity",
                       data={**FORM, "secondary_skill": "Angler"}).status_code == 303
    assert _draft(client, draft_id)["skill_table"] == "breggle"
    assert client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"}).status_code == 303
    after_race(client, draft_id, "fighter")
    view = identity_view(client, draft_id)
    assert view["current_skills"] == [] and view["skill_rolled"] is False
    r = client.post(f"/wizard/{draft_id}/identity", data=FORM)
    assert r.status_code == 303, r.text
    assert "secondary_skill" not in _draft(client, draft_id)


def test_changing_kindred_class_clears_the_background(client):
    """A kindred-class's table is its kindred's: breggle to mossling (both
    list "Gambler") drops the breggle background, rolled or chosen."""
    draft_id = to_identity(client, None, "breggle", method="demihuman_class")
    assert client.post(f"/wizard/{draft_id}/identity",
                       data={**FORM, "secondary_skill": "Gambler"}).status_code == 303
    after_race(client, draft_id, "mossling")
    assert _draft(client, draft_id)["race_id"] == "mossling"
    view = identity_view(client, draft_id)
    assert view["current_skills"] == [] and view["skill_rolled"] is False
    # a rolled background goes the same way
    assert client.post(f"/wizard/{draft_id}/identity/skill-roll", data=FORM).status_code == 303
    assert _draft(client, draft_id)["skill_table"] == "mossling"
    after_race(client, draft_id, "breggle")
    # the identity step (which a kindred change sends you back to) drops it
    assert identity_view(client, draft_id)["current_skills"] == []
    assert "skill_table" not in _draft(client, draft_id)


def test_strict_mode_allows_a_hand_pick_but_locks_the_reroll(client, monkeypatch):
    """4b-7.6: the book says "select" (DPB p19), so Strict Mode keeps the hand
    pick; once a background is rolled it is locked, and the refusal says so."""
    set_strict(monkeypatch, True)
    picked = to_identity(client, "grimalkin", "fighter")
    r = client.post(f"/wizard/{picked}/identity", data={**FORM, "secondary_skill": "Spy"})
    assert r.status_code == 303, r.text
    assert _draft(client, picked)["secondary_skill"] == ["Spy"]

    rolled = to_identity(client, "grimalkin", "fighter")
    assert client.post(f"/wizard/{rolled}/identity/skill-roll", data=FORM).status_code == 303
    [first] = _draft(client, rolled)["secondary_skill"]
    r = client.post(f"/wizard/{rolled}/identity/skill-roll", data=FORM)
    assert r.status_code == 400 and "Background is locked in Strict Mode." in r.text
    # nor can a hand pick replace the rolled one
    other = next(n for n in D20["grimalkin"] if n != first)
    assert client.post(f"/wizard/{rolled}/identity",
                       data={**FORM, "secondary_skill": other}).status_code == 303
    assert _draft(client, rolled)["secondary_skill"] == [first]

def test_a_kindred_class_rolls_its_kindreds_background(client, dw):
    draft_id = to_identity(client, None, "mossling", method="demihuman_class")
    assert _draft(client, draft_id)["race_id"] == "mossling"
    view = identity_view(client, draft_id)
    assert view["skills"] == selectable_names(dw.races["mossling"].backgrounds.entries)
    assert client.post(f"/wizard/{draft_id}/identity/skill-roll", data=FORM).status_code == 303
    [rolled] = _draft(client, draft_id)["secondary_skill"]
    assert rolled in D20["mossling"]


def test_a_finished_character_keeps_its_background(client, dw):
    draft_id = to_identity(client, "breggle", "thief")
    assert client.post(f"/wizard/{draft_id}/identity",
                       data={**FORM, "secondary_skill": "Smuggler"}).status_code == 303
    for key in ("class.thief.armour", "class.thief.weapons", "pack.gold", "race.breggle.trinket"):
        assert client.post(f"/wizard/{draft_id}/kit/roll", data={"part": key}).status_code == 303
    assert client.post(f"/wizard/{draft_id}/kit/apply").status_code == 303
    assert client.post(f"/wizard/{draft_id}/equipment").status_code == 303
    review = client.get(f"/wizard/{draft_id}/review", headers=SPA).json()["data"]
    assert review["sheet"]["secondary_skills_label"] == "Background"
    r = client.post(f"/wizard/{draft_id}/finalize")
    assert r.status_code == 303, r.text
    spec = load_character(r.headers["location"].rsplit("/", 1)[1], client.tmp / "characters")
    assert spec.secondary_skills == ["Smuggler"]
    sheet = build_sheet(spec, dw)
    assert sheet.secondary_skills_label == "Background"
    assert sheet.model_dump()["secondary_skills_label"] == "Background"


def test_the_sheet_label_waits_for_a_background(dw):
    spec = pinned_spec(CharacterSpec(name="K", abilities=dict(ABILITIES), race_id="elf",
                         classes=[ClassEntry(class_id="fighter", hp_rolls=[6])],
                         alignment="neutral", ruleset=RuleSet(game="dolmenwood"),
                         race_method="race_and_class"), dw)
    sheet = build_sheet(spec, dw)
    assert sheet.secondary_skills_label == "Secondary skill"
    assert "secondary_skills_label" not in sheet.model_dump()


# ── OSE: nothing changes ───────────────────────────────────────────────────

def test_ose_secondary_skills_are_unchanged(client, ose):
    r = client.get("/wizard/new?game=ose")
    draft_id = r.headers["location"].strip("/").split("/")[1]
    draft = _draft(client, draft_id)
    draft["abilities"] = dict(ABILITIES)
    draft["ruleset"]["secondary_skills"] = True
    save_draft(draft_id, draft, client.tmp / "drafts")
    for step, form in (("abilities", {}), ("race", {"race_id": "human"}),
                       ("class", {"class_id": "fighter"}), ("adjust", {}),
                       ("hp/roll", None), ("hp", None)):
        client.post(f"/wizard/{draft_id}/{step}", data=form)
    view = identity_view(client, draft_id)
    assert (view["skill_label"], view["skill_die"], view["skill_optional"]) == (
        "Secondary skill", 100, False)
    assert view["skills"] == selectable_names(ose.secondary_skills)
    # still required: no finishing without a roll
    assert client.post(f"/wizard/{draft_id}/identity", data=FORM).status_code == 400
    ose_spec = CharacterSpec(name="K", abilities=dict(ABILITIES), race_id="human",
                             classes=[ClassEntry(class_id="fighter", hp_rolls=[6])],
                             alignment="neutral", ruleset=RuleSet(secondary_skills=True),
                             secondary_skills=["Baker"])
    assert "secondary_skills_label" not in build_sheet(ose_spec, ose).model_dump()


# ── Campaigns ──────────────────────────────────────────────────────────────

def _dw_spec(race_id, skills):
    return CharacterSpec(name="K", abilities=dict(ABILITIES), race_id=race_id,
                         classes=[ClassEntry(class_id="fighter", hp_rolls=[6])],
                         alignment="neutral", ruleset=RuleSet(game="dolmenwood"),
                         race_method="race_and_class", secondary_skills=skills)


def test_campaign_admits_a_background_with_secondary_skills_off(dw, ose):
    from aose.campaigns.content import (
        CampaignContentError, validate_campaign_acquisitions, validate_campaign_creation)
    rules = RuleSet(game="dolmenwood")
    assert rules.secondary_skills is False
    validate_campaign_creation(_dw_spec("grimalkin", ["Spy"]), rules, dw)
    validate_campaign_acquisitions(_dw_spec("grimalkin", []), _dw_spec("grimalkin", ["Spy"]),
                                   rules, dw)
    with pytest.raises(CampaignContentError):
        validate_campaign_creation(_dw_spec("elf", ["Spy"]), rules, dw)
    # OSE, rule off: still refused
    ose_spec = CharacterSpec(name="K", abilities=dict(ABILITIES), race_id="human",
                             classes=[ClassEntry(class_id="fighter", hp_rolls=[6])],
                             alignment="neutral", secondary_skills=["Baker"])
    with pytest.raises(CampaignContentError, match="secondary skills"):
        validate_campaign_creation(ose_spec, RuleSet(), ose)


# ── The import pipeline ────────────────────────────────────────────────────

def test_validate_import_knows_backgrounds(tmp_path):
    from tools.validate_import import validate_file
    rows = "".join(f"  - {{name: Trade {i}, weight: 1}}\n" for i in range(20))
    good = tmp_path / "kin.yaml"
    good.write_text(f"id: kin\nname: Kin\nbackgrounds:\n  page: DPB p34\n  die: 20\n"
                    f"  entries:\n{rows}", encoding="utf-8")
    assert validate_file(good, "race") == []
    bad = tmp_path / "bad.yaml"
    bad.write_text(f"id: bad\nname: Bad\nbackgrounds:\n  page: DPB p34\n  die: 100\n"
                   f"  entries:\n{rows}", encoding="utf-8")
    assert any("backgrounds" in e and "sum to 100" in e for e in validate_file(bad, "race"))
    crib = (DATA_ROOT.parent / "import" / "cribs" / "race.md").read_text(encoding="utf-8")
    assert "backgrounds" in crib and "BackgroundTable" in crib
    skill = (DATA_ROOT.parent / ".claude" / "skills" / "import-content" / "SKILL.md").read_text(
        encoding="utf-8")
    assert "two-games Phase 4: backgrounds" not in skill
