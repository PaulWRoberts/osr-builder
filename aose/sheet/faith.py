"""The cult card: everything a player needs to choose a faith, shared by the
wizard's Faith section and the sheet's Faith modal (CC4 p10, CC6 p10, DG p15)."""
from __future__ import annotations

from aose.data.loader import GameData
from aose.engine.cults import ALIGNMENT_NAMES, alignments_label, cult_alignment_block
from aose.models import CharClass, Cult
from aose.engine.detail import spell_card

_ORDINAL = {1: "1st", 2: "2nd", 3: "3rd", 4: "4th", 5: "5th"}


def ordinal(level: int) -> str:
    return _ORDINAL.get(level, f"{level}th")


def _weapon_names(cult: Cult, data: GameData) -> str:
    return ", ".join(data.items[w].name if w in data.items else w for w in cult.cleric_weapons)


def cult_card(cult: Cult, data: GameData, classes: list[CharClass]) -> dict:
    """A JSON-ready card for ``cult``; ``blocked`` says why ``classes`` can
    never worship it (alignment), or is None."""
    spells = []
    for alt in cult.alternative_spells:
        spell, old = data.spells.get(alt.spell), data.spells.get(alt.replaces)
        if spell is None:
            continue
        spells.append({"id": spell.id, "name": spell.name, "level": spell.level,
                       "replaces_name": old.name if old else alt.replaces,
                       "detail": spell_card(spell, terms=data.game.terms).model_dump()})
    spells.sort(key=lambda s: s["level"])
    source = data.sources.get(cult.source)
    return {
        "id": cult.id,
        "name": cult.name,
        "epithet": cult.epithet,
        "title": f"{cult.name}, {cult.epithet}",
        "source_name": source.label if source else cult.source,
        "page": cult.page,
        "alignments": list(cult.alignments),
        "alignments_label": alignments_label(cult.alignments),
        "deity_alignment_label": ALIGNMENT_NAMES[cult.deity_alignment],
        "deity_alignment_note": cult.deity_alignment_note,
        "description": cult.description,
        "depiction": cult.depiction,
        "domain": cult.domain,
        "holy_symbol": cult.holy_symbol,
        "worshippers": cult.worshippers,
        "holy_garb": cult.holy_garb,
        "prayer": cult.prayer,
        "strictures": cult.strictures,
        "cleric_weapons_label": _weapon_names(cult, data) or None,
        "spells": spells,
        "marks": [{"level": lvl, "ordinal": ordinal(lvl), "text": text}
                  for lvl, text in sorted(cult.marks.items())],
        "blocked": cult_alignment_block(cult, classes) if classes else None,
    }


def faith_groups(cults: list[Cult], data: GameData, classes: list[CharClass]) -> list[dict]:
    """Cards grouped by source, in the given (sources.yaml) order."""
    groups: list[dict] = []
    for cult in cults:
        card = cult_card(cult, data, classes)
        if not groups or groups[-1]["source"] != cult.source:
            groups.append({"source": cult.source, "source_name": card["source_name"], "cults": []})
        groups[-1]["cults"].append(card)
    return groups
