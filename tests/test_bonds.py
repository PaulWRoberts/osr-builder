"""Bonded companions (aose/engine/bonds.py): who may keep them, their limits,
their stat blocks from the monster catalogue, and parting with them.

Rules: beast master (CC3; the class's imported text: one companion per
level, their Hit Dice together no more than the level), hunter (DPB p68: one,
Level no higher than the hunter's), mossling Bird companion (DPB p112: one
bird of Level 1 or less, from Level 3), Animal Friendship (PB p154: 2 HD per
caster level), paladin's warhorse (PB p62: AC 5, 5+5 HD, 180'), demonic
familiar (DG p142-143: Neutral or Chaotic casters, +1d4 max hp, +2 saves vs
magic, a level lost on its death)."""
import random

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.games import Games, pinned_spec
from aose.data.loader import GameData
from aose.engine import bonds
from aose.engine.hp import max_hp
from aose.engine.saves import situational_save_bonuses
from aose.models import Ability, CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT, game_dir
from aose.sheet.view import build_sheet
from aose.web.app import create_app


@pytest.fixture(scope="module")
def data():
    return GameData.load(game_dir("ose"))


@pytest.fixture(scope="module")
def dw():
    return Games.load(DATA_ROOT).get("dolmenwood")


def _spec(class_id, level, alignment="neutral", sources=(), hp=6, **kw):
    return CharacterSpec(
        name="T", abilities={a: 12 for a in Ability}, race_id=kw.pop("race_id", "human"),
        alignment=alignment, ruleset=RuleSet(content_sources=list(sources)),
        classes=[ClassEntry(class_id=class_id, level=level, hp_rolls=[hp] * level)], **kw)


def _grant(spec, data, key):
    return bonds.grant_for(spec, data, key)


# ── Beast master ───────────────────────────────────────────────────────────

def test_beast_master_companions_count_and_hit_dice_by_level(data):
    spec = _spec("beast_master", 3, sources=["carcass_crawler_3"])
    bg = _grant(spec, data, "animal_companions")
    assert bonds.limits(bg) == bonds.Limits(max_count=3, max_total_hd=3, max_hd=None)
    rng = random.Random(4)
    wolf = bonds.bond(spec, data, "animal_companions", monster_id="normal_wolf", rng=rng)
    # The wolf's block as printed (RB): 2+2 HD, AC 7, THAC0 17, 2d8+2 hp.
    assert (wolf.stats.hd, wolf.stats.ac, wolf.stats.attack_bonus) == ("2+2", 7, 2)
    assert 4 <= wolf.stats.hp <= 18
    # 2 of 3 HD used: a 4 HD bear is too many; a ½ HD hawk counts ½.
    with pytest.raises(bonds.BondError, match="1 of 3 HD left"):
        bonds.bond(spec, data, "animal_companions", monster_id="black_bear", rng=rng)
    bonds.bond(spec, data, "animal_companions", monster_id="normal_hawk", rng=rng)
    assert bonds.total_hd(spec, "animal_companions") == 2.5
    with pytest.raises(bonds.BondError, match="0.5 of 3 HD left"):
        bonds.bond(spec, data, "animal_companions", monster_id="normal_wolf", rng=rng)
    bonds.bond(spec, data, "animal_companions", monster_id="normal_hawk", rng=rng)
    # One per level: three at 3rd.
    assert bonds.refusal(spec, bg) == "Already 3 animal companions: the most Beast Master allows at level 3."


def test_companion_card_reads_its_own_stat_block(data):
    spec = _spec("beast_master", 2, sources=["carcass_crawler_3"])
    wolf = bonds.bond(spec, data, "animal_companions", monster_id="normal_wolf",
                      name="Grey", rng=random.Random(1))
    sheet = build_sheet(spec, data)
    card = sheet.companions.animals[0]
    assert card.name == "Grey" and card.species == "Normal Wolf"
    assert card.hp_max == wolf.stats.hp and card.thac0 == 17 and card.ac_descending == 7
    assert card.bond == "animal_companions" and card.bond_noun == "animal companion"
    assert card.attacks == ["bite (1d6)"]
    view = sheet.bonds.grants[0]
    assert (view.count, view.max_count, view.total_hd, view.max_total_hd) == (1, 2, 2, 2)


# ── Steeds ─────────────────────────────────────────────────────────────────

def test_paladin_summons_a_holy_charger_from_4th_level(data):
    assert _grant(_spec("paladin", 3, alignment="law"), data, "warhorse") is None
    spec = _spec("paladin", 4, alignment="law")
    horse = bonds.bond(spec, data, "warhorse", rng=random.Random(2))
    s = horse.stats
    assert (s.name, s.ac, s.hd, s.movement) == ("Holy charger", 5, "5+5", "180' (60')")
    assert 10 <= s.hp <= 45
    card = build_sheet(spec, data).companions.animals[0]
    # 5+5 HD: THAC0 14 on the attack matrix's 5+ to 6 row, saves as 5 HD.
    assert card.thac0 == 14
    assert card.saves == {"death": 10, "wands": 11, "paralysis": 12, "breath": 13, "spells": 14}
    assert card.load_capacity  # a warhorse still carries a load
    with pytest.raises(bonds.BondError, match="Already has a holy charger"):
        bonds.bond(spec, data, "warhorse")


# ── Spell and ritual grants ────────────────────────────────────────────────

def test_animal_friendship_gives_a_druid_two_hit_dice_per_level(data):
    spec = _spec("druid", 2)
    bg = _grant(spec, data, "animal_friendship")
    assert bonds.limits(bg).max_total_hd == 4
    assert _grant(_spec("fighter", 5), data, "animal_friendship") is None


def test_demonic_familiar_needs_a_neutral_or_chaotic_caster(data):
    dg = ["ose_demonic_grimoire"]
    assert _grant(_spec("magic_user", 3, alignment="law", sources=dg), data, "demonic_familiar") is None
    assert _grant(_spec("fighter", 3, alignment="chaos", sources=dg), data, "demonic_familiar") is None
    assert _grant(_spec("magic_user", 3, alignment="chaos"), data, "demonic_familiar") is None
    spec = _spec("magic_user", 3, alignment="chaos", sources=dg)
    with pytest.raises(bonds.BondError, match="must be one of"):
        bonds.bond(spec, data, "demonic_familiar", monster_id="normal_wolf")
    before = max_hp(spec, data)
    imp = bonds.bond(spec, data, "demonic_familiar", monster_id="imp_lesser_demon",
                     rng=random.Random(3))
    assert 1 <= imp.owner_hp <= 4
    assert max_hp(spec, data) == before + imp.owner_hp
    assert any(b.bonus == 2 and b.things == ["magic within 20′ of the familiar"]
               for b in situational_save_bonuses(spec, data))


def test_a_familiars_death_costs_a_level_but_dismissal_does_not(data):
    dg = ["ose_demonic_grimoire"]
    spec = _spec("magic_user", 3, alignment="chaos", sources=dg)
    spec.classes[0].xp = 5000
    imp = bonds.bond(spec, data, "demonic_familiar", monster_id="imp_lesser_demon",
                     rng=random.Random(3))
    bonds.release(spec, data, imp.instance_id)
    assert spec.classes[0].level == 3 and bonds.owner_hp(spec) == 0
    imp = bonds.bond(spec, data, "demonic_familiar", monster_id="imp_lesser_demon",
                     rng=random.Random(3))
    bonds.release(spec, data, imp.instance_id, died=True)
    # XP falls to the new level's lowest (magic-user 2nd: 2,500).
    assert (spec.classes[0].level, spec.classes[0].xp) == (2, 2500)
    assert spec.animals == []


# ── Dolmenwood ─────────────────────────────────────────────────────────────

def _dw_spec(dw, class_id, level, **kw):
    spec = CharacterSpec(
        name="Wren", abilities={a: 12 for a in Ability}, race_id=kw.pop("race_id", "human"),
        alignment="neutral", ruleset=RuleSet(game="dolmenwood"),
        classes=[ClassEntry(class_id=class_id, level=level, hp_rolls=[6] * level)], **kw)
    return pinned_spec(spec, dw)


def test_hunter_keeps_one_companion_no_higher_than_their_level(dw):
    spec = _dw_spec(dw, "hunter", 2)
    with pytest.raises(bonds.BondError, match="at most 2 HD"):
        bonds.bond(spec, dw, "animal_companion", animal_id="charger")
    hound = bonds.bond(spec, dw, "animal_companion", animal_id="bloodhound", rng=random.Random(5))
    # Dolmenwood prints its animals' attack bonus and saves (no monster tables).
    assert hound.stats.attack_bonus == dw.items["bloodhound"].attack_bonus
    assert hound.stats.cost_gp == 0
    with pytest.raises(bonds.BondError, match="Already has an animal companion"):
        bonds.bond(spec, dw, "animal_companion", animal_id="lichhound")
    # No monster tables: nothing can be typed in.
    assert build_sheet(spec, dw).bonds.grants[0].custom is False


def test_hunter_picks_from_the_dolmenwood_monster_book(dw):
    from aose.sheet.companions_view import bond_catalogue
    spec = _dw_spec(dw, "hunter", 3)
    names = {m["name"] for m in bond_catalogue(spec, dw)["monsters"]}
    assert len(names) > 100
    wolf = next(m for m in dw.bestiary.values() if m.name.lower().startswith("wolf"))
    w = bonds.bond(spec, dw, "animal_companion", monster_id=wolf.id, rng=random.Random(1))
    assert w.stats.hd == wolf.hd and w.stats.saves == dict(wolf.saves)


def test_mossling_bird_friend_charms_a_level_one_bird_from_level_3(dw):
    knack = {"knack": ["bird_friend"]}
    assert bonds.grants(_dw_spec(dw, "fighter", 2, race_id="mossling", feature_choices=knack), dw) == []
    spec = _dw_spec(dw, "fighter", 3, race_id="mossling", feature_choices=knack)
    bg = _grant(spec, dw, "bird_friend_bird_companion")
    assert bonds.limits(bg) == bonds.Limits(max_count=1, max_total_hd=None, max_hd=1)


# ── Stored companions are checked (campaign content) ───────────────────────

def test_check_bonded_refuses_forged_numbers(data):
    spec = _spec("beast_master", 3, sources=["carcass_crawler_3"])
    wolf = bonds.bond(spec, data, "animal_companions", monster_id="normal_wolf",
                      rng=random.Random(1))
    assert bonds.check_bonded(spec, data, wolf) is None
    tougher = wolf.model_copy(update={"stats": wolf.stats.model_copy(update={"ac": 0})})
    spec.animals = [tougher]
    assert bonds.check_bonded(spec, data, tougher) == "A companion's numbers are its stat block's."
    huge = wolf.model_copy(update={"stats": wolf.stats.model_copy(update={"hp": 99})})
    spec.animals = [huge]
    assert "rolled on its Hit Dice" in bonds.check_bonded(spec, data, huge)


# ── Routes ─────────────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path):
    (tmp_path / "examples").mkdir()
    app = create_app(data_dir=game_dir("ose"), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=tmp_path / "settings.json")
    c = TestClient(app, follow_redirects=False)
    c.dir = tmp_path / "characters"
    return c


def test_bond_and_release_routes(client):
    save_character("bm", _spec("beast_master", 2, sources=["carcass_crawler_3"]), client.dir)
    r = client.post("/character/bm/companion/bond",
                    data={"grant": "animal_companions", "monster_id": "normal_hawk", "name": "Kee"})
    assert r.status_code == 303
    spec = load_character("bm", client.dir)
    (hawk,) = spec.animals
    assert hawk.name == "Kee" and hawk.bond == "animal_companions" and hawk.stats.hd == "½"
    # Over the Hit Dice: refused with the reason.
    r = client.post("/character/bm/companion/bond",
                    data={"grant": "animal_companions", "monster_id": "normal_wolf"})
    assert r.status_code == 400 and "HD left" in r.text
    # A described companion, rated on the monster tables.
    r = client.post("/character/bm/companion/bond",
                    data={"grant": "animal_companions", "custom_name": "Giant otter",
                          "custom_hd": "1", "custom_ac": "6", "custom_attack": "bite",
                          "custom_damage": "1d6"})
    assert r.status_code == 303
    otter = load_character("bm", client.dir).animals[1]
    assert (otter.stats.name, otter.stats.ac, otter.catalog_id) == ("Giant otter", 6, "custom")
    # A companion isn't sold; it is dismissed.
    r = client.post("/character/bm/animal/remove", data={"instance_id": hawk.instance_id, "mode": "sell"})
    assert r.status_code == 400
    r = client.post(f"/character/bm/companion/{hawk.instance_id}/release", data={"died": "0"})
    assert r.status_code == 303
    assert [a.name for a in load_character("bm", client.dir).animals] == [""]
