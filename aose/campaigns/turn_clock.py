"""The referee's dungeon turn clock (hosted campaigns): one per campaign,
counting 10-minute turns, burning down light sources, tracking the party's rest
and effect timers, and rolling wandering monster checks. Referee only.

The clock itself is ``aose.engine.turn_clock`` (a plain dict); this service
keeps it in table ``turn_clocks`` with a log of its events (newest first, the
last ``LOG_MAX``). A GET never writes: a campaign without a row reads a fresh
clock at revision 0, and the first change inserts it. Every change takes the
page's ``revision`` and answers 409 on a stale one, so a double-clicked
"+1 turn" moves the clock once.

Wandering monster checks are secret: they go to the clock's log, the referee's
dice tray and the campaign's dice log for the referee alone.

Moving the clock on also runs down the timed active effects (spells,
conditions, custom buffs; ``aose.engine.effects.advance``) of every
character in the campaign and their retainers, by the turns actually spent.

Hooks for other referee tools: :meth:`TurnClockService.add_timer` (a spell's
duration, as turns or dice, see ``turn_clock.duration_turns``), and
``settings.wandering_table``, the id of the table a check that finds an
encounter points the referee to.
"""
from __future__ import annotations

import json
import time

from aose.campaigns.awards import _json, _text
from aose.campaigns.repository import ensure_schema, read_snapshot
from aose.campaigns.service import CampaignError, require_active, require_campaign
from aose.data.games import load_pinned
from aose.engine import dice
from aose.engine import effects as effect_rules
from aose.engine import encounters as encounter_rules
from aose.engine import turn_clock as rules

LOG_MAX = 60
NAME_MAX = 80
MAX_LIGHTS = 40
MAX_TIMERS = 40
MAX_TURNS = 1000
TABLE_MAX = 120
CHECK_LABEL = "Wandering monster check"


class TurnClockService:
    def __init__(self, database, data):
        self.database = database
        self.data = data
        ensure_schema(database)

    @property
    def profile(self):
        return self.data.game.turn_clock

    # ── reading ────────────────────────────────────────────────────────────

    @staticmethod
    def _referee(conn, campaign_id, uid):
        return require_active(require_campaign(conn, campaign_id, uid, referee=True))

    def _load(self, conn, campaign_id):
        """``(state, log, revision)``: the stored clock, or a fresh one at
        revision 0."""
        row = conn.execute("SELECT state,log,revision FROM turn_clocks WHERE campaign_id=?",
                           (campaign_id,)).fetchone()
        if row is None:
            return rules.new_state(self.profile), [], 0
        return json.loads(row["state"]), json.loads(row["log"]), row["revision"]

    def view(self, state, log, revision) -> dict:
        settings = state["settings"]
        return {"turn": state["turn"], "elapsed": rules.elapsed(state["turn"]),
                "since_rest": state["since_rest"], "rest": rules.rest_status(state),
                "rest_penalty": self.profile.rest_penalty,
                "since_check": state["since_check"], "checks_due": state["checks_due"],
                "turns_to_check": settings["check_every"] - state["since_check"],
                "settings": settings, "lights": state["lights"], "timers": state["timers"],
                "light_kinds": [k.model_dump() for k in self.profile.lights],
                "log": log, "revision": revision, "max_advance": rules.MAX_ADVANCE}

    def get(self, campaign_id, uid) -> dict:
        with read_snapshot(self.database) as conn:
            self._referee(conn, campaign_id, uid)
            return self.view(*self._load(conn, campaign_id))

    # ── writing ────────────────────────────────────────────────────────────

    def _change(self, campaign_id, uid, revision, change, then=None):
        """Run ``change(state) -> (state, log lines)`` on the clock at
        ``revision`` (``None``: whatever is stored) and save it. ``then(conn,
        state) -> log lines`` runs in the same transaction after the change."""
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            state, log, current = self._load(conn, campaign_id)
            if revision is not None and _revision(revision) != current:
                raise CampaignError(409, "The clock has moved on since you opened it; reload the page.")
            state, lines = change(state)
            if then is not None:
                lines = [*lines, *then(conn, state)]
            now = int(time.time())
            log = [*({"at": now, "turn": state["turn"], "text": line[:500]} for line in reversed(lines)),
                   *log][:LOG_MAX]
            if current == 0:
                conn.execute("INSERT INTO turn_clocks(campaign_id,state,log,revision,updated_at) "
                             "VALUES (?,?,?,1,?)", (campaign_id, _json(state), _json(log), now))
            else:
                conn.execute("UPDATE turn_clocks SET state=?,log=?,revision=revision+1,updated_at=? "
                             "WHERE campaign_id=?", (_json(state), _json(log), now, campaign_id))
            return state

    def _record(self, campaign_id, uid, results):
        if not results:
            return
        from aose.campaigns.rolls import RollLogService
        rolls = RollLogService(self.database)
        for result in results:
            rolls.record_referee(campaign_id, uid, "Turn clock", "referee", result)

    def _check(self, settings, results):
        """Roll one wandering monster check in the tray; true on an encounter."""
        with dice.labelled(f"Turn clock: {CHECK_LABEL}"):
            result = rules.wandering_roll(settings["check_chance"], settings["check_die"])
        results.append({"label": f"Turn clock: {CHECK_LABEL}", **result})
        return result["encounter"]

    def advance(self, campaign_id, uid, *, turns, rest=False, revision=None) -> dict:
        """Move the clock on ``turns`` turns, exploring or resting. With
        automatic checks, each due check is rolled on its turn and an
        encounter stops the clock there. Returns ``{"encounter", "unspent"}``."""
        turns = _whole(turns, "Turns", 1, rules.MAX_ADVANCE)
        results: list[dict] = []
        outcome = {"encounter": False, "unspent": 0}

        def change(state):
            settings = state["settings"]
            roll = (lambda: self._check(settings, results)) if settings["auto_check"] else None
            state, events, unspent = rules.advance(state, turns, resting=bool(rest), roll_check=roll)
            done = turns - unspent
            what = "rest" if rest else "explore"
            lines = [f"{what.capitalize()} {done} {'turn' if done == 1 else 'turns'} "
                     f"(to turn {state['turn']}, {rules.elapsed(state['turn'])})", *events]
            if unspent:
                outcome.update(encounter=True, unspent=unspent)
                lines.append(f"Stopped for the encounter: {unspent} of {turns} turns not spent")
                dice.notice(f"Wandering monster! The clock stopped at turn {state['turn']}.")
            return state, lines

        def effects(conn, _state):
            return self._run_effects(conn, campaign_id, (turns - outcome["unspent"])
                                     * effect_rules.ROUNDS["turns"])

        self._change(campaign_id, uid, revision, change, then=effects)
        self._record(campaign_id, uid, results)
        return outcome

    def _run_effects(self, conn, campaign_id, rounds) -> list[str]:
        """Game time passes for the campaign's characters too: the timed
        active effects (``aose.engine.effects``) of every character in the
        campaign and of their retainers run down ``rounds``, and those that
        run out end. Returns the log lines naming what ended."""
        if rounds <= 0:
            return []
        rows = conn.execute(
            """SELECT c.id,c.spec,c.revision FROM assignments a
               JOIN characters c ON c.id=a.character_id WHERE a.campaign_id=?""",
            (campaign_id,)).fetchall()
        lines = []
        for row in rows:
            spec = load_pinned(row["spec"], self.data)
            people = [spec, *(r.spec for r in spec.retainers)]
            if not any(e.rounds_left is not None for who in people for e in who.active_effects):
                continue
            before = spec.model_dump(mode="json")
            for who in people:
                ended = effect_rules.advance(who, rounds)
                if ended:
                    lines.append(f"{who.name}: {', '.join(ended)} ended")
            if spec.model_dump(mode="json") != before:
                conn.execute("UPDATE characters SET spec=?,revision=revision+1 WHERE id=? AND revision=?",
                             (spec.model_dump_json(), row["id"], row["revision"]))
        return lines

    def check(self, campaign_id, uid, *, revision=None) -> bool:
        """Roll one due wandering monster check (or one unprompted, when
        none is due). True on an encounter."""
        results: list[dict] = []
        found = {"encounter": False}

        def change(state):
            state["checks_due"] = max(0, state["checks_due"] - 1)
            found["encounter"] = self._check(state["settings"], results)
            text = f"Turn {state['turn']}: {CHECK_LABEL.lower()} — " + (
                "encounter!" if found["encounter"] else "nothing")
            if found["encounter"] and state["settings"].get("wandering_table"):
                text += f" Roll on {state['settings']['wandering_table']}."
            if found["encounter"]:
                dice.notice("Wandering monster!")
            return state, [text]

        self._change(campaign_id, uid, revision, change)
        self._record(campaign_id, uid, results)
        return found["encounter"]

    def skip_checks(self, campaign_id, uid, *, revision=None):
        """Clear the due checks without rolling them."""
        def change(state):
            skipped, state["checks_due"] = state["checks_due"], 0
            return state, [f"Turn {state['turn']}: skipped {skipped} due "
                           f"{'check' if skipped == 1 else 'checks'}"] if skipped else []
        self._change(campaign_id, uid, revision, change)

    def settings(self, campaign_id, uid, raw: dict, *, revision=None):
        """The referee's settings: rest every N turns, checks every N turns
        at x-in-6, automatic checks, and the wandering monster table."""
        values = {
            "rest_every": _whole(raw.get("rest_every"), "Rest every", 2, 24),
            "check_every": _whole(raw.get("check_every"), "Check every", 1, 24),
            "check_chance": _whole(raw.get("check_chance"), "Chance of an encounter", 0, 6),
            "auto_check": str(raw.get("auto_check") or "") in ("1", "on", "true"),
            "wandering_table": _text(raw.get("wandering_table") or "", "Wandering monster table",
                                     TABLE_MAX),
        }

        def change(state):
            state["settings"].update(values)
            state["since_check"] = min(state["since_check"], values["check_every"] - 1)
            return state, [f"Turn {state['turn']}: settings changed (rest 1 turn in "
                           f"{values['rest_every']}, check every {values['check_every']} turns at "
                           f"{values['check_chance']}-in-6{', rolled automatically' if values['auto_check'] else ''})"]
        self._change(campaign_id, uid, revision, change)

    def add_light(self, campaign_id, uid, *, kind="", name="", turns="", count=1, revision=None):
        """Light ``count`` light sources: one of the game's kinds (its name
        and burn time), or a named one burning ``turns``."""
        count = _whole(count or 1, "Number", 1, 10)
        known = {k.id: k for k in self.profile.lights}
        if kind and kind in known:
            base, burn = (name.strip() or known[kind].name), known[kind].turns
        elif kind:
            raise CampaignError(400, "Choose a light source.")
        else:
            base = _text(name, "Light source", NAME_MAX, True)
            burn = _whole(turns, "Turns it burns", 1, MAX_TURNS)
        base = base[:NAME_MAX]

        def change(state):
            if len(state["lights"]) + count > MAX_LIGHTS:
                raise CampaignError(400, f"The clock holds at most {MAX_LIGHTS} light sources.")
            names = {light["name"] for light in state["lights"]}
            added = []
            number = 1
            for _ in range(count):
                while f"{base} {number}" in names:
                    number += 1
                label = f"{base} {number}"
                names.add(label)
                state["lights"].append({"id": rules.new_id(), "name": label, "turns": burn,
                                        "left": burn, "lit": True})
                added.append(label)
            return state, [f"Turn {state['turn']}: lit {', '.join(added)} ({burn} turns)"]
        self._change(campaign_id, uid, revision, change)

    def light_action(self, campaign_id, uid, lid, action, *, revision=None):
        """``relight`` (a fresh torch or flask: back to full and lit),
        ``douse`` (out, keeping what's left), ``light`` (lit again) or
        ``remove``."""
        if action not in ("relight", "douse", "light", "remove"):
            raise CampaignError(400, "Choose relight, douse, light or remove.")

        def change(state):
            light = _find(state["lights"], lid, "light source")
            if action == "remove":
                state["lights"] = [x for x in state["lights"] if x["id"] != lid]
                text = f"removed {light['name']}"
            elif action == "relight":
                light.update(left=light["turns"], lit=True)
                text = f"{light['name']} renewed ({light['turns']} turns)"
            elif action == "douse":
                light["lit"] = False
                text = f"{light['name']} doused ({light['left']} turns left)"
            else:
                if light["left"] <= 0:
                    raise CampaignError(400, f"{light['name']} is spent: renew it instead.")
                light["lit"] = True
                text = f"{light['name']} lit ({light['left']} turns left)"
            return state, [f"Turn {state['turn']}: {text}"]
        self._change(campaign_id, uid, revision, change)

    def add_timer(self, campaign_id, uid, *, name, turns, kind="effect", source=None,
                  revision=None) -> str:
        """Start a timer of ``turns`` turns (a whole number, or dice such as
        ``1d6`` rolled now in the tray). ``kind``: ``effect`` or ``spell``;
        ``source``: who or what it came from, free text. Returns its id.

        The hook for spell durations: pass a spell's duration through
        ``turn_clock.duration_turns`` and give the result as ``turns``."""
        name = _text(name, "Timer", NAME_MAX, True)
        if kind not in ("effect", "spell"):
            raise CampaignError(400, "A timer is an effect or a spell.")
        source = _text(source or "", "Source", NAME_MAX)
        text = str(turns if turns is not None else "").strip()
        notation = None
        if text and not text.lstrip("+-").isdigit():
            try:
                notation = encounter_rules.check_amount(text)
            except encounter_rules.EncounterError as error:
                raise CampaignError(400, f"Turns: {error}") from None
            length = None
        else:
            length = _whole(text, "Turns", 1, MAX_TURNS)
        timer_id = rules.new_id()

        def change(state):
            nonlocal length
            if len(state["timers"]) >= MAX_TIMERS:
                raise CampaignError(400, f"The clock holds at most {MAX_TIMERS} timers.")
            rolled = None
            if notation is not None:      # rolled once the change can't be refused
                with dice.labelled(f"Turn clock: {name} duration"):
                    rolled = encounter_rules.throw(notation)["total"]
                length = max(1, min(MAX_TURNS, rolled))
            state["timers"].append({"id": timer_id, "name": name, "kind": kind, "left": length,
                                    "turns": length, "source": source})
            how = f" (rolled {text})" if rolled is not None else ""
            return state, [f"Turn {state['turn']}: {name} — {length} turns{how}"]
        self._change(campaign_id, uid, revision, change)
        return timer_id

    def remove_timer(self, campaign_id, uid, tid, *, revision=None):
        def change(state):
            timer = _find(state["timers"], tid, "timer")
            state["timers"] = [t for t in state["timers"] if t["id"] != tid]
            return state, [f"Turn {state['turn']}: {timer['name']} ended early"]
        self._change(campaign_id, uid, revision, change)

    def reset(self, campaign_id, uid, *, revision=None):
        """Back to turn 0 with nothing lit and no timers; settings kept."""
        def change(state):
            fresh = rules.new_state(self.profile)
            fresh["settings"] = state["settings"]
            return fresh, ["Clock reset to turn 0"]
        self._change(campaign_id, uid, revision, change)


def _find(items, item_id, what):
    for item in items:
        if item["id"] == item_id:
            return item
    raise CampaignError(409, f"That {what} is no longer on the clock; reload the page.")


def _revision(value):
    try:
        return int(str(value).strip())
    except ValueError:
        raise CampaignError(400, "The page's revision is missing; reload the page.") from None


def _whole(value, label, minimum, maximum):
    text = str(value if value is not None else "").strip()
    try:
        number = int(text.lstrip("+"))
    except ValueError:
        raise CampaignError(400, f"{label} must be a whole number.") from None
    if not minimum <= number <= maximum:
        raise CampaignError(400, f"{label} must be from {minimum} to {maximum}.")
    return number
