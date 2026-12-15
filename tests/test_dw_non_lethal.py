"""Dolmenwood's non-lethal attacks (DPB p168) on OSE's Subduing rule (PB p241):
one RuleSet field, with GameProfile.subdual parameters (A85)."""
import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.games import Games, pinned_spec
from aose.engine.death import DeathError, heal, recover_subdual
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT
from aose.sheet.view import build_sheet
from tests.twin import EXAMPLES_DIR
from aose.web.app import create_app

GAMES = Games.load(DATA_ROOT)
ABILITIES = {"STR": 12, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10}


@pytest.fixture(scope="module")
def dw():
    return GAMES.get("dolmenwood")


@pytest.fixture(scope="module")
def ose():
    return GAMES.get("ose")


def dw_fighter(level=1, max_hp=8, damage=0, subdual=0, subduing=True):
    rolls = [max_hp] + [1] * (level - 1)
    spec = CharacterSpec(
        name="Wendel", race_id="human", alignment="neutral", abilities=dict(ABILITIES),
        classes=[ClassEntry(class_id="fighter", level=level, hp_rolls=rolls)],
        damage_taken=damage, subdual_taken=subdual,
        ruleset=RuleSet(game="dolmenwood", subduing=subduing))
    return pinned_spec(spec, GAMES.get("dolmenwood"))


def ose_fighter(max_hp=8, damage=0, subdual=0, subduing=True):
    return CharacterSpec(
        name="Bran", race_id="human", alignment="neutral", abilities=dict(ABILITIES),
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[max_hp])],
        damage_taken=damage, subdual_taken=subdual, ruleset=RuleSet(subduing=subduing))


@pytest.fixture
def client_dw(tmp_path):
    app = create_app(games=GAMES, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.characters_dir = tmp_path / "characters"
    return c


def test_profile_blocks(ose, dw):
    o, w = ose.game.subdual, dw.game.subdual
    assert (o.magic_heals_first, o.recovery_per_level_per_hour) == (False, 0)
    assert (w.page, w.magic_heals_first, w.recovery_per_level_per_hour) == ("DPB p168", True, 1)


def test_magic_heals_nonlethal_first_only_in_dolmenwood(dw, ose):   # Review Focus 3
    s = dw_fighter(level=1, max_hp=8, damage=3, subdual=4)
    assert s.ruleset.subduing
    heal(s, dw, 6, magical=True)
    assert (s.subdual_taken, s.damage_taken) == (0, 1)
    o = ose_fighter(max_hp=8, damage=3, subdual=4)
    heal(o, ose, 6, magical=True)
    assert (o.subdual_taken, o.damage_taken) == (4, 0)


def test_ordinary_healing_leaves_nonlethal_in_dolmenwood(dw):
    s = dw_fighter(max_hp=8, damage=3, subdual=4)
    heal(s, dw, 2)
    assert (s.subdual_taken, s.damage_taken) == (4, 1)


def test_nonlethal_recovers_level_per_hour(dw):
    s = dw_fighter(level=4, max_hp=8, subdual=9)
    assert recover_subdual(s, dw, 2) == 8 and s.subdual_taken == 1
    assert recover_subdual(s, dw, 3) == 1 and s.subdual_taken == 0


def test_recover_refuses_bad_hours(dw):
    s = dw_fighter(level=4, subdual=9)
    for hours in (0, 25):
        with pytest.raises(DeathError):
            recover_subdual(s, dw, hours)


def test_recover_is_refused_in_ose(ose):
    with pytest.raises(DeathError, match="referee"):
        recover_subdual(ose_fighter(subdual=4), ose, 1)


def test_sheet_recovery_rate_only_under_the_rule(dw, ose):
    assert build_sheet(dw_fighter(level=3, subdual=2), dw).subdual_recovery == 3
    assert "subdual_recovery" not in build_sheet(dw_fighter(subduing=False), dw).model_dump()
    assert "subdual_recovery" not in build_sheet(ose_fighter(subdual=2), ose).model_dump()


def test_recover_route(client_dw):
    save_character("wendel", dw_fighter(level=2, subdual=5), client_dw.characters_dir)
    r = client_dw.post("/character/wendel/hp/subdual/recover", data={"hours": "2"})
    assert r.status_code == 303
    assert load_character("wendel", client_dw.characters_dir).subdual_taken == 1
    r = client_dw.post("/character/wendel/hp/subdual/recover", data={"hours": "0"})
    assert r.status_code == 400


def test_dw_catalogue_binds_subduing(dw):
    assert "subduing" not in dw.game.pinned_rules
    group = next(g for g in dw.optional_rules.groups if g.id == "dw_combat")
    row = next(r for r in group.rules if r.id == "dw_non_lethal_attacks")
    assert row.setting == "subduing"
