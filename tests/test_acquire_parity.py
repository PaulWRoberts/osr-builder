"""The sheet's add path and a GM award apply a line identically."""
import random
import uuid

import pytest

from aose.campaigns.awards import AwardsService
from aose.data.loader import GameData
from aose.engine import acquire
from aose.engine.acquire import AcquisitionError, award_context, default_count
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.models.acquisition import AcquisitionLine
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))
CATALOG_IDS = sorted(i.id for i in DATA.items.values()
                     if i.item_type not in ("animal", "vehicle", "animal_armor"))


@pytest.fixture(scope="module")
def data():
    return DATA


def _fresh_spec():
    return CharacterSpec(
        name="Ada", race_id="human", alignment="neutral",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        classes=[ClassEntry(class_id="fighter", hp_rolls=[8])])


def _strip_ids(spec):
    """The spec as data with every generated uuid blanked."""
    def scrub(value):
        if isinstance(value, dict):
            return {k: ("" if k == "instance_id" or _is_uuid(v) else scrub(v)) for k, v in value.items()}
        if isinstance(value, list):
            return [scrub(v) for v in value]
        return value
    return scrub(spec.model_dump())


def _is_uuid(value):
    if not isinstance(value, str) or len(value) != 32:
        return False
    try:
        uuid.UUID(hex=value)
    except ValueError:
        return False
    return True


def _agree(line, data):
    try:
        acquire.validate(line, data, award_context(RuleSet(), data), "add")
    except AcquisitionError as error:
        pytest.skip(f"not awardable under default rules: {error}")
    via_sheet, via_award = _fresh_spec(), _fresh_spec()
    acquire.apply(via_sheet, line, data, rng=random.Random(1))
    AwardsService(None, data)._apply_grant(via_award, line.model_dump(), rng=random.Random(1))
    assert _strip_ids(via_sheet) == _strip_ids(via_award)
    assert via_sheet != _fresh_spec()


@pytest.mark.parametrize("catalog_id", CATALOG_IDS)
def test_sheet_add_and_award_apply_agree(catalog_id, data):
    line = AcquisitionLine(kind="catalog", catalog_id=catalog_id,
                           count=default_count(data.items[catalog_id]), identified=True)
    _agree(line, data)


def _enchant_pairs(data):
    from aose.engine.enchant import compatible_bases
    pairs = []
    for ench in sorted(data.enchantments.values(), key=lambda e: e.id)[:8]:
        bases = compatible_bases(ench, data)
        if bases:
            pairs.append((bases[0].id, ench.id))
    return pairs


@pytest.mark.parametrize("index", range(8))
def test_enchanted_lines_agree(index, data):
    pairs = _enchant_pairs(data)
    if index >= len(pairs):
        pytest.skip("fewer enchantments than samples")
    base_id, ench_id = pairs[index]
    _agree(AcquisitionLine(kind="enchanted", catalog_id=base_id, enchantment_id=ench_id,
                           count=default_count(data.items[base_id]), identified=False,
                           appearance="glowing"), data)


def test_scroll_gem_and_jewellery_lines_agree(data):
    spell = next(s for s in data.spells.values() if s.level == 1 and "magic_user" in s.spell_lists)
    _agree(AcquisitionLine(kind="spell_source", source_kind="scroll", caster_type="arcane",
                           spell_ids=[spell.id]), data)
    _agree(AcquisitionLine(kind="gem", value=100, count=3, label="rubies"), data)
    _agree(AcquisitionLine(kind="jewellery", value=None, count=2, label="crowns"), data)
    _agree(AcquisitionLine(kind="jewellery", value=600, damaged=True, label="crown"), data)
    _agree(AcquisitionLine(kind="possession", text="bronze key", count=2), data)
