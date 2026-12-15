"""Shared helpers for the energy weapons (CC2 pp. 24-27) tests."""
from functools import lru_cache
from uuid import uuid4

from aose.data.loader import GameData
from aose.models import CharacterSpec, ClassEntry, CoinStack, ItemInstance, RuleSet
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
# Energy weapons on, Issue 2's own content (the wood elf) off.
ENERGY = RuleSet(energy_weapons=True)


@lru_cache(maxsize=1)
def game_data() -> GameData:
    return GameData.load(DATA_DIR)


def inst(cid: str, **kw) -> ItemInstance:
    return ItemInstance(instance_id=uuid4().hex, catalog_id=cid, **kw)


def spec(class_id: str = "fighter", items=(), ruleset: RuleSet = ENERGY,
         level: int = 1, coins_gp: int = 1000, abilities=None, **kw) -> CharacterSpec:
    return CharacterSpec(
        name="Hero",
        abilities=abilities or {"STR": 10, "INT": 10, "WIS": 10, "DEX": 10,
                                "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id=class_id, level=level, hp_rolls=[6] * level)],
        alignment="neutral", items=list(items), ruleset=ruleset,
        coins=[CoinStack(denom="gp", count=coins_gp)], **kw)


def make_client(tmp_path):
    """A TestClient over a fresh app whose characters live under ``tmp_path``;
    ``client.characters_dir`` is where to save/load them."""
    from fastapi.testclient import TestClient
    from aose.web.app import create_app
    characters_dir = tmp_path / "characters"
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir()
    app = create_app(
        data_dir=DATA_DIR, characters_dir=characters_dir, drafts_dir=tmp_path / "drafts",
        examples_dir=examples_dir, settings_path=tmp_path / "settings.json")
    client = TestClient(app, follow_redirects=False)
    client.characters_dir = characters_dir
    return client
