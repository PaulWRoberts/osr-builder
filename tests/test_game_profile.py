import pytest
from pydantic import ValidationError

from aose.data.loader import GameData
from aose.models import Ability
from aose.models.game import GameProfile
from aose.paths import game_dir


def test_ose_pack_profile_is_explicit_and_matches_defaults():
    profile = GameData.load(game_dir("ose")).game
    # The site's title and notices are the public view's (public.yaml), not the pack's.
    public_only = {"title", "subtitle", "notices"}
    assert set(GameProfile.model_fields) - public_only <= profile.model_fields_set
    # Every default is OSE's value; only the short brand, the pins of rules
    # OSE doesn't offer and the skills' general chances (PB p228) are OSE's own.
    expected = GameProfile(short_name="OSE", pinned_rules={"skill_expertise": False,
                                                           "buy_equipment": True,
                                                           "disallowed_gear": False,
                                                           "simple_spell_books": False})
    assert profile.model_copy(update={"skills": expected.skills}) == expected
    assert profile.skills.model_copy(update={"general": [], "page": "CC1 p29"}) == expected.skills


def test_profile_rejects_duplicate_save_key():
    saves = [s.model_dump() for s in GameProfile().saves]
    saves[1]["key"] = "death"
    with pytest.raises(ValidationError):
        GameProfile(saves=saves)


def test_profile_rejects_missing_ability():
    cols = GameProfile().model_dump()["ability_columns"]
    del cols[Ability.CHA]
    with pytest.raises(ValidationError):
        GameProfile(ability_columns=cols)


@pytest.mark.parametrize("ids, message", [([], "currency must not be empty"),
                                         (["gp", "gp"], "currency ids must be unique")])
def test_profile_rejects_empty_or_repeated_currency(ids, message):
    with pytest.raises(ValidationError, match=message):
        GameProfile(currency=[{"id": i, "name": i} for i in ids])


def test_save_label_reads_the_profile():
    profile = GameProfile()
    assert profile.save_label("death") == "Death / Poison"
    assert profile.save_label("spells") == "Spells / Rods / Staves"
    with pytest.raises(KeyError):
        profile.save_label("luck")


def test_payload_is_the_front_end_block():
    profile = GameProfile()
    payload = profile.payload()
    assert set(payload) == {"id", "name", "short_name", "movement_display", "ability_columns",
                            "terms", "saves", "currency", "skills", "ac_system_pinned",
                            "overland", "spell_book_capacity", "retainer_terms",
                            "title", "subtitle", "notices"}
    assert (payload["title"], payload["notices"]) == ("Old-School Essentials Character Builder", [])
    assert payload["spell_book_capacity"] is None
    assert payload["retainer_terms"] == {"shares": ["half", "full", "none"], "share_unit": 2,
                                         "default_offer": None, "offers": []}
    assert payload["id"] == "ose"
    assert payload["name"] == "Old-School Essentials"
    assert payload["terms"]["race"] == "Race"
    assert payload["saves"][0] == {"key": "death", "label": "Death / Poison", "short": "D"}
    assert [d["id"] for d in payload["currency"]] == ["pp", "gp", "ep", "sp", "cp"]


def test_game_yaml_must_be_a_mapping(tmp_path):
    (tmp_path / "game.yaml").write_text("- id: ose\n", encoding="utf-8")
    with pytest.raises(ValueError, match="game.yaml"):
        GameData.load(tmp_path)
