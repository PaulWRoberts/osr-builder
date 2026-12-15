"""Sheet routes for death: death's door, Undo, Resurrect, bed rest, Weakened."""

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.models import CharacterSpec, ClassEntry, Retainer, RuleSet, SpellSlot
from aose.web.app import create_app
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
DOOR = RuleSet(deaths_door=True)


@pytest.fixture
def client(tmp_path):
    characters_dir = tmp_path / "characters"
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir()
    app = create_app(
        data_dir=DATA_DIR, characters_dir=characters_dir, drafts_dir=tmp_path / "drafts",
        examples_dir=examples_dir, settings_path=tmp_path / "settings.json",
    )
    c = TestClient(app, follow_redirects=False)
    c._characters_dir = characters_dir
    return c


def _fighter(**extra):
    return CharacterSpec(
        name="Bran",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[12])],
        alignment="neutral", **extra,
    )


def _save(client, spec, cid="bran"):
    save_character(cid, spec, client._characters_dir)


def _load(client, cid="bran"):
    return load_character(cid, client._characters_dir)


def test_heal_magical_revives_dying(client):
    _save(client, _fighter(ruleset=DOOR, damage_taken=14, death_state="dying"))
    r = client.post("/character/bran/hp/heal", data={"amount": "3", "magical": "true"})
    assert r.status_code == 303
    spec = _load(client)
    assert spec.death_state == "alive" and spec.weakened


def test_mundane_heal_dying_is_400(client):
    _save(client, _fighter(ruleset=DOOR, damage_taken=14, death_state="dying"))
    assert client.post("/character/bran/hp/heal", data={"amount": "3"}).status_code == 400


def test_next_round_and_bind(client):
    _save(client, _fighter(ruleset=DOOR, damage_taken=14, death_state="dying"))
    assert client.post("/character/bran/death/next-round").status_code == 303
    assert _load(client).damage_taken == 15
    assert client.post("/character/bran/death/bind").status_code == 303
    spec = _load(client)
    assert spec.death_state == "alive" and spec.weakened and 1 <= spec.revive_turns <= 6


def test_undo_route(client):
    _save(client, _fighter(damage_taken=12, death_state="dead", damage_before_death=4))
    assert client.post("/character/bran/death/undo").status_code == 303
    spec = _load(client)
    assert spec.death_state == "alive" and spec.damage_taken == 4


def test_undo_strict_is_400(client, strict):
    _save(client, _fighter(damage_taken=12, death_state="dead", damage_before_death=4))
    r = client.post("/character/bran/death/undo")
    assert r.status_code == 400
    assert "referee" in r.text
    assert _load(client).death_state == "dead"


def test_resurrect_route_allowed_in_strict(client, strict):
    _save(client, _fighter(damage_taken=12, death_state="dead"))
    assert client.post("/character/bran/death/resurrect").status_code == 303
    spec = _load(client)
    assert spec.death_state == "alive" and spec.resurrections == 1 and spec.weakened


def test_bed_rest_route(client):
    _save(client, _fighter(weakened=True, damage_taken=11))
    assert client.post("/character/bran/death/bed-rest").status_code == 303
    assert not _load(client).weakened


def test_retainer_death_routes(client):
    npc = _fighter(ruleset=DOOR, damage_taken=14, death_state="dying")
    pc = _fighter(retainers=[Retainer(id="r1", spec=npc, loyalty=7, role="Porter")])
    _save(client, pc)
    assert client.post("/character/bran/retainer/r1/death/bind").status_code == 303
    r = _load(client).retainers[0].spec
    assert r.death_state == "alive" and r.weakened


def test_retainer_hp_stepper_kills(client):
    npc = _fighter(damage_taken=11)
    _save(client, _fighter(retainers=[Retainer(id="r1", spec=npc, loyalty=7, role="")]))
    assert client.post("/character/bran/retainer/r1/hp", data={"delta": "-1"}).status_code == 303
    r = _load(client).retainers[0].spec
    assert r.death_state == "dead" and r.damage_before_death == 11


def _mu(**extra):
    return CharacterSpec(
        name="Mu",
        abilities={"STR": 10, "INT": 13, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="magic_user", level=1, hp_rolls=[4],
                            spellbook=["magic_user_sleep"],
                            slots=[SpellSlot(level=1, spell_id="magic_user_sleep")])],
        alignment="neutral", **extra,
    )


def test_cast_refused_when_weakened(client):
    _save(client, _mu(weakened=True, damage_taken=3), "mu")
    r = client.post("/character/mu/spells/cast", data={"class_id": "magic_user", "slot_index": "0"})
    assert r.status_code == 400 and "Weakened" in r.text


def test_cast_refused_when_dead(client):
    _save(client, _mu(damage_taken=4), "mu")
    r = client.post("/character/mu/spells/cast", data={"class_id": "magic_user", "slot_index": "0"})
    assert r.status_code == 400 and "down" in r.text


def test_full_day_rest_weakened_heals_nothing(client):
    _save(client, _fighter(weakened=True, damage_taken=11, pending_rest_heal=3))
    r = client.post("/character/bran/rest/full-day", data={"mode": "keep"})
    assert r.status_code == 303
    spec = _load(client)
    assert spec.damage_taken == 11 and spec.pending_rest_heal is None and spec.weakened


def test_rest_refused_when_dying(client):
    _save(client, _fighter(ruleset=DOOR, damage_taken=14, death_state="dying"))
    assert client.post("/character/bran/rest/night", data={"mode": "keep"}).status_code == 400
    assert client.post("/character/bran/rest/full-day/roll").status_code == 400


def test_retainer_magical_heal_revives(client):
    npc = _fighter(ruleset=DOOR, damage_taken=14, death_state="dying")
    _save(client, _fighter(retainers=[Retainer(id="r1", spec=npc, loyalty=7, role="")]))
    r = client.post("/character/bran/retainer/r1/hp/heal", data={"amount": "1", "magical": "true"})
    assert r.status_code == 303
    ret = _load(client).retainers[0].spec
    assert ret.death_state == "alive" and ret.weakened


def test_scroll_cast_refused_when_down(client):
    from aose.models import SpellSource, SpellSourceEntry
    scroll = SpellSource(instance_id="s1", kind="scroll", caster_type="arcane", name="Scroll", unlocked=True,
                         entries=[SpellSourceEntry(spell_id="magic_user_sleep")])
    _save(client, _mu(damage_taken=4, spell_sources=[scroll]), "mu")
    r = client.post("/character/mu/spell-sources/cast",
                    data={"instance_id": "s1", "spell_id": "magic_user_sleep"})
    assert r.status_code == 400 and "down" in r.text
