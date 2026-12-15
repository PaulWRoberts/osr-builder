"""Subdual damage (Subduing, PB p241): a separate tally that marks a character
Subdued but never wounds or kills. Referee's calls in
docs/superpowers/specs/2026-12-08-subdual-damage-design.md."""

import pytest

from aose.data.loader import GameData
from aose.engine import death, hp
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import game_dir

DATA_DIR = game_dir("ose")


@pytest.fixture(scope="module")
def game_data():
    return GameData.load(DATA_DIR)


def _fighter(damage_taken=0, subdual_taken=0, **rules):
    """Fighter with 12 max HP (CON 10)."""
    return CharacterSpec(
        name="Bran",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[12])],
        alignment="neutral",
        damage_taken=damage_taken,
        subdual_taken=subdual_taken,
        ruleset=RuleSet(subduing=True, **rules),
    )


# ── Rule binding ────────────────────────────────────────────────────────────

def test_rule_bound_in_catalogue(game_data):
    assert game_data.optional_rules.setting_names()["subduing"] == "Subduing"


def test_presets(game_data):
    from aose.engine.presets import builtin_presets
    on = {p.id: p.ruleset.subduing for p in builtin_presets(game_data)}
    assert on == {"beginner": False, "pure_bx": False, "adnd_hybrid": True}


def test_projection_carries_subdual():
    from aose.campaigns.projection import CHARACTER_FIELDS, RULE_FIELDS
    assert "subdual_taken" in CHARACTER_FIELDS
    assert "subduing" in RULE_FIELDS


# ── Engine ──────────────────────────────────────────────────────────────────

def test_subdual_is_separate_from_real_damage(game_data):
    spec = _fighter(damage_taken=2)
    death.take_subdual(spec, game_data, 4)
    death.take_subdual(spec, game_data, 1)
    assert spec.subdual_taken == 5
    assert spec.damage_taken == 2
    assert hp.current_hp(spec, game_data) == 10


def test_subdual_caps_at_max_hp(game_data):
    spec = _fighter()
    death.take_subdual(spec, game_data, 50)
    assert spec.subdual_taken == 12
    assert spec.death_state == "alive"


def test_subdued_at_threshold(game_data):
    spec = _fighter(damage_taken=5, subdual_taken=6)
    assert not death.is_subdued(spec, game_data)
    death.take_subdual(spec, game_data, 1)
    assert death.is_subdued(spec, game_data)


def test_weakened_subdued_by_one(game_data):
    spec = _fighter(damage_taken=11)
    spec.weakened = True
    death.take_subdual(spec, game_data, 1)
    assert death.is_subdued(spec, game_data)


def test_healing_leaves_subdual(game_data):
    spec = _fighter(damage_taken=6, subdual_taken=6)
    assert death.is_subdued(spec, game_data)
    death.heal(spec, game_data, 3)
    assert spec.subdual_taken == 6
    assert not death.is_subdued(spec, game_data)
    death.heal(spec, game_data, 3, magical=True)
    assert spec.subdual_taken == 6


def test_clear(game_data):
    spec = _fighter(subdual_taken=7)
    death.clear_subdual(spec)
    assert spec.subdual_taken == 0


def test_lethal_damage_clears_subdual(game_data):
    spec = _fighter(subdual_taken=9)
    death.take_damage(spec, game_data, 12)
    assert spec.death_state == "dead"
    assert spec.subdual_taken == 0
    assert not death.is_subdued(spec, game_data)


def test_dying_clears_subdual(game_data):
    spec = _fighter(subdual_taken=3, deaths_door=True)
    death.take_damage(spec, game_data, 13)
    assert spec.death_state == "dying"
    assert spec.subdual_taken == 0


def test_normalise_to_dead_clears_subdual(game_data):
    spec = _fighter(damage_taken=12, subdual_taken=4)   # an old save at 0 hp
    death.normalise(spec, game_data)
    assert spec.subdual_taken == 0


def test_non_lethal_real_damage_keeps_subdual(game_data):
    spec = _fighter(subdual_taken=4)
    death.take_damage(spec, game_data, 3)
    assert spec.subdual_taken == 4


@pytest.mark.parametrize("setup, message", [
    (lambda s: None, "zero or more"),
    (lambda s: setattr(s.ruleset, "subduing", False), "not in use"),
    (lambda s: setattr(s, "damage_taken", 12), "down"),
])
def test_refusals(game_data, setup, message):
    spec = _fighter()
    setup(spec)
    amount = -1 if message == "zero or more" else 2
    with pytest.raises(death.DeathError, match=message):
        death.take_subdual(spec, game_data, amount)


def test_rule_off_hides_subdued(game_data):
    spec = _fighter(damage_taken=6, subdual_taken=6)
    spec.ruleset.subduing = False
    assert not death.is_subdued(spec, game_data)


# ── Routes ──────────────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path):
    from fastapi.testclient import TestClient

    from aose.web.app import create_app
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


def _save(client, spec):
    from aose.characters import save_character
    save_character("bran", spec, client._characters_dir)


def _load(client):
    from aose.characters import load_character
    return load_character("bran", client._characters_dir)


def test_damage_route_subdual_and_clear(client):
    _save(client, _fighter(damage_taken=1))
    r = client.post("/character/bran/hp/damage", data={"amount": "5", "subdual": "true"})
    assert r.status_code == 303
    spec = _load(client)
    assert (spec.damage_taken, spec.subdual_taken) == (1, 5)
    client.post("/character/bran/hp/damage", data={"amount": "2"})
    assert (_load(client).damage_taken, _load(client).subdual_taken) == (3, 5)
    assert client.post("/character/bran/hp/subdual/clear").status_code == 303
    assert _load(client).subdual_taken == 0


def test_damage_route_subdual_rule_off_is_400(client):
    spec = _fighter()
    spec.ruleset.subduing = False
    _save(client, spec)
    r = client.post("/character/bran/hp/damage", data={"amount": "5", "subdual": "true"})
    assert r.status_code == 400


def test_retainer_subdual_routes(client):
    from aose.models import Retainer
    npc = _fighter()
    pc = _fighter()
    pc.retainers = [Retainer(id="r1", spec=npc, loyalty=7, role="")]
    _save(client, pc)
    r = client.post("/character/bran/retainer/r1/hp/damage", data={"amount": "4", "subdual": "true"})
    assert r.status_code == 303
    ret = _load(client).retainers[0].spec
    assert (ret.damage_taken, ret.subdual_taken) == (0, 4)
    client.post("/character/bran/retainer/r1/hp/subdual/clear")
    assert _load(client).retainers[0].spec.subdual_taken == 0


# ── Sheet ───────────────────────────────────────────────────────────────────

def test_sheet_fields(game_data):
    from aose.sheet.view import build_sheet
    sheet = build_sheet(_fighter(damage_taken=5, subdual_taken=7), game_data)
    assert (sheet.subduing, sheet.subdual_taken, sheet.is_subdued) == (True, 7, True)
    off = _fighter(subdual_taken=7)
    off.ruleset.subduing = False
    sheet = build_sheet(off, game_data)
    assert (sheet.subduing, sheet.subdual_taken, sheet.is_subdued) == (False, 0, False)


def test_sheet_html_subdued_stamp_and_controls(client):
    _save(client, _fighter(damage_taken=5, subdual_taken=7))
    html = client.get("/character/bran").text
    assert 'name="subdual"' in html
    assert "/hp/subdual/clear" in html
    assert ">Subdued</div>" in html
    assert "7 subdual" in html


def test_sheet_html_no_subdual_when_rule_off(client):
    spec = _fighter()
    spec.ruleset.subduing = False
    _save(client, spec)
    html = client.get("/character/bran").text
    assert 'name="subdual"' not in html
    assert "Subdued" not in html


def test_retainer_sheet_payload(client):
    from aose.models import Retainer
    pc = _fighter()
    pc.retainers = [Retainer(id="r1", spec=_fighter(subdual_taken=12), loyalty=7, role="")]
    _save(client, pc)
    from aose.sheet.view import build_sheet
    sheet = build_sheet(_load(client), client.app.state.games.get("ose"))
    rs = sheet.companions.retainers[0].sheet
    assert (rs["subduing"], rs["subdual_taken"], rs["is_subdued"]) == (True, 12, True)
