"""A container's contents live in the spec that holds the container, so every
operation that moves a container between the PC and a retainer (or removes it)
must take its contents along — never strand them at a container id that no
longer exists in that spec."""

import pytest

from aose.data.loader import GameData
from aose.engine import storage
from aose.engine.encumbrance import carried_weight_cn
from aose.engine.shop import ContainerNotEmpty, sell_container
from aose.models import (AnimalInstance, CharacterSpec, ClassEntry, CoinStack,
                         ContainerInstance, ItemInstance)
from aose.models.character import MagicItemInstance, SpellSource
from aose.models.character import Retainer
from aose.models.storage import StorageLocation
from aose.models.valuable import GemStack, JewelleryPiece
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))
CARRIED = StorageLocation(kind="carried")
MULE = StorageLocation(kind="animal", id="a1")
SACK = StorageLocation(kind="container", id="k1")
HOB = StorageLocation(kind="retainer", id="hob")


def _person(name: str, **kw) -> CharacterSpec:
    return CharacterSpec(
        name=name,
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        alignment="neutral",
        **kw,
    )


def _party() -> tuple[CharacterSpec, CharacterSpec]:
    """A PC with a mule and one retainer, Hob. Returns (pc, hob.spec)."""
    pc = _person("Boss", animals=[AnimalInstance(instance_id="a1", catalog_id="mule")])
    pc.retainers.append(Retainer(id="hob", loyalty=7, role="porter", spec=_person("Hob")))
    return pc, pc.retainers[0].spec


def _sack(loc=CARRIED) -> ContainerInstance:
    return ContainerInstance(instance_id="k1", catalog_id="sack_large", location=loc)


def _fill(world: CharacterSpec) -> None:
    """300 cp and a torch in the sack."""
    world.coins.append(CoinStack(denom="cp", count=300, location=SACK))
    world.items.append(ItemInstance(instance_id="t1", catalog_id="torch",
                                    count=1, location=SACK))


def _at_sack(world: CharacterSpec) -> int:
    return storage.holdings_count(world, SACK)


# ---------------------------------------------------------------------------
# Bug 1 — moving a container between the PC and a retainer
# ---------------------------------------------------------------------------

def test_retainer_sack_moved_to_the_mule_brings_its_contents():
    pc, hob = _party()
    hob.containers.append(_sack())
    _fill(hob)

    storage.move_container(pc, "k1", MULE, data=DATA)

    assert _at_sack(hob) == 0
    assert _at_sack(pc) == 2
    assert storage.location_load_cn(pc, MULE, DATA) >= 300
    # and the coins can be taken out again
    storage.move_coins(pc, "cp", SACK, CARRIED, 300, data=DATA)
    assert any(c.denom == "cp" and c.count == 300 and c.location == CARRIED
               for c in pc.coins)


def test_pc_sack_moved_to_a_retainer_brings_its_contents():
    pc, hob = _party()
    pc.containers.append(_sack())
    _fill(pc)
    assert carried_weight_cn(pc, DATA) >= 300

    storage.move_container(pc, "k1", HOB, data=DATA)

    assert _at_sack(pc) == 0
    assert _at_sack(hob) == 2
    assert carried_weight_cn(pc, DATA) == 0
    assert carried_weight_cn(hob, DATA) >= 300


def test_retainer_sack_moved_to_pc_carried_counts_for_the_pc():
    pc, hob = _party()
    hob.containers.append(_sack())
    _fill(hob)

    storage.move_container(pc, "k1", CARRIED, data=DATA)

    assert _at_sack(hob) == 0
    assert carried_weight_cn(pc, DATA) >= 300
    assert storage.container_weight_cn(pc, pc.containers[0], DATA) >= 300


def test_every_kind_of_content_travels_with_the_container():
    pc, hob = _party()
    pc.containers.append(_sack())
    _fill(pc)
    pc.magic_items.append(MagicItemInstance(instance_id="m1",
                                            catalog_id="ring_protection_plus_1",
                                            location=SACK))
    pc.spell_sources.append(SpellSource(instance_id="s1", kind="scroll",
                                        caster_type="arcane", location=SACK))
    pc.gems.append(GemStack(instance_id="g1", value=50, count=3, location=SACK))
    pc.jewellery.append(JewelleryPiece(instance_id="j1", value=400, location=SACK))
    # things outside the sack stay put
    pc.gems.append(GemStack(instance_id="g2", value=50, count=1, location=CARRIED))

    storage.move_container(pc, "k1", HOB, data=DATA)

    assert _at_sack(pc) == 0
    assert _at_sack(hob) == 6
    assert [m.instance_id for m in hob.magic_items] == ["m1"]
    assert [s.instance_id for s in hob.spell_sources] == ["s1"]
    assert [g.instance_id for g in hob.gems] == ["g1"]
    assert [j.instance_id for j in hob.jewellery] == ["j1"]
    assert [g.instance_id for g in pc.gems] == ["g2"]


def test_moving_back_and_forth_leaves_no_duplicates():
    pc, hob = _party()
    pc.containers.append(_sack())
    _fill(pc)

    storage.move_container(pc, "k1", HOB, data=DATA)
    storage.move_container(pc, "k1", MULE, data=DATA)
    storage.move_container(pc, "k1", HOB, data=DATA)
    storage.move_container(pc, "k1", CARRIED, data=DATA)

    assert len(pc.containers) == 1 and not hob.containers
    assert [c.count for c in pc.coins if c.location == SACK] == [300]
    assert [i.instance_id for i in pc.items if i.location == SACK] == ["t1"]
    assert _at_sack(hob) == 0


def test_a_carried_weapon_loaded_from_the_moved_container_is_unloaded():
    """An ammo stack leaving the PC's world can't stay loaded in its weapon."""
    pc, hob = _party()
    pc.containers.append(_sack())
    pc.items.append(ItemInstance(instance_id="arrows", catalog_id="arrow",
                                 count=20, location=SACK))
    pc.items.append(ItemInstance(instance_id="bow", catalog_id="short_bow", count=1,
                                 location=CARRIED, loaded_ammo_id="arrows"))

    storage.move_container(pc, "k1", HOB, data=DATA)

    assert next(i for i in pc.items if i.instance_id == "bow").loaded_ammo_id is None


# ---------------------------------------------------------------------------
# Bug 2 — selling / refunding / dropping a container
# ---------------------------------------------------------------------------

def test_selling_a_retainers_full_sack_is_refused():
    pc, hob = _party()
    hob.containers.append(_sack())
    hob.items.append(ItemInstance(instance_id="t1", catalog_id="torch",
                                  count=1, location=SACK))
    with pytest.raises(ContainerNotEmpty):
        sell_container(pc, "k1", "sell", DATA)
    assert hob.containers


@pytest.mark.parametrize("mode", ["sell", "refund"])
def test_a_sack_holding_only_coins_is_not_empty(mode):
    pc, _ = _party()
    pc.containers.append(_sack())
    pc.coins.append(CoinStack(denom="cp", count=300, location=SACK))
    with pytest.raises(ContainerNotEmpty):
        sell_container(pc, "k1", mode, DATA)
    assert pc.containers


def test_selling_a_retainers_empty_sack_still_works():
    pc, hob = _party()
    hob.containers.append(_sack())
    sell_container(pc, "k1", "sell", DATA)
    assert not hob.containers


def test_dropping_a_container_drops_its_contents_too():
    pc, hob = _party()
    hob.containers.append(_sack())
    _fill(hob)
    hob.gems.append(GemStack(instance_id="g1", value=50, location=SACK))

    sell_container(pc, "k1", "drop", DATA)

    assert not hob.containers
    assert _at_sack(hob) == 0


def test_selling_a_retainers_sack_pays_the_retainer():
    pc, hob = _party()
    hob.containers.append(_sack())
    sell_container(pc, "k1", "refund", DATA)
    assert not any(c.denom == "gp" for c in pc.coins)
    assert sum(c.count for c in hob.coins if c.denom == "gp"
               and c.location == CARRIED) >= 1
