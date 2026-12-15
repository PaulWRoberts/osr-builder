"""Shared test helpers: a local wizard client and a draft driven to equipment."""

from fastapi.testclient import TestClient

from aose.web.app import create_app
from aose.paths import game_dir

DATA_DIR = game_dir("ose")


def wizard_client(tmp_path):
    """A local-mode client on default rules with its characters/drafts dirs attached."""
    characters_dir = tmp_path / "characters"
    drafts_dir = tmp_path / "drafts"
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir(parents=True)
    from tests.settings_helpers import use_ruleset
    from aose.models import RuleSet
    settings_path = tmp_path / "settings.json"
    use_ruleset(settings_path, RuleSet())
    app = create_app(data_dir=DATA_DIR, characters_dir=characters_dir,
                     drafts_dir=drafts_dir, examples_dir=examples_dir,
                     settings_path=settings_path)
    client = TestClient(app, follow_redirects=False)
    client._characters_dir = characters_dir
    client._drafts_dir = drafts_dir
    return client


def drive_wizard_to_equipment(client, tmp_path, game: str | None = None,
                              class_id: str = "fighter") -> str:
    """A new human draft (a fighter unless ``class_id`` says otherwise; one with
    no 1st-level spell picks) driven to the equipment step; returns its id.

    ``game`` starts the draft in that game (``/wizard/new?game=``). The new
    draft's redirect is read unfollowed whichever way the client is set up."""
    from aose.characters.drafts import load_draft, save_draft
    r = client.get("/wizard/new" + (f"?game={game}" if game else ""),
                   follow_redirects=False)
    assert r.status_code == 303
    draft_id = r.headers["location"].strip("/").split("/")[1]

    draft = load_draft(draft_id, tmp_path / "drafts")
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, tmp_path / "drafts")

    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": class_id})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    client.post(f"/wizard/{draft_id}/hp/roll")
    client.post(f"/wizard/{draft_id}/hp")
    client.post(f"/wizard/{draft_id}/identity", data={"name": "Archer", "alignment": "law"})
    client.post(f"/wizard/{draft_id}/equipment/roll-gold")
    return draft_id
