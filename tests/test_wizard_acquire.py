"""Wizard ``POST /wizard/{id}/acquire`` and companions carried through a draft."""
from aose.characters import load_character
from aose.characters.storage import list_character_ids
from aose.characters.drafts import load_draft, save_draft
from tests.acquire_helpers import acquire, acquire_item
from tests.test_campaign_wizard import _ready, _start, campaign_setup, game_data  # noqa: F401
from tests.wizard_helpers import drive_wizard_to_equipment, wizard_client
from tests.content_helpers import sources_except


def _equipment_draft(tmp_path, gold=100):
    client = wizard_client(tmp_path)
    draft_id = drive_wizard_to_equipment(client, tmp_path)
    draft = load_draft(draft_id, tmp_path / "drafts")
    draft["gold"] = gold
    save_draft(draft_id, draft, tmp_path / "drafts")
    return client, draft_id


def test_wizard_buy_mule_makes_animal_and_survives_navigation(tmp_path):
    client, draft_id = _equipment_draft(tmp_path)
    r = acquire(client, f"/wizard/{draft_id}", mode="buy",
                kind="catalog", catalog_id="mule", count=1)
    assert r.status_code == 303, r.text
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert [a["catalog_id"] for a in draft["animals"]] == ["mule"]
    assert not draft["items"]
    assert draft["gold"] == 70
    assert draft["gold_locked"] is True
    assert client.get(f"/wizard/{draft_id}/review").status_code == 200
    assert client.get(f"/wizard/{draft_id}/equipment").status_code == 200
    assert client.post(f"/wizard/{draft_id}/finalize").status_code == 303
    cid = next(client._characters_dir.iterdir()).stem
    spec = load_character(cid, client._characters_dir)
    assert [a.catalog_id for a in spec.animals] == ["mule"]


def test_wizard_buy_vehicle_round_trips(tmp_path):
    client, draft_id = _equipment_draft(tmp_path, gold=150)
    r = acquire(client, f"/wizard/{draft_id}", mode="buy",
                kind="catalog", catalog_id="cart", count=1)
    assert r.status_code == 303, r.text
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert [v["catalog_id"] for v in draft["vehicles"]] == ["cart"]
    assert draft["gold"] == 50
    # a later unrelated write-back keeps the vehicle
    r = acquire_item(client, f"/wizard/{draft_id}", "torch", mode="buy")
    assert r.status_code == 303, r.text
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert [v["catalog_id"] for v in draft["vehicles"]] == ["cart"]
    assert client.post(f"/wizard/{draft_id}/finalize").status_code == 303
    cid = next(client._characters_dir.iterdir()).stem
    assert [v.catalog_id for v in load_character(cid, client._characters_dir).vehicles] == ["cart"]


def test_wizard_buy_without_funds_changes_nothing(tmp_path):
    client, draft_id = _equipment_draft(tmp_path, gold=5)
    locked = load_draft(draft_id, tmp_path / "drafts").get("gold_locked")
    r = acquire(client, f"/wizard/{draft_id}", mode="buy",
                kind="catalog", catalog_id="mule", count=1)
    assert r.status_code == 400
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert not draft.get("animals") and draft["gold"] == 5
    assert draft.get("gold_locked") == locked


def test_wizard_refuses_magic_and_add_mode(tmp_path):
    client, draft_id = _equipment_draft(tmp_path)
    r = acquire(client, f"/wizard/{draft_id}", mode="buy", kind="enchanted",
                catalog_id="sword", enchantment_id="sword_plus_1", count=1)
    assert r.status_code == 400
    r = acquire_item(client, f"/wizard/{draft_id}", "torch", mode="add")
    assert r.status_code == 400
    r = acquire(client, f"/wizard/{draft_id}", mode="buy", kind="gem", value=10, count=1)
    assert r.status_code == 400
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert not draft.get("items") and draft["gold"] == 100


def test_wizard_acquire_rejects_bad_line(tmp_path):
    client, draft_id = _equipment_draft(tmp_path)
    r = client.post(f"/wizard/{draft_id}/acquire", data={"line": "not json", "mode": "buy"})
    assert r.status_code == 400


def test_wizard_payload_carries_acquisition_and_url(tmp_path):
    client, draft_id = _equipment_draft(tmp_path)
    page = client.get(f"/wizard/{draft_id}/equipment")
    assert page.status_code == 200
    assert f"/wizard/{draft_id}/acquire" in page.text


def test_campaign_draft_refuses_disabled_pick(campaign_setup, tmp_path):
    app, client, service, campaign_id, rules, owner = campaign_setup
    rules.content_sources=sources_except("carcass_crawler_3")  # barrel's source
    service.update_rules(campaign_id, "uid-alice", rules)
    draft_id = _start(client, campaign_id)
    drafts = tmp_path / "users/uid-alice/drafts"
    draft = _ready(tmp_path, draft_id)
    draft["gold"] = 100
    save_draft(draft_id, draft, drafts)
    r = acquire(client, f"/wizard/{draft_id}", mode="buy",
                kind="catalog", catalog_id="barrel", count=1)
    assert r.status_code == 403
    assert r.json()["detail"] == "This item is disabled by the campaign's GM."
    current = load_draft(draft_id, drafts)
    assert not current.get("containers") and current["gold"] == 100
    assert not current.get("gold_locked")


def test_campaign_draft_companion_passes_creation_validation(campaign_setup, tmp_path):
    app, client, service, campaign_id, rules, owner = campaign_setup
    draft_id = _start(client, campaign_id)
    drafts = tmp_path / "users/uid-alice/drafts"
    draft = _ready(tmp_path, draft_id)
    draft["gold"] = 100
    save_draft(draft_id, draft, drafts)
    r = acquire(client, f"/wizard/{draft_id}", mode="buy",
                kind="catalog", catalog_id="mule", count=1)
    assert r.status_code == 200, r.text  # the campaign client follows the 303
    assert [a["catalog_id"] for a in load_draft(draft_id, drafts)["animals"]] == ["mule"]
    before = set(list_character_ids(owner))
    assert client.post(f"/wizard/{draft_id}/finalize").status_code == 200
    (created,) = set(list_character_ids(owner)) - before
    assert [a.catalog_id for a in load_character(created, owner).animals] == ["mule"]


def test_wizard_old_routes_gone(tmp_path):
    client, draft_id = _equipment_draft(tmp_path)
    for path in ("equipment/buy", "equipment/add"):
        r = client.post(f"/wizard/{draft_id}/{path}", data={"item_id": "torch"})
        assert r.status_code in (404, 405), path


# ── Companions on the equipment step: shown, loadable, sold back ──────────

SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}


def _groups(client, draft_id):
    r = client.get(f"/wizard/{draft_id}/equipment", headers=SPA)
    assert r.status_code == 200, r.text
    return r.json()["data"]["inventory_groups"]


def _group(groups, kind, id_=None):
    return next(g for g in groups if g["kind"] == kind and (id_ is None or g["id"] == id_))


def _mule_with_torches(client, draft_id, tmp_path):
    assert acquire(client, f"/wizard/{draft_id}", mode="buy",
                   kind="catalog", catalog_id="mule", count=1).status_code == 303
    assert acquire_item(client, f"/wizard/{draft_id}", "torch", mode="buy").status_code == 303
    draft = load_draft(draft_id, tmp_path / "drafts")
    mule = draft["animals"][-1]["instance_id"]
    torch = next(i["instance_id"] for i in draft["items"] if i["catalog_id"] == "torch")
    r = client.post(f"/wizard/{draft_id}/inventory/move", data={
        "category": "item", "instance_id": torch, "src_kind": "carried",
        "dest_kind": "animal", "dest_id": mule})
    assert r.status_code == 303, r.text
    return mule, torch


def test_wizard_shows_each_companion_with_what_it_carries(tmp_path):
    client, draft_id = _equipment_draft(tmp_path, gold=200)
    for item in ("cart", "mule"):  # with the helper's mule: two mules
        assert acquire(client, f"/wizard/{draft_id}", mode="buy",
                       kind="catalog", catalog_id=item, count=1).status_code == 303
    mule, torch = _mule_with_torches(client, draft_id, tmp_path)
    groups = _groups(client, draft_id)
    animals = [g for g in groups if g["kind"] == "animal"]
    assert len(animals) == 2 and {g["label"] for g in animals} == {"Mule"}
    assert [g["label"] for g in groups if g["kind"] == "vehicle"] == ["Cart"]
    assert [r["instance_id"] for r in _group(groups, "animal", mule)["loose"]] == [torch]
    assert not any(r["id"] == "torch" for r in _group(groups, "carried")["loose"])

    html = client.get(f"/wizard/{draft_id}/equipment").text
    assert html.count('data-pane-kind="animal"') == 2
    assert 'data-pane-kind="vehicle"' in html
    # the torch on the mule opens its own item overlay (Move it back from there)
    assert f'data-modal="modal-item-animal-{mule}-{torch}"' in html
    assert f'id="modal-item-animal-{mule}-{torch}"' in html
    # every companion can be sold back from the step
    assert html.count(f'action="/wizard/{draft_id}/companion/remove"') == 3


def test_wizard_sells_a_mule_back_and_its_load_returns_to_carried(tmp_path):
    client, draft_id = _equipment_draft(tmp_path)
    mule, torch = _mule_with_torches(client, draft_id, tmp_path)
    assert load_draft(draft_id, tmp_path / "drafts")["gold"] == 69
    r = client.post(f"/wizard/{draft_id}/companion/remove",
                    data={"kind": "animal", "instance_id": mule, "mode": "sell"})
    assert r.status_code == 303, r.text
    assert r.headers["location"] == f"/wizard/{draft_id}/equipment"
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert draft["animals"] == []
    assert draft["gold"] == 69 + 15          # half price, as an item sells
    (back,) = [i for i in draft["items"] if i["catalog_id"] == "torch"]
    assert back["location"] == {"kind": "carried", "id": None} and back["count"] == 6
    groups = _groups(client, draft_id)
    assert not [g for g in groups if g["kind"] == "animal"]
    assert [r["id"] for r in _group(groups, "carried")["loose"]] == ["torch"]


def test_wizard_refunds_or_releases_companions(tmp_path):
    client, draft_id = _equipment_draft(tmp_path, gold=200)
    for item in ("mule", "cart"):
        assert acquire(client, f"/wizard/{draft_id}", mode="buy",
                       kind="catalog", catalog_id=item, count=1).status_code == 303
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert draft["gold"] == 70
    mule, cart = draft["animals"][0]["instance_id"], draft["vehicles"][0]["instance_id"]
    r = client.post(f"/wizard/{draft_id}/companion/remove",
                    data={"kind": "vehicle", "instance_id": cart, "mode": "refund"})
    assert r.status_code == 303, r.text
    r = client.post(f"/wizard/{draft_id}/companion/remove",
                    data={"kind": "animal", "instance_id": mule, "mode": "drop"})
    assert r.status_code == 303, r.text
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert draft["vehicles"] == [] and draft["animals"] == []
    assert draft["gold"] == 170


def test_wizard_companion_remove_refuses_bad_input(tmp_path):
    client, draft_id = _equipment_draft(tmp_path)
    assert acquire(client, f"/wizard/{draft_id}", mode="buy",
                   kind="catalog", catalog_id="mule", count=1).status_code == 303
    mule = load_draft(draft_id, tmp_path / "drafts")["animals"][0]["instance_id"]
    for data in ({"kind": "animal", "instance_id": "nope", "mode": "sell"},
                 {"kind": "animal", "instance_id": mule, "mode": "steal"},
                 {"kind": "retainer", "instance_id": mule, "mode": "sell"},
                 {"kind": "vehicle", "instance_id": mule, "mode": "sell"}):
        r = client.post(f"/wizard/{draft_id}/companion/remove", data=data)
        assert r.status_code == 400, data
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert [a["instance_id"] for a in draft["animals"]] == [mule] and draft["gold"] == 70


def test_wizard_unsold_mule_finalizes_with_its_load(tmp_path):
    client, draft_id = _equipment_draft(tmp_path)
    mule, torch = _mule_with_torches(client, draft_id, tmp_path)
    assert client.post(f"/wizard/{draft_id}/finalize").status_code == 303
    cid = next(client._characters_dir.iterdir()).stem
    spec = load_character(cid, client._characters_dir)
    assert [a.instance_id for a in spec.animals] == [mule]
    (held,) = [i for i in spec.items if i.catalog_id == "torch"]
    assert held.location.kind == "animal" and held.location.id == mule


def test_personal_draft_disabled_pick_names_the_content_rules(tmp_path):
    client, draft_id = _equipment_draft(tmp_path)
    draft = load_draft(draft_id, tmp_path / "drafts")
    draft.setdefault("ruleset", {})["content_sources"] = sources_except("carcass_crawler_3")
    save_draft(draft_id, draft, tmp_path / "drafts")
    r = acquire(client, f"/wizard/{draft_id}", mode="buy",
                kind="catalog", catalog_id="barrel", count=1)
    assert r.status_code == 403
    assert r.json()["detail"] == "This item is disabled by the content rules."
