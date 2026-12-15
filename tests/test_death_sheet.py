"""The death panel, stamps and Weakened restrictions on the live sheet."""
import re

from aose.models import RuleSet
from aose.sheet.view import build_sheet
from tests.test_death_routes import DOOR, _fighter, _load, _mu, _save, client  # noqa: F401


def test_sheet_payload_death_fields(client):
    _save(client, _fighter(ruleset=RuleSet(deaths_door=True, resurrection_limits=True),
                           damage_taken=12, death_state="dead", damage_before_death=3))
    sheet = build_sheet(_load(client), client.app.state.games.get("ose"))
    assert (sheet.death_state, sheet.is_dead, sheet.is_dying) == ("dead", True, False)
    assert sheet.can_undo_death and not sheet.can_act and sheet.deaths_door
    assert sheet.resurrection.allowed and sheet.resurrection.chance == 75


def test_con_ability_row_shows_resurrection_loss(client):
    _save(client, _fighter(resurrections=2))
    sheet = build_sheet(_load(client), client.app.state.games.get("ose"))
    con = next(a for a in sheet.abilities if a.ability == "CON")
    assert (con.score, con.base_score) == (8, 8)
    assert any(line.source == "Returned from death ×2" for line in con.lines)


def test_old_zero_hp_save_shows_resurrect_not_undo(client):
    _save(client, _fighter(damage_taken=12))
    html = client.get("/character/bran").text
    assert "/death/resurrect" in html
    assert "/death/undo" not in html


def test_dying_shows_round_and_bind(client):
    _save(client, _fighter(ruleset=DOOR, damage_taken=14, death_state="dying"))
    html = client.get("/character/bran").text
    assert "/death/next-round" in html and "/death/bind" in html
    assert "Dying" in html


def test_dead_shows_undo_when_restore_point(client):
    _save(client, _fighter(damage_taken=12, death_state="dead", damage_before_death=3))
    html = client.get("/character/bran").text
    assert "/death/undo" in html and "Undo death" in html


def test_strict_owner_sees_ask_referee(client, strict):
    _save(client, _fighter(damage_taken=12, death_state="dead", damage_before_death=3))
    html = client.get("/character/bran").text
    assert "/death/undo" not in html
    assert "Ask your referee to undo this death" in html


def test_weakened_panel_and_disabled_cast(client):
    _save(client, _mu(weakened=True, revive_turns=4, damage_taken=3), "mu")
    html = client.get("/character/mu").text
    assert "/death/bed-rest" in html and "Wakes in 4 turns" in html
    cast = re.search(r'<button[^>]*>Cast</button>', html).group(0)
    assert "disabled" in cast


def test_limits_caption(client):
    _save(client, _fighter(ruleset=RuleSet(resurrection_limits=True), damage_taken=12))
    html = client.get("/character/bran").text
    assert "75% to survive" in html


def test_heal_form_has_magical_checkbox(client):
    _save(client, _fighter())
    html = client.get("/character/bran").text
    assert 'name="magical"' in html


def test_dying_panel_leaves_magical_healing_to_heal_toggle(client):
    _save(client, _fighter(ruleset=DOOR, damage_taken=14, death_state="dying"))
    html = client.get("/character/bran").text
    assert "Magical healing</button>" not in html
    assert 'name="magical"' in html
