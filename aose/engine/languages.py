"""Languages subsystem — pure / cycle-free.

Imports only models (no engine, no web).  Native languages come from the race;
the alignment tongue is auto-determined by alignment (none under the optional
rule *No alignment languages*, PB p23); additional languages are
INT-gated player picks.  All ids are lowercase; the ``names`` registry maps
them to proper display names.
"""
from __future__ import annotations

from aose.models import Ability


class LanguageError(ValueError):
    """Raised when a language selection is invalid."""


def display_name(lang_id: str, lang_data) -> str:
    """Proper display name for a language id. Registry first; otherwise a
    readable fallback (underscores -> spaces, first letter capitalised) so any
    data-discovered language still renders with a proper name."""
    registered = lang_data.names.get(lang_id)
    if registered:
        return registered
    return lang_id.replace("_", " ").capitalize()


def additional_language_count(int_score: int) -> int:
    """Number of additional languages granted by *final* INT (OSE table)."""
    if int_score >= 18:
        return 3
    if int_score >= 16:
        return 2
    if int_score >= 13:
        return 1
    return 0


def broken_speech(int_score: int, profile=None) -> bool:
    """Whether ``int_score`` speaks in broken sentences: at or below the
    profile's ``broken_speech_at`` (OSE: INT 3), never when it is ``None``.
    A display note; it grants no languages. ``profile`` defaults to OSE's."""
    if profile is None:
        from aose.models.game import GameProfile
        profile = GameProfile()
    at = profile.broken_speech_at
    return at is not None and int_score <= at


def granted_languages(spec, data) -> list[str]:
    """Special languages a character's race/class *features* grant — order-stable,
    deduped case-insensitively. Read from ``feature.mechanical['languages']``.
    Race features always count; class features are gated by ``gained_at_level``."""
    out: list[str] = []
    seen: set[str] = set()

    def _add(ids):
        for lang_id in ids or []:
            key = lang_id.casefold()
            if key not in seen:
                seen.add(key)
                out.append(lang_id)

    race = data.races.get(spec.race_id)
    if race is not None:
        for feat in race.features:
            if feat.mechanical:
                _add(feat.mechanical.get("languages"))
    for entry in spec.classes:
        cls = data.classes.get(entry.class_id)
        if cls is None:
            continue
        for feat in cls.features:
            if feat.gained_at_level <= entry.level and feat.mechanical:
                _add(feat.mechanical.get("languages"))
    return out


def native_languages(race) -> list[str]:
    """The character's racial native tongues (already includes Common)."""
    return list(race.languages)


def alignment_language(alignment: str, lang_data) -> str:
    """The tongue for an alignment id (law / neutral / chaos)."""
    return lang_data.alignment[alignment]


def tongue_alignment(alignment: str | None, ruleset) -> str | None:
    """The alignment whose tongue the character speaks: ``None`` when the
    ruleset drops alignment languages (PB p23), else the alignment itself.
    Pass the result as ``alignment`` to ``known_languages`` /
    ``validate_languages``."""
    return None if ruleset.no_alignment_languages else alignment


def available_additional(lang_data, already_known: set[str], barred=()) -> list[str]:
    """The additional list minus any language already known or ``barred``
    (``Race.barred_languages``), compared case-insensitively.  Order-stable,
    no duplicates."""
    known = {k.casefold() for k in already_known} | {b.casefold() for b in barred}
    out: list[str] = []
    seen: set[str] = set()
    for lang in lang_data.additional:
        key = lang.casefold()
        if key in known or key in seen:
            continue
        seen.add(key)
        out.append(lang)
    return out


def known_languages(chosen, race, alignment, lang_data, granted=()) -> list[str]:
    """Native + alignment tongue + granted (class/race feature) + chosen
    additional, order-stable + deduped (case-insensitive). ``alignment`` of
    ``None`` means no alignment tongue (see ``tongue_alignment``)."""
    ordered = list(native_languages(race))
    if alignment is not None:
        ordered.append(alignment_language(alignment, lang_data))
    ordered.extend(granted)
    ordered.extend(chosen)
    out: list[str] = []
    seen: set[str] = set()
    for lang in ordered:
        key = lang.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(lang)
    return out


def validate_languages(chosen, race, alignment, final_int, lang_data) -> None:
    """Raise ``LanguageError`` unless the chosen additional languages are valid:

    * at most ``additional_language_count(final_int)`` of them,
    * no case-insensitive duplicates within the choices,
    * none is barred to the race (``Race.barred_languages``),
    * each is in ``available_additional`` (i.e. in the data list AND not already
      native or the alignment tongue).
    """
    limit = additional_language_count(final_int)
    if len(chosen) > limit:
        raise LanguageError(
            f"At most {limit} additional language(s) at INT {final_int}; "
            f"got {len(chosen)}."
        )

    seen: set[str] = set()
    for lang in chosen:
        key = lang.casefold()
        if key in seen:
            raise LanguageError(f"Duplicate language: {lang!r}")
        seen.add(key)

    barred = {b.casefold() for b in race.barred_languages}
    for lang in chosen:
        if lang.casefold() in barred:
            raise LanguageError(
                f"{race.name} can't learn {display_name(lang, lang_data)}.")

    already = set(native_languages(race))
    if alignment is not None:
        already.add(alignment_language(alignment, lang_data))
    allowed = {a.casefold() for a in available_additional(lang_data, already)}
    for lang in chosen:
        if lang.casefold() not in allowed:
            raise LanguageError(f"{lang!r} is not a selectable additional language.")


def literacy(spec, data) -> str:
    """Literacy state, ``"illiterate"``, ``"basic"`` or ``"literate"``, from the
    profile's INT bands (OSE: illiterate to 5, basic 6-8, literate from 9). A
    class feature may force illiteracy below a level via
    ``mechanical['illiterate_below_level']`` (barbarian: illiterate at level 1)."""
    tier = data.game.literacy_at(spec.abilities[Ability.INT])

    for entry in spec.classes:
        cls = data.classes.get(entry.class_id)
        if cls is None:
            continue
        for feat in cls.features:
            if not feat.mechanical:
                continue
            floor = feat.mechanical.get("illiterate_below_level")
            if floor is not None and entry.level < floor:
                return "illiterate"
    return tier
