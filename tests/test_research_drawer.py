"""The research drawer (3r Task 6): the server-rendered sheet (AOSE_SSR=1)."""
import re

from aose.characters import load_character
from tests.test_research import L2, caster
from tests.test_research_routes import SPA, _save, client  # noqa: F401  (fixture)


def test_research_tool_only_for_researchers(client):
    mu = _save(client, caster(level=3, stashed_gp=3000))
    html = client.get(f"/character/{mu}").text
    assert 'data-drawer="drawer-research"' in html and 'id="drawer-research"' in html
    # an elf casts too, but a fighter has no Grimoire and no research
    fighter = _save(client, caster("fighter", 3), "fighter1")
    html = client.get(f"/character/{fighter}").text
    assert "drawer-research" not in html


def test_drawer_lists_options_and_the_project(client):
    cid = _save(client, caster(level=3, stashed_gp=3000))
    html = client.get(f"/character/{cid}").text
    assert re.search(r"ESP · 4 weeks · 2000gp", html)
    assert 'label="Level 2"' in html                      # options grouped by level
    assert "15% chance of failure (PB p134)" in html
    assert 'data-testid="research-status"' not in html
    assert client.post(f"/character/{cid}/research/start",
                       data={"class_id": "magic_user", "spell_id": L2}).status_code == 303
    html = client.get(f"/character/{cid}").text
    status = re.search(r'data-testid="research-status"[^>]*>(.*?)</p>', html, re.S).group(1)
    assert re.sub(r"<[^>]+>|<!--.*?-->", "", status) == "Researching ESP · week 0 of 4"
    assert "Pay 500gp" in html and "Abandon research" in html
    # OSE books hold any number of spells: no book to pick (A74)
    panel = client.get(f"/character/{cid}", headers=SPA).json()["data"]["research"]
    assert panel["project"]["needs_book"] is False and "Write it into" not in html


def test_a_players_spell_text_stays_plain_text(client):
    cid = _save(client, caster(level=3, stashed_gp=3000))
    hostile = "<img src=x onerror=alert(1)> **bold**"
    assert client.post(f"/character/{cid}/custom-spells", data={
        "class_id": "magic_user", "name": "Ember Ward", "level": "2",
        "description": hostile}).status_code == 303
    assert load_character(cid, client.characters).custom_spells[0].description == hostile
    html = client.get(f"/character/{cid}").text
    assert "<img src=x" not in html and "<strong>bold" not in html
    assert '<p class="rs-text">&lt;img src=x onerror=alert(1)> **bold**</p>' in html
    assert "Write spell" in html and "Propose to the referee" not in html
