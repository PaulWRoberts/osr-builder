"""Who may use a firearm: combat category, like energy guns, with its own
clerics permission (spec §5)."""
import pytest

from aose.engine.proficiency import allowed_weapon_ids, equipment_profiles
from aose.models import CharacterSpec, MonsterEntry, RuleSet
from tests.firearm_helpers import FIREARMS, MECHANISMS, game_data, inst, spec

CLERIC_FIREARMS = RuleSet(black_powder_firearms=True, firearms_for_clerics=True)
KINDS = ("pistol", "blunderbuss", "musket", "heavy_musket")


def _allows(class_id, weapon_id, ruleset=FIREARMS):
    s = spec(class_id=class_id, ruleset=ruleset)
    data = game_data()
    allowance = allowed_weapon_ids(equipment_profiles(s, data), data, s.ruleset)
    return allowance.allows(data.items[weapon_id])


MATRIX = [
    ("magic_user", FIREARMS, (True, False, False, False)),
    ("thief", FIREARMS, (True, True, True, False)),
    ("fighter", FIREARMS, (True, True, True, True)),
    ("knight", FIREARMS, (False, False, False, False)),
    ("cleric", FIREARMS, (False, False, False, False)),
    ("cleric", CLERIC_FIREARMS, (True, True, True, False)),
    ("druid", FIREARMS, (True, True, True, False)),
]


@pytest.mark.parametrize("class_id, ruleset, expected", MATRIX)
def test_matrix(class_id, ruleset, expected):
    assert tuple(_allows(class_id, f"matchlock_{k}", ruleset) for k in KINDS) == expected


@pytest.mark.parametrize("class_id, ruleset, expected", MATRIX)
def test_mechanisms_alike(class_id, ruleset, expected):
    for kind, ok in zip(KINDS, expected):
        assert {_allows(class_id, f"{m}_{kind}", ruleset) for m in MECHANISMS} == {ok}


def test_doctrine_rules_are_per_weapon():
    energy = RuleSet(black_powder_firearms=True, energy_weapons=True,
                     energy_guns_for_clerics=True)
    assert _allows("cleric", "ion_pistol", energy)
    assert not _allows("cleric", "flintlock_pistol", energy)
    firearms = RuleSet(black_powder_firearms=True, energy_weapons=True,
                       firearms_for_clerics=True)
    assert not _allows("cleric", "ion_pistol", firearms)
    assert _allows("cleric", "flintlock_pistol", firearms)


def test_cult_cleric_firearms():
    from tests.test_cults_engine import rules
    from tests.test_cults_engine import spec as cult_spec
    data = game_data()
    for over, expected in (({}, False), ({"firearms_for_clerics": True}, True)):
        s = cult_spec(ruleset=rules(black_powder_firearms=True, **over))
        allowance = allowed_weapon_ids(equipment_profiles(s, data), data, s.ruleset)
        assert allowance.allows(data.items["matchlock_musket"]) is expected


def test_normal_human_no_firearms():
    s = CharacterSpec(name="Linkboy", abilities={a: 10 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
                      race_id="human", monster=MonsterEntry(monster_id="normal_human", hp_roll=2),
                      alignment="neutral", ruleset=FIREARMS)
    data = game_data()
    allowance = allowed_weapon_ids(equipment_profiles(s, data), data, s.ruleset)
    assert allowance.allows(data.items["sword"])
    assert not allowance.allows(data.items["flintlock_pistol"])
    assert not allowance.allows(data.items["matchlock_musket"])


def test_policy_grandfathers_cleric_musket():
    from aose.campaigns.policy import derive_effective_rules, grandfather_equipment_ids
    musket = inst("matchlock_musket", equip="main_hand")
    s = spec(class_id="cleric", items=[musket], ruleset=CLERIC_FIREARMS)
    data = game_data()
    assert musket.instance_id in grandfather_equipment_ids(s, CLERIC_FIREARMS, FIREARMS, [], data)
    assert derive_effective_rules(s, CLERIC_FIREARMS, FIREARMS, data).firearms_for_clerics
    musket.equip = None
    assert not derive_effective_rules(s, CLERIC_FIREARMS, FIREARMS, data).firearms_for_clerics


def test_picker_lists_each_type_once():
    from aose.sheet.view import build_sheet
    s = spec(class_id="fighter", ruleset=RuleSet(black_powder_firearms=True,
                                                 weapon_proficiency=True))
    s.weapon_proficiencies = []
    sheet = build_sheet(s, game_data())
    opts = sheet.proficiency_weapon_options
    names = [o["name"] if isinstance(o, dict) else o.name for o in opts]
    ids = [o["id"] if isinstance(o, dict) else o.id for o in opts]
    for name in ("Pistol", "Blunderbuss", "Musket", "Heavy musket"):
        assert names.count(name) == 1
    assert "matchlock_pistol" in ids and "flintlock_pistol" not in ids


def test_policy_keeps_only_the_permission_in_use():
    from aose.campaigns.policy import derive_effective_rules
    both = RuleSet(black_powder_firearms=True, firearms_for_clerics=True,
                   energy_weapons=True, energy_guns_for_clerics=True)
    neither = RuleSet(black_powder_firearms=True, energy_weapons=True)
    musket = inst("flintlock_musket", equip="main_hand")
    s = spec(class_id="cleric", items=[musket], ruleset=both)
    effective = derive_effective_rules(s, both, neither, game_data())
    assert effective.firearms_for_clerics and not effective.energy_guns_for_clerics
    musket.catalog_id = "ion_pistol"
    effective = derive_effective_rules(s, both, neither, game_data())
    assert effective.energy_guns_for_clerics and not effective.firearms_for_clerics


def test_every_gun_names_its_doctrine_rule():
    from aose.models import Weapon
    for w in game_data().items.values():
        if isinstance(w, Weapon) and not w.class_list:
            assert w.doctrine_rule, w.id


def test_multiclass_union():
    from aose.models import ClassEntry
    s = spec(class_id="magic_user")
    s.classes.append(ClassEntry(class_id="fighter", level=1, hp_rolls=[6]))
    data = game_data()
    allowance = allowed_weapon_ids(equipment_profiles(s, data), data, s.ruleset)
    assert allowance.allows(data.items["matchlock_heavy_musket"])
    s.classes[1] = ClassEntry(class_id="thief", level=1, hp_rolls=[4])
    allowance = allowed_weapon_ids(equipment_profiles(s, data), data, s.ruleset)
    assert allowance.allows(data.items["matchlock_musket"])
    assert not allowance.allows(data.items["matchlock_heavy_musket"])


def test_campaign_admits_firearms_only_under_its_rule():
    from aose.campaigns.content import CampaignContentError, validate_campaign_acquisitions
    data = game_data()
    off = RuleSet()
    for rules, ok in ((FIREARMS, True), (off, False)):
        before = spec(ruleset=rules)
        after = before.model_copy(deep=True)
        after.items.append(inst("flintlock_musket"))
        if ok:
            validate_campaign_acquisitions(before, after, rules, data,
                                           canonical_rules=rules, grandfathered_items=[])
        else:
            with pytest.raises(CampaignContentError):
                validate_campaign_acquisitions(before, after, rules, data,
                                               canonical_rules=rules, grandfathered_items=[])


def _cult_rules(**over):
    from tests.test_cults_engine import rules
    return rules(black_powder_firearms=True, **over)


def test_policy_reads_the_cult_weapon_list():
    """A magic-user/cleric of Ghursag (no staff among the cult's weapons) owes
    the staff to optional staves alone: turning it off holds it open and
    grandfathers the staff. Judged from the bare cleric (blunt weapons), it
    would wrongly look covered (policy must judge what equip judges)."""
    from aose.campaigns.policy import derive_effective_rules, grandfather_equipment_ids
    from aose.engine.proficiency import allowed_weapon_ids, equipment_profiles
    from aose.models import ClassEntry
    from tests.test_cults_engine import spec as cult_spec
    data = game_data()
    staves, plain = _cult_rules(optional_staves=True), _cult_rules()
    s = cult_spec(cult="ghursag", ruleset=staves, classes=[
        ClassEntry(class_id="cleric", level=2, hp_rolls=[4, 4]),
        ClassEntry(class_id="magic_user", level=2, hp_rolls=[2, 2])])
    staff = inst("staff", equip="main_hand")
    s.items.append(staff)
    after = s.model_copy(update={"ruleset": plain})
    assert not allowed_weapon_ids(equipment_profiles(after, data), data, plain).allows(
        data.items["staff"])          # the premise: equip would refuse it
    assert derive_effective_rules(s, staves, plain, data).optional_staves
    assert staff.instance_id in grandfather_equipment_ids(s, staves, plain, [], data)


def test_policy_still_holds_a_cult_clerics_gun():
    """A cult cleric keeps the religious doctrine on guns, so their musket
    still holds the firearms permission open."""
    from aose.campaigns.policy import derive_effective_rules, grandfather_equipment_ids
    from tests.test_cults_engine import spec as cult_spec
    data = game_data()
    on, off = _cult_rules(firearms_for_clerics=True), _cult_rules()
    s = cult_spec(ruleset=on)
    musket = inst("matchlock_musket", equip="main_hand")
    s.items.append(musket)
    assert derive_effective_rules(s, on, off, data).firearms_for_clerics
    assert musket.instance_id in grandfather_equipment_ids(s, on, off, [], data)
