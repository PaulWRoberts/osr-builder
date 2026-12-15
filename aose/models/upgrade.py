"""Translate stored pre-2026 shapes into the current ones.

One shared converter for every place an old shape is stored (hosted SQLite
characters, receipts, campaign policies, drafts, settings, imports). Pure and
idempotent: an already-current dict passes through unchanged, and the input is
never mutated.

- ``ascending_ac`` (bool) -> ``ac_system``: true ``"ascending"``, false
  ``"descending_thac0"`` (today's behaviour).
- ``separate_race_class`` (bool) -> ``demihumans``: true ``"race_and_class"``,
  false ``"demihuman_classes"``.
- ``strict_mode`` is dropped: Strict Mode is a campaign-wide setting (the
  ``campaigns.strict_mode`` column), never stored on a ruleset. The hosted
  migration reads a campaign policy's value before converting it.
- ``disabled_content`` (opt-out ``"{source}:{category}"`` keys) becomes
  ``content_sources`` (opt-in source ids, 2026-12-08): every supplement known
  then is on unless its ``classes`` content was switched off. A book's content
  is now one switch, and its classes are what a character's identity rests on
  (campaign grandfathering protected exactly those keys), so the classes key
  decides. Keys of the two retired core sources are ignored.
- Any string equal to a retired core source id becomes ``"ose_core"``.
- Not here: Weapon proficiency's split into three rules (2026-12-08) is read
  by ``RuleSet``'s own before-validator, so local character files get it too.
- A spec also records ``race_method`` from the old bool (before translating)
  and its retainers' specs are upgraded the same way.
- A spec whose only class is the retired ``normal_human`` class becomes a
  monster NPC (2026-12-08; RB p97, the normal human is a monster stat block):
  ``classes: []`` and ``monster: {monster_id: "normal_human", hp_roll, xp}``
  from that entry's first HP roll and its XP; a pending level-up for it goes.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

CORE_SOURCE_ID = "ose_core"
OLD_CORE_SOURCE_IDS = ("ose_classic_fantasy", "ose_advanced_fantasy")
# Every non-core source when content went opt-in: under the old opt-out shape
# each was on unless disabled.
LEGACY_SUPPLEMENT_IDS = (
    "ose_demonic_grimoire", "carcass_crawler_1", "carcass_crawler_2",
    "carcass_crawler_3", "carcass_crawler_4", "carcass_crawler_5",
)


def _rename_sources(value: Any) -> Any:
    if isinstance(value, str):
        return CORE_SOURCE_ID if value in OLD_CORE_SOURCE_IDS else value
    if isinstance(value, list):
        return [_rename_sources(v) for v in value]
    if isinstance(value, dict):
        return {k: _rename_sources(v) for k, v in value.items()}
    return value


def upgrade_ruleset_dict(d: dict) -> dict:
    """A RuleSet dict in the current shape. Unknown keys are left alone."""
    out = deepcopy(d)
    if "ascending_ac" in out:
        asc = out.pop("ascending_ac")
        out.setdefault("ac_system", "ascending" if asc else "descending_thac0")
    if "separate_race_class" in out:
        separate = out.pop("separate_race_class")
        out.setdefault("demihumans", "race_and_class" if separate else "demihuman_classes")
    out.pop("strict_mode", None)
    if "disabled_content" in out:
        disabled = out.pop("disabled_content")
        off = {key.split(":", 1)[0] for key in disabled or []
               if isinstance(key, str) and key.endswith(":classes")}
        out.setdefault("content_sources", [s for s in LEGACY_SUPPLEMENT_IDS if s not in off])
    return out


RETIRED_NORMAL_HUMAN_CLASS = "normal_human"


def _normal_human_to_monster(spec: dict) -> None:
    """In place: a lone retired ``normal_human`` class entry -> ``monster``."""
    classes = spec.get("classes")
    if not (isinstance(classes, list) and len(classes) == 1 and isinstance(classes[0], dict)
            and classes[0].get("class_id") == RETIRED_NORMAL_HUMAN_CLASS):
        return
    entry = classes[0]
    rolls = entry.get("hp_rolls") or [1]
    spec["classes"] = []
    spec["monster"] = {"monster_id": "normal_human",
                       "hp_roll": max(1, int(rolls[0])),
                       "xp": max(0, int(entry.get("xp") or 0))}
    for key in ("pending_level_up", "pending_level_up_dice"):
        if isinstance(spec.get(key), dict):
            spec[key].pop(RETIRED_NORMAL_HUMAN_CLASS, None)


def upgrade_spec_dict(d: dict) -> dict:
    """A CharacterSpec dict in the current shape, retainers included."""
    out = _rename_sources(deepcopy(d))
    _normal_human_to_monster(out)
    ruleset = out.get("ruleset")
    if isinstance(ruleset, dict):
        if "separate_race_class" in ruleset and not out.get("race_method"):
            out["race_method"] = ("race_and_class" if ruleset["separate_race_class"]
                                  else "demihuman_class")
        out["ruleset"] = upgrade_ruleset_dict(ruleset)
    retainers = out.get("retainers")
    if isinstance(retainers, list):
        out["retainers"] = [
            dict(r, spec=upgrade_spec_dict(r["spec"]))
            if isinstance(r, dict) and isinstance(r.get("spec"), dict) else r
            for r in retainers
        ]
    return out
