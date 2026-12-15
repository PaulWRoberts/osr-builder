"""Dolmenwood's holy casters (two games, Phase 3a Task 7): the cleric and the
friar, and the fairy kindreds' bar on both. Rules: the Dolmenwood Player's
Book (DPB; book page): cleric p60-61, friar p66-67, kindreds p37, p41, p53."""
import pytest
from fastapi.testclient import TestClient

from aose.characters.drafts import load_draft, save_draft
from aose.data.games import Games, pinned_spec
from aose.engine.armor_class import armor_class
from aose.engine.languages import granted_languages
from aose.engine.level_choices import talent_capacities
from aose.engine.proficiency import allowed_weapon_ids
from aose.engine.spells import memorizable_slots
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT
from aose.sheet.view import spells_view
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR

SPA = {"X-AOSE-SPA": "1"}
ABILITIES = {"STR": 10, "INT": 13, "WIS": 13, "DEX": 10, "CON": 10, "CHA": 10}


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


def dw_char(race_id, class_id, level, dw=None):
    spec = CharacterSpec(
        name="Wren", abilities=dict(ABILITIES), race_id=race_id, alignment="law",
        classes=[ClassEntry(class_id=class_id, level=level, hp_rolls=[4] * level)],
        ruleset=RuleSet(game="dolmenwood"))
    return pinned_spec(spec, dw) if dw is not None else spec


# ── The cleric (DPB p60-61) ────────────────────────────────────────────────

def test_cleric_casts_from_level_2_with_a_holy_order(dw):
    """No spells at Level 1; at Level 2 one Rank 1 slot, every Rank 1 holy
    spell known, and one Holy Order to choose (p61)."""
    c1 = dw_char("human", "cleric", 1, dw)
    assert spells_view(c1, dw)[0].slot_groups == []
    s2 = dw_char("human", "cleric", 2, dw)
    block = spells_view(s2, dw)[0]
    assert block.slot_groups[0].cap == 1 and len(block.known) == 8
    assert [(c.label, c.remaining) for c in talent_capacities(s2, dw)] == [("Holy Order", 1)]
    assert talent_capacities(c1, dw)[0].remaining == 0


def test_holy_orders(dw):
    """St Faxis +2 saves against arcane magic, St Sedge laying on hands once a
    day, St Signis +1 Attack against undead (p61)."""
    (group,) = dw.classes["cleric"].feature_choices
    opts = {o.id: o for o in group.options}
    assert group.id == "holy_order" and group.pick_by_level == {2: 1}
    assert set(opts) == {"st_faxis", "st_sedge", "st_signis"}
    (faxis,) = opts["st_faxis"].granted_modifiers
    assert (faxis.target, faxis.value, faxis.condition) == ("save:all", 2, "vs_arcane_magic")
    assert opts["st_sedge"].daily_uses.per_day == 1
    (signis,) = opts["st_signis"].granted_modifiers
    assert (signis.target, signis.value, signis.condition) == ("attack", 1, "vs_undead")


def test_cleric_uses_any_armour_and_weapon(dw):
    cleric = dw.classes["cleric"]
    assert (cleric.armor_allowed, cleric.weapons_allowed, cleric.shields_allowed) == ("all", "all", True)
    assert cleric.hit_die == "1d6" and cleric.hp_after_name_level == 1


# ── The friar (DPB p66-67) ─────────────────────────────────────────────────

def test_friar_casts_at_level_1_with_armour_of_faith(dw):
    f = dw_char("human", "friar", 1, dw)
    assert memorizable_slots(f.classes[0], dw.classes["friar"], dw, f.ruleset) == {1: 1}
    # Same abilities, no armour: an unarmoured fighter's AC + 2 (Armour of Faith).
    assert armor_class(f, dw)[1] == armor_class(dw_char("human", "fighter", 1, dw), dw)[1] + 2
    f7 = dw_char("human", "friar", 7, dw)
    assert armor_class(f7, dw)[1] == armor_class(dw_char("human", "fighter", 7, dw), dw)[1] + 4


def test_friar_weapon_list_is_closed(dw):
    """Holy water, oil and the torch are gear weapons, so the list names only
    catalogue weapons; a longsword is refused (plan audit 1)."""
    allow = allowed_weapon_ids([dw.classes["friar"]], dw, RuleSet(game="dolmenwood"))
    assert all(allow.allows(dw.items[w]) for w in ("club", "dagger", "sling", "staff"))
    assert not allow.allows(dw.items["longsword"])
    friar = dw.classes["friar"]
    assert (friar.armor_allowed, friar.shields_allowed) == ([], False)


# ── Both ───────────────────────────────────────────────────────────────────

def test_clerics_and_friars_speak_liturgic(dw):
    for class_id in ("cleric", "friar"):
        assert "liturgic" in granted_languages(dw_char("human", class_id, 1), dw)
    assert "liturgic" not in granted_languages(dw_char("human", "fighter", 1), dw)


def test_race_allowed_classes_name_pack_classes(dw):
    """Call 12: elf, grimalkin and woodgrue list every class but the cleric
    and friar; each id names a Dolmenwood class (bard and magician: Task 6)."""
    assert {c for r in dw.races.values() for c in r.allowed_classes} - set(dw.classes) == set()


# ── Through the wizard ─────────────────────────────────────────────────────

@pytest.fixture
def dw_client(tmp_path, games):
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    client = TestClient(app, follow_redirects=False)
    client.tmp = tmp_path
    return client


def draft_at_class(client, race_id: str) -> str:
    """A new Dolmenwood character (the dw_standard preset) at the class step."""
    r = client.get("/wizard/new?game=dolmenwood")
    assert r.status_code == 303, r.text
    draft_id = r.headers["location"].strip("/").split("/")[1]
    drafts = client.tmp / "drafts"
    draft = load_draft(draft_id, drafts)
    draft["abilities"] = dict(ABILITIES)
    save_draft(draft_id, draft, drafts)
    for step, form in (("abilities", {}), ("method", {"race_method": "race_and_class"}),
                       ("race", {"race_id": race_id})):
        assert client.post(f"/wizard/{draft_id}/{step}", data=form).status_code == 303, step
    return draft_id


def class_step(client, draft_id) -> list[dict]:
    return client.get(f"/wizard/{draft_id}/class", headers=SPA).json()["data"]["classes"]


def post_class(client, draft_id, class_id):
    return client.post(f"/wizard/{draft_id}/class", data={"class_id": class_id})


def test_fairy_kindreds_cannot_be_clerics_or_friars(dw_client):
    for race in ("elf", "grimalkin", "woodgrue"):
        d = draft_at_class(dw_client, race)
        allowed = {c["id"]: c["allowed_by_race"] for c in class_step(dw_client, d)}
        assert allowed["cleric"] is False and allowed["friar"] is False, race
        assert allowed["fighter"] is True, race
        assert post_class(dw_client, d, "friar").status_code == 400, race
        assert post_class(dw_client, d, "cleric").status_code == 400, race
    for race in ("breggle", "mossling", "human"):
        assert post_class(dw_client, draft_at_class(dw_client, race), "cleric").status_code == 303, race
        assert post_class(dw_client, draft_at_class(dw_client, race), "friar").status_code == 303, race


def _to_identity(client, class_id) -> str:
    d = draft_at_class(client, "human")
    assert post_class(client, d, class_id).status_code == 303
    for step in ("adjust", "hp/roll", "hp", "spells", "identity/age-roll", "identity/lifespan-roll"):
        assert client.post(f"/wizard/{d}/{step}").status_code == 303, step
    return d


@pytest.mark.parametrize("class_id", ["cleric", "friar"])
def test_clerics_and_friars_are_never_chaotic(dw_client, class_id):
    """Servants of the Church must be Lawful or Neutral (p60, p66)."""
    d = _to_identity(dw_client, class_id)
    data = dw_client.get(f"/wizard/{d}/identity", headers=SPA).json()["data"]
    assert [a["id"] for a in data["alignments"]] == ["law", "neutral"]
    r = dw_client.post(f"/wizard/{d}/identity", data={"name": "Wren", "alignment": "chaos"})
    assert r.status_code == 400
    r = dw_client.post(f"/wizard/{d}/identity", data={"name": "Wren", "alignment": "neutral"})
    assert r.status_code == 303
