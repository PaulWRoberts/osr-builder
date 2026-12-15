"""A retainer's spells, mental powers and innate abilities are managed on their
own sheet: the PC's spell/power/innate/spell-source routes have retainer twins
under /character/{id}/retainer/{rid}/… that act on the retainer's embedded spec.
An arcane caster under the Advanced spell-book rules may also fill an empty
book up to their beginning-spell count (a hired retainer has no wizard step)."""

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.loader import GameData
from aose.engine import spells as spell_engine
from aose.models import CharacterSpec, ClassEntry, CoinStack, Retainer, RuleSet, SpellSlot
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
ABIL = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 13}


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


@pytest.fixture
def client(tmp_path):
    examples = tmp_path / "examples"
    examples.mkdir()
    app = create_app(
        data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
        drafts_dir=tmp_path / "drafts", examples_dir=examples,
        settings_path=tmp_path / "settings.json",
    )
    c = TestClient(app, follow_redirects=False)
    c._dir = tmp_path / "characters"
    return c


def _npc(class_id="magic_user", race_id="human", level=1, ruleset=None, **kw) -> CharacterSpec:
    return CharacterSpec(
        name="Mira", abilities=dict(ABIL), race_id=race_id, alignment="neutral",
        classes=[ClassEntry(class_id=class_id, level=level, hp_rolls=[4] * level, **kw)],
        ruleset=ruleset or RuleSet(),
    )


def _pc(retainer_spec: CharacterSpec, ruleset=None) -> CharacterSpec:
    return CharacterSpec(
        name="Finn", abilities=dict(ABIL), race_id="human", alignment="neutral",
        classes=[ClassEntry(class_id="fighter", level=3, hp_rolls=[8, 5, 5])],
        coins=[CoinStack(denom="gp", count=0)],
        ruleset=ruleset or RuleSet(),
        retainers=[Retainer(id="r1", spec=retainer_spec, loyalty=7)],
    )


def _ret(client, cid="finn"):
    return load_character(cid, client._dir).retainers[0].spec


# ── engine: Advanced spell books' starting allowance ──────────────────────

def test_advanced_empty_book_may_learn_up_to_its_beginning_spells(data):
    rs = RuleSet(advanced_spell_books=True)
    cls = data.classes["magic_user"]
    entry = ClassEntry(class_id="magic_user", level=1)
    # INT 10 → 3 beginning spells (OSE Advanced p112)
    assert spell_engine.starting_spells_left(entry, cls, data, rs, 10) == 3
    for sid in ("magic_user_sleep", "magic_user_light", "magic_user_charm_person"):
        entry = spell_engine.learn(entry, cls, data, rs, sid, int_score=10)
    assert spell_engine.starting_spells_left(entry, cls, data, rs, 10) == 0
    with pytest.raises(spell_engine.SpellError):
        spell_engine.learn(entry, cls, data, rs, "magic_user_magic_missile", int_score=10)


def test_advanced_learn_without_int_still_refuses(data):
    rs = RuleSet(advanced_spell_books=True)
    entry = ClassEntry(class_id="magic_user", level=1)
    with pytest.raises(spell_engine.SpellError):
        spell_engine.learn(entry, data.classes["magic_user"], data, rs, "magic_user_sleep")


def test_advanced_spells_view_offers_starting_picks_then_none(data):
    rs = RuleSet(advanced_spell_books=True)
    block = build_sheet(_npc(ruleset=rs), data).spells[0]
    assert block.starting_left == 3
    assert any(s.id == "magic_user_sleep" for s in block.learnable)
    full = _npc(ruleset=rs, spellbook=["magic_user_sleep", "magic_user_light",
                                       "magic_user_charm_person"])
    block = build_sheet(full, data).spells[0]
    assert block.starting_left == 0 and block.learnable == []


# ── retainer spell routes ─────────────────────────────────────────────────

def test_retainer_learns_memorises_casts_and_restores(client):
    save_character("finn", _pc(_npc()), client._dir)
    base = "/character/finn/retainer/r1/spells"
    r = client.post(f"{base}/learn", data={"class_id": "magic_user", "spell_id": "magic_user_sleep"})
    assert r.status_code == 303 and r.headers["location"] == "/character/finn"
    assert _ret(client).classes[0].spellbook == ["magic_user_sleep"]
    assert load_character("finn", client._dir).classes[0].spellbook == []   # the PC is untouched

    assert client.post(f"{base}/assign", data={"class_id": "magic_user", "level": 1,
                                               "spell_id": "magic_user_sleep"}).status_code == 303
    assert client.post(f"{base}/cast", data={"class_id": "magic_user", "slot_index": 0}).status_code == 303
    assert _ret(client).classes[0].slots[0].spent is True
    assert client.post(f"{base}/restore", data={"class_id": "magic_user", "slot_index": 0}).status_code == 303
    assert _ret(client).classes[0].slots[0].spent is False
    assert client.post(f"{base}/clear", data={"class_id": "magic_user", "slot_index": 0}).status_code == 303
    assert _ret(client).classes[0].slots == []
    assert client.post(f"{base}/forget", data={"class_id": "magic_user",
                                               "spell_id": "magic_user_sleep"}).status_code == 303
    assert _ret(client).classes[0].spellbook == []


def test_retainer_under_advanced_rules_picks_starting_spells(client):
    rs = RuleSet(advanced_spell_books=True)
    save_character("finn", _pc(_npc(ruleset=rs), ruleset=rs), client._dir)
    url = "/character/finn/retainer/r1/spells/learn"
    for sid in ("magic_user_sleep", "magic_user_light", "magic_user_charm_person"):
        assert client.post(url, data={"class_id": "magic_user", "spell_id": sid}).status_code == 303
    assert client.post(url, data={"class_id": "magic_user",
                                  "spell_id": "magic_user_magic_missile"}).status_code == 400
    assert len(_ret(client).classes[0].spellbook) == 3


def test_unknown_retainer_is_404(client):
    save_character("finn", _pc(_npc()), client._dir)
    r = client.post("/character/finn/retainer/nope/spells/learn",
                    data={"class_id": "magic_user", "spell_id": "magic_user_sleep"})
    assert r.status_code == 404


def test_retainer_mental_powers(client):
    save_character("finn", _pc(_npc(class_id="kineticist")), client._dir)
    base = "/character/finn/retainer/r1/powers"
    assert client.post(f"{base}/learn", data={"class_id": "kineticist",
                                              "power_id": "accelerated_motion"}).status_code == 303
    assert _ret(client).classes[0].spellbook == ["accelerated_motion"]
    assert client.post(f"{base}/spend", data={"class_id": "kineticist"}).status_code == 303
    assert _ret(client).classes[0].powers_used == 1
    assert client.post(f"{base}/reset", data={"class_id": "kineticist"}).status_code == 303
    assert _ret(client).classes[0].powers_used == 0


def test_retainer_innate_ability(client, data):
    rs = RuleSet(demihumans="race_and_class")
    npc = _npc(class_id="fighter", race_id="dragonborn", ruleset=rs)
    save_character("finn", _pc(npc, ruleset=rs), client._dir)
    base = "/character/finn/retainer/r1/innate"
    assert client.post(f"{base}/spend", data={"ability_id": "breath_weapon"}).status_code == 303
    assert _ret(client).innate_uses == {"breath_weapon": 1}
    assert client.post(f"{base}/restore", data={"ability_id": "breath_weapon"}).status_code == 303
    assert _ret(client).innate_uses == {}


def test_pc_rest_refreshes_retainer_spells_and_powers(client):
    npc = _npc(spellbook=["magic_user_sleep"],
               slots=[SpellSlot(level=1, spell_id="magic_user_sleep", spent=True)])
    save_character("finn", _pc(npc), client._dir)
    assert client.post("/character/finn/rest/night", data={"mode": "restore"}).status_code == 303
    assert _ret(client).classes[0].slots[0].spent is False


# ── a retainer's spell book / scroll actions act on the retainer ───────────

def test_retainer_spell_source_routes_use_the_retainer(client, data):
    from aose.engine import spell_sources as sse
    npc = _npc(spellbook=["magic_user_read_magic"],
               slots=[SpellSlot(level=1, spell_id="magic_user_read_magic")])
    npc.spell_sources = sse.add_spell_source(
        [], "scroll", "arcane", ["magic_user_sleep", "magic_user_light"], data)
    save_character("finn", _pc(npc), client._dir)
    sid = _ret(client).spell_sources[0].instance_id
    base = "/character/finn/retainer/r1/spell-sources"
    # an arcane scroll must be deciphered (spending their Read Magic) before casting
    assert client.post(f"{base}/read", data={"instance_id": sid}).status_code == 303
    assert _ret(client).classes[0].slots[0].spent is True
    r = client.post(f"{base}/cast", data={"instance_id": sid, "spell_id": "magic_user_sleep"})
    assert r.status_code == 303
    assert [e.spell_id for e in _ret(client).spell_sources[0].entries] == ["magic_user_light"]
    assert client.post(f"{base}/remove", data={"instance_id": sid}).status_code == 303
    assert _ret(client).spell_sources == []


# ── the retainer's trimmed sheet carries what the Grimoire leaf reads ──────

def test_retainer_card_sheet_has_spell_blocks(data):
    sheet = build_sheet(_pc(_npc(spellbook=["magic_user_sleep"])), data)
    rs = sheet.companions.retainers[0].sheet
    assert rs["spells"] and rs["spell_lists"]
    assert "mental_powers" in rs and "innate_abilities" in rs


# ── hire: random starting spells, no dice in the tray ─────────────────────

def _hire(data, class_id, level=1, ruleset=None, seed=1):
    import random
    from aose.engine import retainers as retainers_engine
    hirer = _pc(_npc(), ruleset=ruleset)
    return retainers_engine.generate_retainer(
        name="Mira", class_ids=[class_id], level=level, race_id="human",
        alignment="neutral", hiring_spec=hirer, data=data, rng=random.Random(seed))


def test_hired_magic_user_has_random_starting_spells(data):
    rs = RuleSet(advanced_spell_books=False)
    books = {tuple(_hire(data, "magic_user", ruleset=rs, seed=s).spec.classes[0].spellbook)
             for s in range(8)}
    assert all(len(b) == 1 for b in books)          # standard: one L1 slot, one spell
    assert len(books) > 1                           # drawn at random
    for book in books:
        assert data.spells[book[0]].level == 1


def test_hired_magic_user_book_fills_each_slot_level(data):
    entry = _hire(data, "magic_user", level=5, ruleset=RuleSet()).spec.classes[0]
    slots = spell_engine.memorizable_slots(entry, data.classes["magic_user"])
    levels = [data.spells[s].level for s in entry.spellbook]
    assert {lv: levels.count(lv) for lv in set(levels)} == slots
    assert len(set(entry.spellbook)) == len(entry.spellbook)


def test_hired_advanced_magic_user_gets_int_beginning_spells(data):
    rs = RuleSet(advanced_spell_books=True)
    ret = _hire(data, "magic_user", ruleset=rs)
    book = ret.spec.classes[0].spellbook
    assert len(book) == spell_engine.beginning_spells_for_int(ret.spec.abilities["INT"])
    assert build_sheet(ret.spec, data).spells[0].starting_left == 0


def test_hired_kineticist_knows_its_powers_and_cleric_is_unchanged(data):
    entry = _hire(data, "kineticist", ruleset=RuleSet(content_sources=["carcass_crawler_1"])).spec.classes[0]
    cap = spell_engine.powers_known_cap(entry, data.classes["kineticist"])
    assert cap > 0 and len(entry.spellbook) == cap
    assert _hire(data, "cleric").spec.classes[0].spellbook == []


def test_hiring_puts_no_dice_in_the_tray(data):
    from aose.engine import dice
    with dice.tray() as rolled:
        _hire(data, "magic_user", level=3)
        dice.roll("1d6")                         # an ordinary roll still lands
    assert len(rolled) == 1


def test_promoted_normal_human_rolls_spells_silently(data):
    from aose.engine import dice, retainers as retainers_engine
    import random
    ret = retainers_engine.generate_monster_retainer(
        name="Mira", monster_id="normal_human", alignment="neutral",
        hiring_spec=_pc(_npc()), data=data, rng=random.Random(1))
    with dice.tray() as rolled:
        retainers_engine.promote_to_class(ret, "magic_user", data)
    assert rolled == []
    assert len(ret.spec.classes[0].spellbook) == 1
