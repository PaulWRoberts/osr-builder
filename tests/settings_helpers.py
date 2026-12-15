"""Test helpers: make new (non-campaign) drafts start from a given ruleset.

New characters start from the user's default preset (Beginner until they
pick one). `use_ruleset` saves one user preset holding `ruleset` and makes it
the default, so `/wizard/new` snapshots exactly that ruleset.

`start_draft` opens a new draft the way a player does: `/wizard/new` lands on
the abilities step with the default preset already in place. With
`customise=True` it then goes back to the Rules tab and picks Customise, to
reach the `/rules` form.
"""
from functools import lru_cache

from aose.characters import UserPreset, UserSettings, save_user_settings
from aose.data.loader import GameData
from aose.models import RuleSet
from aose.paths import game_dir
from aose.web.settings_routes import parse_ruleset_from_form

TEST_PRESET_ID = "test_preset"
SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}


@lru_cache(maxsize=1)
def ose_data() -> GameData:
    """The OSE pack, loaded once for tests that need a ``GameData``."""
    return GameData.load(game_dir("ose"))


def parse_form(form) -> RuleSet:
    """``parse_ruleset_from_form`` against the OSE pack."""
    return parse_ruleset_from_form(form, ose_data())


def use_ruleset(settings_path, ruleset: RuleSet | None = None) -> None:
    preset = UserPreset(id=TEST_PRESET_ID, name="Test preset", ruleset=ruleset or RuleSet())
    save_user_settings(settings_path, UserSettings(presets=[preset], default_presets={"ose": TEST_PRESET_ID}))


def start_draft(client, *, customise: bool = False) -> str:
    """A new draft on the abilities step (or, customised, the rules form);
    returns its id."""
    r = client.get("/wizard/new", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/abilities"), r.headers
    draft_id = r.headers["location"].split("/")[2]
    if customise:
        picker = client.get(f"/wizard/{draft_id}/preset", headers=SPA).json()["data"]
        selected = next(p["id"] for p in picker["presets"] if p["selected"])
        r = client.post(f"/wizard/{draft_id}/preset",
                        data={"preset_id": "custom", "seed": selected}, follow_redirects=False)
        assert r.status_code == 303, r.text
    return draft_id
