"""Retainer quick kits, pinned before Phase 1b generalised them (1b Task 1).

Every class and hireable monster, under two rulesets and three seeds: what
``roll_kit`` + ``apply_kit`` put on a fresh spec, compared order-insensitively.
Set ``AOSE_UPDATE_KITS`` to ``all``, or to comma-separated subjects
(``bard,drow``), to rewrite those records; never as part of an unrelated change."""
import json
import os
import random
from pathlib import Path

from aose.data.loader import GameData
from aose.engine import quick_equipment as qe
from aose.models import CharacterSpec, RuleSet
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))
GOLDEN = Path(__file__).parent / "golden" / "ose_quick_kits.json"
BOOKS = sorted(s for s, src in DATA.sources.items() if not src.core)
RULESETS = {
    "default": RuleSet(),
    "books_bronze": RuleSet(content_sources=BOOKS, weaker_materials=True, dominant_material="bronze"),
}
SEEDS = (0, 1, 2)


def _subjects() -> list[str]:
    return sorted(DATA.classes) + sorted(m for m, mon in DATA.monsters.items() if mon.retainer)


def kit_record(subject: str, ruleset: RuleSet, seed: int) -> dict:
    spec = CharacterSpec(name="R", abilities={a: 10 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
                         race_id="human", classes=[{"class_id": "fighter"}], alignment="neutral",
                         ruleset=ruleset)
    kit = qe.roll_kit(subject, DATA, rng=random.Random(seed), ruleset=ruleset)
    qe.apply_kit(spec, kit, DATA)
    return {
        "items": sorted([i.catalog_id, i.count, i.material_id or "", i.equip or "", i.location.kind]
                        for i in spec.items),
        "containers": sorted(c.catalog_id for c in spec.containers),
        "coins": sorted([c.denom, c.count] for c in spec.coins),
        "equips": dict(sorted(kit.equips.items())),
    }


def all_records() -> dict:
    return {f"{s}|{name}|{seed}": kit_record(s, rs, seed)
            for s in _subjects() for name, rs in RULESETS.items() for seed in SEEDS}


def test_quick_kits_match_the_golden():
    got = all_records()
    update = os.environ.get("AOSE_UPDATE_KITS", "")
    if update:
        old = json.loads(GOLDEN.read_text(encoding="utf-8")) if GOLDEN.exists() else {}
        wanted = None if update == "all" else set(update.split(","))
        new = {k: v if wanted is None or k.split("|")[0] in wanted else old.get(k, v)
               for k, v in got.items()}
        GOLDEN.write_text(json.dumps(new, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    assert got == json.loads(GOLDEN.read_text(encoding="utf-8"))
