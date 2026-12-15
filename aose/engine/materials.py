"""Item materials (CC5 p16-17): which materials fit which items, and what they
cost.  Pure derivations over ``GameData.materials``; the effects themselves are
applied by the item front door's material layer (``aose/engine/items.py``)."""
from __future__ import annotations

from fractions import Fraction

from aose.engine.item_match import admits, nature
from aose.engine.sources import content_available
from aose.models import Material, RuleSet


def fits(item, material: Material, ruleset: RuleSet) -> bool:
    if nature(item) not in material.effects:
        return False
    if admits(item, material.applies_to):
        return True
    return extension_active(material, ruleset) and admits(item, material.extended_by.applies_to)


def extension_active(material: Material, ruleset: RuleSet) -> bool:
    """Whether a material's wider fit is in play: its rule is on AND the book
    that defines that rule (the extension's ``source``) is in play, so ticking
    the rule without the book changes nothing."""
    ext = material.extended_by
    return (ext is not None and bool(getattr(ruleset, ext.rule))
            and content_available(ext, ruleset))


def enabled(material: Material, ruleset: RuleSet) -> bool:
    return content_available(material, ruleset) and (
        material.rule is None or bool(getattr(ruleset, material.rule)))


def available_materials(item, ruleset: RuleSet, data) -> list[Material]:
    return [m for m in data.materials.values()
            if enabled(m, ruleset) and fits(item, m, ruleset)]


def dominant(ruleset: RuleSet, data) -> str:
    """The setting's dominant material: steel unless the weaker-materials rule
    is on and the chosen material is itself enabled (its book in play)."""
    if not ruleset.weaker_materials or ruleset.dominant_material == "steel":
        return "steel"
    mat = data.materials.get(ruleset.dominant_material)
    return ruleset.dominant_material if mat is not None and enabled(mat, ruleset) else "steel"


def default_material(item, ruleset: RuleSet, data) -> str | None:
    d = dominant(ruleset, data)
    if d == "steel":
        return None
    return d if any(m.id == d for m in available_materials(item, ruleset, data)) else None


def _frac(x) -> Fraction:
    return Fraction(str(x))


def price_factor(material_id: str | None, ruleset: RuleSet, data) -> Fraction:
    """Cost multiplier against the catalog (steel) price."""
    row = data.material_price_table[dominant(ruleset, data)]
    mat = data.materials.get(material_id) if material_id else None
    if mat is not None and mat.price.kind == "steel_multiplier":
        return _frac(row["steel"]) * _frac(mat.price.multiplier)
    return _frac(row[material_id or "steel"])
