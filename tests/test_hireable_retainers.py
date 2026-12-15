"""Retainers as hireable characters: check out, check in
(spec 2026-12-11-hireable-characters)."""
import json
import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters import hiring
from aose.characters.storage import (
    CharacterEmployed, ForHireRule, list_character_ids, load_character, save_character,
)
from aose.data.loader import GameData
from aose.engine import retainers as engine
from aose.engine.names import random_name
from aose.models import AnimalInstance, CharacterSpec, ClassEntry, ItemInstance, RuleSet
from aose.paths import game_dir
from aose.web.app import create_app

DATA_DIR = game_dir("ose")


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


@pytest.fixture
def client(tmp_path):
    examples = tmp_path / "examples"
    examples.mkdir()
    app = create_app(data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=examples,
                     settings_path=tmp_path / "settings.json")
    c = TestClient(app, follow_redirects=False)
    c.dir = tmp_path / "characters"
    return c


def pc(name="Boss", level=3, cha=13, cls="fighter", race="human", **kw):
    return CharacterSpec(
        name=name, race_id=race, alignment="neutral",
        abilities={"STR": 12, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": cha},
        classes=[ClassEntry(class_id=cls, level=level, hp_rolls=[6] * level)], **kw)


def merc(name="Wat", level=1, **kw):
    spec = pc(name, level=level, cha=9, **kw)
    spec.for_hire = True
    return spec


# ── eligibility ────────────────────────────────────────────────────────────

def test_hire_refusals_name_the_reason(data):
    boss = pc()
    assert engine.hire_refusal(boss, merc(), data) is None
    assert "not for hire" in engine.hire_refusal(boss, pc("Plain", level=1), data)
    assert "lower-level" in engine.hire_refusal(boss, merc(level=4), data)
    multi = merc()
    multi.classes.append(ClassEntry(class_id="magic_user", hp_rolls=[4]))
    assert "single class" in engine.hire_refusal(boss, multi, data)
    horsey = merc()
    horsey.animals = [AnimalInstance(instance_id="h1", catalog_id="riding_horse")]
    assert "animals" in engine.hire_refusal(boss, horsey, data)
    hirer = pc()
    hirer.for_hire = True
    assert "can't hire" in engine.hire_refusal(hirer, merc(), data)
    poor = pc(cha=3)                                   # CHA 3: one retainer at most
    poor.retainers = [engine.hire(merc("A"), poor, data)]
    assert "Charisma" in engine.hire_refusal(poor, merc("B"), data)


def test_rules_mismatch_is_refused(data):
    boss = pc(ruleset=RuleSet(demihumans="race_and_class"))
    elf_class = merc(cls="elf", race="elf", ruleset=RuleSet(demihumans="demihuman_classes"))
    assert "demihuman classes" in engine.hire_refusal(boss, elf_class, data)
    capped = pc(level=12, ruleset=RuleSet(demihumans="race_and_class"))
    halfling = merc(level=9, race="halfling", ruleset=RuleSet(demihumans="race_and_class"))
    assert "stops at level" in engine.hire_refusal(capped, halfling, data)


def test_an_employed_character_cannot_be_hired_again(data):
    npc = merc()
    engine.check_out(npc, pc(), "boss", data, character_id="wat")
    assert "already serving Boss" in engine.hire_refusal(pc("Other"), npc, data)


# ── storage guards ─────────────────────────────────────────────────────────

def test_a_for_hire_character_holds_no_companions(tmp_path):
    spec = merc()
    spec.animals = [AnimalInstance(instance_id="h1", catalog_id="riding_horse")]
    with pytest.raises(ForHireRule):
        save_character("wat", spec, tmp_path)


def test_the_record_is_locked_while_employed(tmp_path, data):
    boss, npc = pc(), merc()
    save_character("wat", npc, tmp_path)
    hiring.check_out("boss", boss, "wat", tmp_path, data)
    with pytest.raises(CharacterEmployed):
        save_character("wat", load_character("wat", tmp_path), tmp_path)
    from aose.characters.storage import delete_character
    with pytest.raises(CharacterEmployed):
        delete_character("wat", tmp_path)


# ── the round trip ─────────────────────────────────────────────────────────

def test_dismissal_brings_everything_home_and_restores_the_rules(tmp_path, data):
    home_rules = RuleSet(training=True)
    boss, npc = pc(ruleset=RuleSet(training=True, weapon_proficiency=True)), merc(ruleset=home_rules)
    save_character("boss", boss, tmp_path)
    save_character("wat", npc, tmp_path)
    retainer = hiring.check_out("boss", boss, "wat", tmp_path, data, terms={"wage_cp": 200})
    assert retainer.wage_cp == 200 and retainer.character_id == "wat"     # 2gp, in copper (4a)
    assert retainer.model_dump()["wage_gp"] == 2
    assert not retainer.spec.ruleset.training                  # the employer's rules, no Training
    assert retainer.spec.ruleset.weapon_proficiency
    engine.grant_retainer_xp(retainer, data, 400)              # halved: 200
    retainer.spec.damage_taken = 3
    retainer.spec.items.append(ItemInstance(instance_id="gift", catalog_id="dagger"))
    assert hiring.dismiss("boss", boss, retainer.id, tmp_path, data) == hiring.ROSTER
    assert boss.retainers == []
    back = load_character("wat", tmp_path)
    assert back.employment is None and back.for_hire
    assert back.ruleset == home_rules
    assert back.classes[0].xp == 200 and back.damage_taken == 3
    assert any(i.instance_id == "gift" for i in back.items)
    save_character("wat", back, tmp_path)                      # unlocked


def test_a_legacy_retainer_gets_a_record_when_dismissed(tmp_path, data):
    boss = pc()
    old = engine.generate_retainer(name="Old Tom", class_ids=["fighter"], level=1,
                                   race_id="human", alignment="neutral", hiring_spec=boss,
                                   data=data, rng=random.Random(2))
    boss.retainers = [old]
    save_character("boss", boss, tmp_path)
    assert hiring.dismiss("boss", boss, old.id, tmp_path, data) == hiring.ROSTER
    records = [load_character(c, tmp_path) for c in list_character_ids(tmp_path)]
    [tom] = [r for r in records if r.name == "Old Tom"]
    assert tom.for_hire and tom.employment is None


def test_import_claims_no_employment(data):
    boss, npc = pc(), merc()
    retainer = engine.check_out(npc, boss, "boss", data, character_id="wat")
    boss.retainers = [retainer]
    npc_copy = hiring.strip_links(npc.model_copy(deep=True))
    assert npc_copy.employment is None
    hiring.strip_links(boss)
    assert boss.retainers[0].character_id is None and boss.retainers[0].home_ruleset is None


# ── routes (local) ─────────────────────────────────────────────────────────

def test_flag_hire_and_dismiss_through_the_sheet(client):
    save_character("boss", pc(), client.dir)
    save_character("wat", pc("Wat", level=1), client.dir)
    assert client.post("/character/wat/for-hire", data={"on": "1"}).status_code == 303
    from aose.web.spa import SPA_HEADER
    payload = client.get("/character/boss", headers={SPA_HEADER: "1"}).json()
    [cand] = [c for c in payload["data"]["hire"]["candidates"] if c["id"] == "wat"]
    assert cand["refusal"] is None and cand["source"] == "roster"
    assert client.post("/character/boss/retainer/hire",
                       data={"record_id": "wat", "wage_gp": "1", "share": "half"}).status_code == 303
    boss = load_character("boss", client.dir)
    [ret] = boss.retainers
    # the record is locked: its own routes answer 409, and it can't be unflagged
    assert client.post("/character/wat/xp", data={"amount": "10"}).status_code == 409
    assert client.post("/character/wat/for-hire", data={"on": "0"}).status_code == 409
    assert client.post("/character/wat/delete").status_code == 409
    # a second employer can't hire it
    save_character("other", pc("Other"), client.dir)
    assert client.post("/character/other/retainer/hire", data={"record_id": "wat"}).status_code == 400
    # XP granted while employed comes home on dismissal
    assert client.post(f"/character/boss/retainer/{ret.id}/xp", data={"amount": "100"}).status_code == 303
    assert client.post(f"/character/boss/retainer/{ret.id}/remove").status_code == 303
    assert load_character("boss", client.dir).retainers == []
    wat = load_character("wat", client.dir)
    assert wat.employment is None and wat.classes[0].xp == 50
    assert client.post("/character/wat/for-hire", data={"on": "0"}).status_code == 303
    assert not load_character("wat", client.dir).for_hire


def test_flagging_refuses_companions(client):
    spec = pc("Rider", level=1)
    spec.animals = [AnimalInstance(instance_id="h1", catalog_id="riding_horse")]
    save_character("rider", spec, client.dir)
    response = client.post("/character/rider/for-hire", data={"on": "1"})
    assert response.status_code == 400 and "animals" in response.json()["detail"]


def test_the_quick_maker_saves_a_real_character_with_a_name(client):
    save_character("boss", pc(), client.dir)
    response = client.post("/character/boss/retainer/add", data={
        "name": "", "class_id": "fighter", "level": "2", "race_id": "dwarf",
        "alignment": "neutral"})
    assert response.status_code == 303
    [ret] = load_character("boss", client.dir).retainers
    record = load_character(ret.character_id, client.dir)
    assert record.for_hire and record.employment.employer_id == "boss"
    assert record.name == ret.spec.name and record.name not in ("", "Dwarf Fighter")
    assert record.classes[0].level == 2


def test_deleting_the_employer_sends_retainers_home(client):
    save_character("boss", pc(), client.dir)
    save_character("wat", merc(), client.dir)
    client.post("/character/boss/retainer/hire", data={"record_id": "wat"})
    assert load_character("wat", client.dir).employment is not None
    assert client.post("/character/boss/delete").status_code == 303
    assert "boss" not in list_character_ids(client.dir)
    assert load_character("wat", client.dir).employment is None


def test_import_strips_an_employment(client):
    npc = merc()
    engine.check_out(npc, pc(), "boss", GameData.load(DATA_DIR), character_id="wat")
    raw = json.dumps(npc.model_dump(mode="json")).encode()
    response = client.post("/import", files={"file": ("wat.json", raw, "application/json")})
    assert response.status_code == 303
    new_id = response.headers["location"].rsplit("/", 1)[1]
    assert load_character(new_id, client.dir).employment is None


# ── names ──────────────────────────────────────────────────────────────────

def test_every_race_rolls_a_name(data):
    rng = random.Random(7)
    for race_id in data.races:
        assert random_name(race_id, data, rng).strip()
    assert random_name("dwarf", data, random.Random(1)) == random_name("dwarf", data, random.Random(1))
