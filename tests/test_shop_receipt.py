"""The sheet shop's purse and receipt: it spends the coins on the person
(a belt pouch included), records each purchase on the visit's receipt, and a
Return gives back exactly what was paid (design 2026-12-14, shop steps 1-2)."""
import pytest
from fastapi.testclient import TestClient

from tests.acquire_helpers import acquire, acquire_item
from aose.characters import load_character, save_character
from aose.models import CharacterSpec, ClassEntry, CoinStack
from aose.models.character import ContainerInstance
from aose.models.storage import StorageLocation
from aose.paths import game_dir
from aose.web.app import create_app


@pytest.fixture
def client(tmp_path):
    characters_dir = tmp_path / "characters"
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir()
    app = create_app(
        data_dir=game_dir("ose"), characters_dir=characters_dir, drafts_dir=tmp_path / "drafts",
        examples_dir=examples_dir, settings_path=tmp_path / "settings.json",
    )
    c = TestClient(app, follow_redirects=False)
    c._characters_dir = characters_dir
    return c


POUCH = StorageLocation(kind="container", id="pouch")


def _save(client, coins):
    spec = CharacterSpec(
        name="Hero", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral", coins=coins,
        containers=[ContainerInstance(instance_id="pouch", catalog_id="sack_small")])
    save_character("hero", spec, client._characters_dir)


def _hero(client):
    return load_character("hero", client._characters_dir)


def _coins(spec):
    return sorted((c.denom, c.count, c.location.kind) for c in spec.coins if c.count)


def _payload(client):
    return client.get("/character/hero", headers={"X-AOSE-SPA": "1"}).json()["data"]


def test_purse_counts_coins_in_a_carried_container(client):
    """A kit character keeps its gold in a belt pouch: the shop can spend it."""
    _save(client, [CoinStack(denom="gp", count=3), CoinStack(denom="sp", count=5),
                   CoinStack(denom="gp", count=20, location=POUCH),
                   CoinStack(denom="gp", count=40, location=StorageLocation(kind="stashed"))])
    data = _payload(client)
    assert data["gold"] == 23.5
    assert data["purse"] == [{"denom": "gp", "count": 23}, {"denom": "sp", "count": 5}]
    r = acquire_item(client, "/character/hero", "lantern", mode="buy")
    assert r.status_code == 303, r.text
    spec = _hero(client)
    # 10 gp: the loose coins first, then the pouch; the stash is untouched
    assert sum(c.count * {"gp": 100, "sp": 10}[c.denom] for c in spec.coins
               if c.location.kind != "stashed") == 1350
    assert any(c.denom == "gp" and c.count == 40 and c.location.kind == "stashed" for c in spec.coins)


def test_buy_then_return_restores_the_coins_and_the_gear(client):
    _save(client, [CoinStack(denom="gp", count=30)])
    assert acquire_item(client, "/character/hero", "lantern", mode="buy").status_code == 303
    assert acquire_item(client, "/character/hero", "torch", mode="buy").status_code == 303
    receipt = _payload(client)["shop_visit"]
    assert [(r["catalog_id"], r["paid_cp"]) for r in receipt] == [("lantern", 1000), ("torch", 100)]
    r = client.post("/character/hero/acquire/return", data={"line_id": receipt[0]["id"]})
    assert r.status_code == 303, r.text
    spec = _hero(client)
    assert not any(i.catalog_id == "lantern" for i in spec.items)
    assert sum(c.count * {"gp": 100, "sp": 10, "cp": 1}[c.denom] for c in spec.coins) == 2900
    assert [r.catalog_id for r in spec.shop_visit] == ["torch"]


def test_return_takes_back_only_the_bought_units_of_a_stack(client):
    """Bought torches merge into the six the hero already had: a Return takes
    back the bought ones only, and refuses once they are gone."""
    from aose.models import ItemInstance
    _save(client, [CoinStack(denom="gp", count=30)])
    spec = _hero(client)
    spec.items.append(ItemInstance(instance_id="old", catalog_id="torch", count=6))
    save_character("hero", spec, client._characters_dir)
    assert acquire_item(client, "/character/hero", "torch", mode="buy").status_code == 303
    line = _payload(client)["shop_visit"][0]
    bought = line["units"]
    assert sum(i.count for i in _hero(client).items if i.catalog_id == "torch") == 6 + bought
    assert client.post("/character/hero/acquire/return", data={"line_id": line["id"]}).status_code == 303
    assert sum(i.count for i in _hero(client).items if i.catalog_id == "torch") == 6


def test_a_container_goes_back_only_when_empty(client):
    _save(client, [CoinStack(denom="gp", count=30)])
    assert acquire_item(client, "/character/hero", "backpack", mode="buy").status_code == 303
    spec = _hero(client)
    line = spec.shop_visit[0]
    spec.coins.append(CoinStack(denom="gp", count=1,
                                location=StorageLocation(kind="container", id=line.instances[0])))
    save_character("hero", spec, client._characters_dir)
    r = client.post("/character/hero/acquire/return", data={"line_id": line.id})
    assert r.status_code == 400 and "Empty the Backpack first" in r.text


def test_done_ends_the_visit_and_keeps_the_gear(client):
    _save(client, [CoinStack(denom="gp", count=30)])
    acquire_item(client, "/character/hero", "lantern", mode="buy")
    assert client.post("/character/hero/acquire/done").status_code == 303
    spec = _hero(client)
    assert spec.shop_visit == [] and any(i.catalog_id == "lantern" for i in spec.items)
    assert "shop_visit" not in spec.model_dump()


def test_free_adds_are_not_on_the_receipt(client):
    _save(client, [CoinStack(denom="gp", count=30)])
    assert acquire(client, "/character/hero", kind="catalog", catalog_id="sword").status_code == 303
    assert _hero(client).shop_visit == []


def test_material_purchase_carries_its_wait(tmp_path):
    """Dolmenwood's cold iron and silver are made to order (DPB p119)."""
    from aose.data.loader import GameData
    from aose.engine import acquire as engine
    from aose.models import RuleSet
    from aose.models.acquisition import AcquisitionLine
    data = GameData.load(game_dir("dolmenwood"))
    spec = CharacterSpec(
        name="Ysolde", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral", coins=[CoinStack(denom="gp", count=100)],
        ruleset=RuleSet(game="dolmenwood"))
    line = AcquisitionLine(kind="catalog", catalog_id="longsword", material_id="cold_iron")
    receipt = engine.buy_with_receipt(spec, line, data, spec.ruleset)
    assert receipt.paid_cp == 2000 and "2d6 days" in receipt.wait
    engine.return_purchase(spec, receipt, data)
    assert sum(c.count for c in spec.coins if c.denom == "gp") == 100
