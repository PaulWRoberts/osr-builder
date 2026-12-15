"""Firearm item cards: quality params, breakage, armour penetration (spec §3, §6)."""
from aose.engine.detail import item_card
from aose.models import RuleSet
from tests.firearm_helpers import FIREARMS, game_data

PENETRATION = RuleSet(black_powder_firearms=True, firearm_armour_penetration=True)


def _stats(card):
    return {s.label: s.value for s in card.stats}


def test_card_qualities():
    data = game_data()
    q = _stats(item_card(data.items["matchlock_pistol"], ruleset=FIREARMS))["Qualities"]
    assert "Club (1d4)" in q and "Misfire (1–3, damp 1–6)" in q and "Clubbing" not in q
    q = _stats(item_card(data.items["wheellock_musket"], ruleset=FIREARMS))["Qualities"]
    assert "Club (1d6)" in q and "Misfire (1, damp 1–2)" in q
    q = _stats(item_card(data.items["ion_pistol"]))["Qualities"]
    assert "Club (1d4)" in q


def test_card_breakage_line():
    data = game_data()
    stats = _stats(item_card(data.items["flintlock_blunderbuss"], ruleset=FIREARMS))
    assert "gunsmith" in stats["Breakage"] and "1–3" in stats["Breakage"]
    assert "20gp" in _stats(item_card(data.items["ion_rifle"]))["Breakage"]
    assert "Breakage" not in _stats(item_card(data.items["matchlock_heavy_musket"]))
    assert "Breakage" not in _stats(item_card(data.items["sword"]))


def test_card_armour_penetration_text():
    gun = game_data().items["flintlock_pistol"]
    assert "Armour penetration" in item_card(gun, ruleset=PENETRATION).description
    assert "Armour penetration" not in item_card(gun, ruleset=FIREARMS).description
