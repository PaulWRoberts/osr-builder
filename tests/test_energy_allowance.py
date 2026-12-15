"""Who may use an energy weapon: a combat-category exception to the class
weapon list, never an expansion of "any weapon" (spec §9)."""
import pytest

from aose.engine.equip import equip
from aose.engine.proficiency import allowed_weapon_ids, equipment_profiles
from aose.models import CharacterSpec, MonsterEntry, RuleSet
from tests.energy_helpers import ENERGY, game_data, inst, spec

CLERIC_GUNS = RuleSet(energy_weapons=True, energy_guns_for_clerics=True)


def _allows(class_id, weapon_id, ruleset=ENERGY, **kw):
    s = spec(class_id=class_id, ruleset=ruleset, **kw)
    data = game_data()
    allowance = allowed_weapon_ids(equipment_profiles(s, data), data, s.ruleset)
    return allowance.allows(data.items[weapon_id])


GUNS = ("ion_pistol", "ion_carbine", "ion_rifle")


@pytest.mark.parametrize("class_id, ruleset, expected", [
    ("magic_user", ENERGY, (True, False, False)),
    ("thief", ENERGY, (True, True, False)),
    ("fighter", ENERGY, (True, True, True)),
    ("knight", ENERGY, (False, False, False)),
    ("cleric", ENERGY, (False, False, False)),
    ("cleric", CLERIC_GUNS, (True, True, False)),
    ("druid", ENERGY, (True, True, False)),
])
def test_matrix(class_id, ruleset, expected):
    assert tuple(_allows(class_id, g, ruleset) for g in GUNS) == expected


def test_blades_follow_base():
    assert _allows("magic_user", "ion_dagger") and not _allows("magic_user", "ion_sword")
    for blade in ("ion_dagger", "plasma_staff", "laser_sword"):
        assert _allows("fighter", blade)
    assert _allows("cleric", "ion_staff") and not _allows("cleric", "ion_dagger")


def test_cult_cleric_still_refused_guns():
    from tests.test_cults_engine import rules
    from tests.test_cults_engine import spec as cult_spec
    data = game_data()
    for over, expected in (({}, False), ({"energy_guns_for_clerics": True}, True)):
        s = cult_spec(ruleset=rules(energy_weapons=True, **over))
        allowance = allowed_weapon_ids(equipment_profiles(s, data), data, s.ruleset)
        assert allowance.allows(data.items["spear"])           # the cult's own weapons
        assert allowance.allows(data.items["ion_pistol"]) is expected


def test_normal_human_no_energy():
    s = CharacterSpec(name="Linkboy", abilities={a: 10 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
                      race_id="human", monster=MonsterEntry(monster_id="normal_human", hp_roll=2),
                      alignment="neutral", ruleset=ENERGY)
    data = game_data()
    allowance = allowed_weapon_ids(equipment_profiles(s, data), data, s.ruleset)
    assert allowance.allows(data.items["sword"])
    assert not allowance.allows(data.items["ion_dagger"])
    assert not allowance.allows(data.items["ion_pistol"])


def test_knight_tokens():
    assert _allows("knight", "sword") and not _allows("knight", "short_bow")
    assert _allows("acrobat", "short_bow") and not _allows("acrobat", "mace")
    assert _allows("bard", "mace") and not _allows("bard", "two_handed_sword")


def test_equip_refuses():
    rifle = inst("ion_rifle")
    s = spec(class_id="thief", items=[rifle])
    data = game_data()
    allowance = allowed_weapon_ids(equipment_profiles(s, data), data, s.ruleset)
    with pytest.raises(ValueError):
        equip(s, rifle.instance_id, data=data, allowed_weapons=allowance)


def test_policy_grandfathers_cleric_pistol():
    from aose.campaigns.policy import derive_effective_rules, grandfather_equipment_ids
    pistol = inst("ion_pistol", equip="main_hand")
    s = spec(class_id="cleric", items=[pistol], ruleset=CLERIC_GUNS)
    data = game_data()
    assert pistol.instance_id in grandfather_equipment_ids(s, CLERIC_GUNS, ENERGY, [], data)
    assert derive_effective_rules(s, CLERIC_GUNS, ENERGY, data).energy_guns_for_clerics
    pistol.equip = None
    assert not derive_effective_rules(s, CLERIC_GUNS, ENERGY, data).energy_guns_for_clerics


def test_picker_lists_energy_pistol_once():
    from aose.sheet.view import build_sheet
    s = spec(class_id="fighter", ruleset=RuleSet(energy_weapons=True, weapon_proficiency=True))
    s.weapon_proficiencies = []
    sheet = build_sheet(s, game_data())
    opts = [o for o in sheet.proficiency_weapon_options]
    names = [o["name"] if isinstance(o, dict) else o.name for o in opts]
    ids = [o["id"] if isinstance(o, dict) else o.id for o in opts]
    assert names.count("Energy pistol") == 1
    assert "ion_pistol" in ids and "plasma_pistol" not in ids and "laser_pistol" not in ids


def test_pickers_hide_energy_weapons_when_rule_off():
    from aose.sheet.view import build_sheet
    off = RuleSet(weapon_proficiency=True)
    ids = [o["id"] for o in build_sheet(spec(ruleset=off), game_data()).proficiency_weapon_options]
    assert "ion_pistol" not in ids and "sword" in ids
    kept = spec(ruleset=off, weapon_proficiencies=["ion_pistol"])
    kept_rules = RuleSet(weapon_proficiency=True, weapon_specialisation=True)
    kept.ruleset = kept_rules
    ids = [o["id"] for o in build_sheet(kept, game_data()).proficiency_weapon_options]
    assert "ion_pistol" in ids          # already trained: still offered for specialisation


def test_wizard_picker_hides_energy_weapons_when_rule_off():
    from aose.web.wizard import _proficiency_context
    data = game_data()
    for rules, expected in ((RuleSet(weapon_proficiency=True), False),
                            (RuleSet(weapon_proficiency=True, energy_weapons=True), True)):
        draft = {"class_id": "fighter", "ruleset": rules.model_dump()}
        rows = _proficiency_context(draft, data)["weapons"]
        assert any(r["id"] == "ion_pistol" for r in rows) is expected
        if expected:
            assert next(r for r in rows if r["id"] == "ion_pistol")["name"] == "Energy pistol"


def test_bard_retainer_kit_stays_in_content():
    """Bard lists name categories that now resolve; a hired bard's kit must
    still only draw weapons whose content is in play (final review #1)."""
    import random
    from aose.engine.retainers import generate_retainer
    from aose.engine.sources import content_available
    from aose.models import Weapon
    data = game_data()
    core = RuleSet()
    hirer = spec(ruleset=core)
    for seed in range(40):
        r = generate_retainer(name="B", class_ids=["bard"], level=1, race_id="human",
                              alignment="neutral", hiring_spec=hirer, data=data,
                              rng=random.Random(seed))
        for i in r.spec.items:
            item = data.items[i.catalog_id]
            if isinstance(item, Weapon):
                assert content_available(item, core), (seed, item.id)
