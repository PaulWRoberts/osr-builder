"""Hireable characters: checking a for-hire character out into an employer
and back in again (spec 2026-12-11-hireable-characters).

The working copy of a hired retainer lives in its employer's ``retainers``
(so every retainer route works on it unchanged); the character's own record
is locked by ``employment`` until dismissal writes the working copy back. A
campaign offer goes back to the referee's Retainers for hire; anything else
goes back to the roster it came from. A retainer hired before this existed
has no record: dismissing it makes one (or, for a campaign hire whose row is
still there, gives it back to the referee).
"""
from __future__ import annotations

from aose.characters.storage import (
    CharacterStorage, list_character_ids, load_character, new_character_id,
    release_character, save_character, stored_employment,
)
from aose.engine import retainer_pay
from aose.engine import retainers as engine
from aose.models import CharacterSpec

ROSTER = "roster"
REFEREE = "referee"


def _pool(database, data):
    if database is None:
        return None
    from aose.campaigns.retainer_pool import RetainerPoolService
    return RetainerPoolService(database, data)


def check_out(employer_id: str, employer: CharacterSpec, record_id: str,
              storage: CharacterStorage, data, *, terms: dict | None = None):
    """Hire the for-hire character ``record_id`` from the owner's own roster
    into ``employer`` and lock its record. Returns the retainer, or raises
    ``ValueError`` with the reason it may not be hired. The caller saves the
    employer."""
    if record_id == employer_id:
        raise ValueError("A character can't hire themselves.")
    npc = load_character(record_id, storage)
    reason = engine.hire_refusal(employer, npc, data)
    if reason:
        raise ValueError(reason)
    retainer = engine.check_out(npc, employer, employer_id, data, character_id=record_id)
    if terms:
        retainer = retainer_pay.with_terms(retainer, terms)
    save_character(record_id, npc, storage, release=True)
    employer.retainers.append(retainer)
    return retainer


def game_refusal(employer: CharacterSpec, record_id: str, storage: CharacterStorage,
                 data) -> str | None:
    """Why the for-hire character ``record_id`` can't be hired by ``employer``
    when it belongs to another game (A91), or None (no such record, not for
    hire, or the same game: the caller's other checks apply)."""
    try:
        npc = load_character(record_id, storage)
    except (FileNotFoundError, ValueError):
        return None
    if not npc.for_hire or npc.ruleset.game == employer.ruleset.game:
        return None
    return engine.hire_refusal(employer, npc, data)


def dismiss(employer_id: str, employer: CharacterSpec, retainer_id: str,
            storage: CharacterStorage, data, *, database=None) -> str | None:
    """Send a retainer home and take it off ``employer`` (the caller saves
    the employer). Returns where it went (``ROSTER`` or ``REFEREE``), or None
    when ``employer`` has no such retainer."""
    retainer = next((r for r in employer.retainers if r.id == retainer_id), None)
    if retainer is None:
        return None
    home = engine.home_spec(retainer)
    pool = _pool(database, data)
    where = None
    if retainer.character_id is not None:
        employment = stored_employment(retainer.character_id, storage)
        if employment and employment.get("offer_id") and pool is not None:
            with database.transaction() as conn:
                if pool.return_offer(conn, employer_id, retainer, home):
                    where = REFEREE
        if where is None and release_character(
                retainer.character_id, home, employer_id=employer_id,
                retainer_id=retainer.id, characters_dir=storage):
            where = ROSTER
    elif pool is not None:
        with database.transaction() as conn:
            if pool.legacy_return(conn, employer_id, retainer, home):
                where = REFEREE
    if where is None:
        save_character(new_character_id(), home, storage)
        where = ROSTER
    employer.retainers = [r for r in employer.retainers if r.id != retainer_id]
    return where


def dismiss_all(employer_id: str, employer: CharacterSpec, storage: CharacterStorage,
                data, *, database=None) -> None:
    """Send every retainer home (the employer is about to be deleted)."""
    for retainer in list(employer.retainers):
        dismiss(employer_id, employer, retainer.id, storage, data, database=database)


def strip_links(spec: CharacterSpec) -> CharacterSpec:
    """An imported character claims no employment and no retainer records:
    its retainers become unlinked (they get a record when dismissed)."""
    spec.employment = None
    spec.hire_campaign_id = None
    for retainer in spec.retainers:
        retainer.character_id = None
        retainer.home_ruleset = None
    return spec


def roster_candidates(employer_id: str, employer: CharacterSpec, storage: CharacterStorage,
                      data, *, exclude: set[str] = frozenset(),
                      campaign_id: str | None = None, players_hire_own: bool = True) -> list[dict]:
    """The owner's for-hire characters of the employer's own game (A91) this
    employer could look at, each with the reason it can't be hired now
    (``refusal``, None when it can) and whether it is a monster (an offer's
    terms are read by kind). In a campaign, only when the campaign lets
    players hire their own, or the character was rolled for that campaign."""
    from aose.campaigns.retainer_pool import descriptor
    out = []
    for cid in list_character_ids(storage):
        if cid == employer_id or cid in exclude:
            continue
        try:
            npc = load_character(cid, storage)
        except Exception:
            continue
        if not npc.for_hire or npc.ruleset.game != employer.ruleset.game:
            continue                      # another game's character is never offered (A91)
        if campaign_id is not None and not players_hire_own \
                and npc.hire_campaign_id != campaign_id:
            continue
        out.append({
            "id": cid, "name": npc.name, "descriptor": descriptor(npc, data),
            "alignment": npc.alignment, "source": ROSTER, "monster": npc.monster is not None,
            "refusal": engine.hire_refusal(employer, npc, data),
        })
    out.sort(key=lambda c: (c["refusal"] is not None, c["name"].casefold(), c["id"]))
    return out
