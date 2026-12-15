"""Pending picks: the multi-section wizard steps (Class Setup, Identity) save
each selection as it is made, so a roll that refreshes the page — or leaving
and coming back — keeps it. Next still validates and saves for real."""
from aose.characters import load_draft
from tests.test_wizard_class_setup import (
    _GOOD, _make_client, _new_draft, _roll_hp_through, _rules_form, _set_abilities,
)

SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}


def _payload(client, draft_id, step):
    r = client.get(f"/wizard/{draft_id}/{step}", headers=SPA)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _magic_user_at_class_setup(client):
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(weapon_proficiency="on"))
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "magic_user"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    return draft_id


def _picked_spells(data):
    return [s["id"] for c in data["caster_classes"] for s in c["candidates"] if s["selected"]]


def _picked_weapons(data):
    return [w["id"] for w in data["weapons"] if w["selected"]]


def test_spell_and_weapon_picks_survive_hp_roll(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _magic_user_at_class_setup(client)
    r = client.post(f"/wizard/{draft_id}/picks/class_setup",
                    json={"spell_magic_user": ["magic_user_magic_missile"], "weapon": ["dagger"]})
    assert r.status_code == 204

    _roll_hp_through(client, draft_id)
    data = _payload(client, draft_id, "class_setup")
    assert _picked_spells(data) == ["magic_user_magic_missile"]
    assert _picked_weapons(data) == ["dagger"]

    # Pending only: neither section counts as done until Next validates it.
    draft = load_draft(draft_id, client._drafts_dir)
    assert "proficiencies" not in draft and not draft.get("spells_done")


def test_partial_picks_are_remembered_and_next_clears_them(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _magic_user_at_class_setup(client)
    # A partial proficiency pick (fewer than required) is still remembered.
    client.post(f"/wizard/{draft_id}/picks/class_setup", json={"weapon": [], "spell_magic_user": []})
    _roll_hp_through(client, draft_id)
    r = client.post(f"/wizard/{draft_id}/hp", data={
        "section": ["proficiencies", "spells"],
        "weapon": ["dagger"], "spell_magic_user": ["magic_user_sleep"],
    })
    assert r.headers["location"].endswith("/identity")
    draft = load_draft(draft_id, client._drafts_dir)
    assert "picks" not in draft
    assert draft["spellbooks"]["magic_user"] == ["magic_user_sleep"]


def test_empty_pending_pick_overrides_saved_spells(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _magic_user_at_class_setup(client)
    client.post(f"/wizard/{draft_id}/spells",
                data={"class_id": "magic_user", "spell_magic_user": ["magic_user_magic_missile"]})
    assert _picked_spells(_payload(client, draft_id, "class_setup")) == ["magic_user_magic_missile"]
    client.post(f"/wizard/{draft_id}/picks/class_setup", json={"spell_magic_user": []})
    assert _picked_spells(_payload(client, draft_id, "class_setup")) == []


def test_changing_class_drops_pending_picks(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _magic_user_at_class_setup(client)
    client.post(f"/wizard/{draft_id}/picks/class_setup", json={"weapon": ["dagger"]})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    assert "picks" not in load_draft(draft_id, client._drafts_dir)


def test_picks_reject_bad_shapes_and_unknown_steps(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _magic_user_at_class_setup(client)
    assert client.post(f"/wizard/{draft_id}/picks/class_setup",
                       json={"weapon": "dagger"}).status_code == 400
    assert client.post(f"/wizard/{draft_id}/picks/race", json={}).status_code == 404


def test_identity_choices_save_as_made(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _magic_user_at_class_setup(client)
    _roll_hp_through(client, draft_id)
    client.post(f"/wizard/{draft_id}/hp", data={
        "section": ["proficiencies", "spells"],
        "weapon": ["dagger"], "spell_magic_user": ["magic_user_sleep"],
    })
    url = f"/wizard/{draft_id}/picks/identity"
    assert client.post(url, json={"name": "Mordo"}).status_code == 204
    assert client.post(url, json={"alignment": "neutral"}).status_code == 204
    client.post(url, json={"alignment": "not-an-alignment"})   # ignored
    draft = load_draft(draft_id, client._drafts_dir)
    assert draft["name"] == "Mordo" and draft["alignment"] == "neutral"

    data = _payload(client, draft_id, "identity")
    assert data["draft"]["name"] == "Mordo"
    assert data["draft"]["alignment"] == "neutral"

    client.post(url, json={"name": "  "})
    assert "name" not in load_draft(draft_id, client._drafts_dir)


def test_race_and_class_next_wait_for_a_pick(tmp_path):
    import re
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form())
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})

    def next_button(step):
        html = client.get(f"/wizard/{draft_id}/{step}").text
        return re.search(r'<button[^>]*>(?:(?!</button>).)*Next:', html, re.S).group(0)

    assert "disabled" in next_button("race")
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    assert "disabled" not in next_button("race")
    assert "disabled" in next_button("class")
