"""The leak check (aose/data/leaks.py) over what the public tier is served:
its pages (HTML and JSON), the wizard's steps, a campaign page, and every
static file of the front end. None may hold book prose, a private entry's
name, or a private book's reference or title.

They run on the copy of the data that keeps Carcass Crawler private
(tests/restricted.py), so there is private content to leak; the last test
checks the real public site, where every Necrotic Gnome book is public."""
from __future__ import annotations

import functools
import json
from pathlib import Path

from aose.characters.drafts import load_draft, save_draft
from aose.data.leaks import LeakCheck, words
from aose.paths import DATA_ROOT, PROJECT_ROOT
from tests.restricted import restricted_data_root
from tests.test_public_tier import SPA, _app, _campaign, _sign_in, _thorin

STATIC = PROJECT_ROOT / "aose" / "web" / "static"
TEXT_FILES = {".js", ".css", ".html", ".svg", ".json", ".txt", ".md"}


@functools.cache
def _check() -> LeakCheck:
    return LeakCheck.from_packs(restricted_data_root())


def _findings(client, urls):
    out = []
    for url in urls:
        for headers in ({}, SPA):
            response = client.get(url, headers=headers, follow_redirects=True)
            assert response.status_code == 200, (url, response.status_code)
            assert response.url.path == url.split("?")[0], (url, response.url.path)  # not bounced
            out += _check().scan(response.text, f"{url} {'json' if headers else 'html'}")
    return out


def test_the_check_catches_book_text_names_and_refs():
    check = _check()
    rules = {f.rule for f in check.scan(
        "The dwarf has a 2-in-6 chance to detect new construction in stone. "
        "See CC2 p28 and Carcass Crawler.")}
    assert rules == {"run", "ref"}
    assert not check.scan("Thorin, dwarf fighter, AC 4, 8 hp. See PB p30.")
    # Carcass Crawler is also an OSE monster; only the magazine is private.
    assert not check.scan("A Carcass Crawler (carcass_crawler), AC 7.")
    assert {f.rule for f in check.scan("From Carcass Crawler Issue 2.")} == {"ref"}
    assert {f.rule for f in check.scan("source: carcass_crawler_2")} == {"ref"}
    # A row of numbers is not prose.
    assert not check.scan(" ".join(["1", "2", "3", "4", "5", "6", "7"]))
    assert len(words("Can't stop")) == 2


def test_the_public_tier_pages_hold_no_private_text(tmp_path):
    app = _app(tmp_path)
    pat, _ = _sign_in(app, "tok-pat")
    thorin = _thorin(app, "uid-pat")
    _sign_in(app, "tok-fay")  # seeds Fay's examples
    _campaign(app, "camp2", _thorin(app, "uid-fay"))
    urls = ["/", f"/character/{thorin}", f"/character/{thorin}/print", "/settings",
            "/campaigns", "/campaigns/camp2"]
    assert _findings(pat, urls) == []


def test_the_public_tier_wizard_holds_no_private_text(tmp_path):
    app = _app(tmp_path)
    pat, _ = _sign_in(app, "tok-pat")
    draft_id = pat.get("/wizard/new").headers["location"].split("/")[2]
    drafts = app.state.auth_config.users_root / "uid-pat" / "drafts"
    draft = load_draft(draft_id, drafts)
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, drafts)
    seen = []
    for step, form in (("abilities", {}), ("race", {"race_id": "dwarf"}),
                       ("class", {"class_id": "fighter"}), ("adjust", {}),
                       ("class_setup", None),
                       ("identity", {"name": "Brick", "alignment": "law"})):
        seen += _findings(pat, [f"/wizard/{draft_id}/{step}"])
        if form is None:  # class setup: roll and keep hit points
            pat.post(f"/wizard/{draft_id}/hp/roll")
            pat.post(f"/wizard/{draft_id}/hp")
        else:
            pat.post(f"/wizard/{draft_id}/{step}", data=form)
    seen += _findings(pat, [f"/wizard/{draft_id}/preset", f"/wizard/{draft_id}/equipment"])
    pat.post(f"/wizard/{draft_id}/equipment/roll-gold")
    pat.post(f"/wizard/{draft_id}/equipment")
    seen += _findings(pat, [f"/wizard/{draft_id}/review"])
    assert seen == []


def test_the_front_end_bundle_holds_no_private_text():
    findings = []
    for path in sorted(STATIC.rglob("*")):
        if path.is_file() and path.suffix in TEXT_FILES:
            findings += _check().scan(path.read_text(encoding="utf-8", errors="replace"),
                                      str(path.relative_to(PROJECT_ROOT)))
    assert [str(f) for f in findings] == []


def test_the_static_sources_hold_no_private_text():
    """The bundle is built from these; scanning them names the file to fix."""
    roots = [PROJECT_ROOT / "frontend" / "src"]
    findings = []
    for root in roots:
        for path in sorted(Path(root).rglob("*")):
            if path.is_file() and path.suffix in {".svelte", ".js", ".css"}:
                findings += [f for f in _check().scan(path.read_text(encoding="utf-8"),
                                                      str(path.relative_to(PROJECT_ROOT)))
                             if f.rule == "run"]
    assert [str(f) for f in findings] == []


def test_the_public_tier_referee_sees_no_monster_prose(tmp_path):
    """A public-tier referee's encounter pages: the monster catalogue keeps
    every stat but no book text (descriptions and abilities point to the
    Referee's Book page)."""
    from aose.campaigns.repository import ensure_schema
    app = _app(tmp_path)
    pat, _ = _sign_in(app, "tok-pat")
    ensure_schema(app.state.database)
    with app.state.database.transaction() as conn:
        conn.execute("""INSERT INTO campaigns(id, name, referee_uid, status, ruleset, game)
            VALUES ('camp9', 'Mine', 'uid-pat', 'active', '{}', 'ose')""")
        conn.execute("INSERT INTO members(campaign_id, uid, display_name, id) VALUES (?,?,?,?)",
                     ("camp9", "uid-pat", "Pat", "m9"))
    csrf = pat.get("/campaigns/camp9/encounters", headers=SPA).json()["data"]["csrf"]
    created = pat.post("/campaigns/camp9/encounters", data={"name": "Pit", "csrf": csrf})
    assert created.status_code == 303, created.text
    encounter = created.headers["location"]
    added = pat.post(f"{encounter}/monsters", data={"monster_id": "ankheg", "count": "2",
                                                      "csrf": csrf})
    assert added.status_code == 303, added.text
    page = pat.get(encounter, headers=SPA).json()["data"]
    monsters = [m for shelf in page["catalogue"] for m in shelf["monsters"]]
    ankheg = next(m for m in monsters if m["id"] == "ankheg")
    assert ankheg["page"] == "RB p32" and ankheg["ac"] == 2
    assert ankheg["attacks"] == "Bite (3d6 + acid) or acid squirt (4d8)"  # stats stay
    assert not any(m["id"].startswith("cc") or "crawler_" in m["id"] for m in monsters)
    assert "burrowing insects" not in json.dumps(page)
    assert _findings(pat, ["/campaigns/camp9/encounters", encounter,
                           f"/campaigns/camp9/xp/monsters?encounter={encounter.rsplit('/', 1)[1]}"]) == []


def test_the_real_public_site_holds_no_private_text(tmp_path):
    """The real data: Carcass Crawler pointers are fine there, book prose and
    Dolmenwood are not."""
    check = LeakCheck.from_packs(DATA_ROOT)
    assert not check.scan("See Carcass Crawler Issue 1, p. 6. Acolyte, CC1 p6.")
    assert "ref" in {f.rule for f in check.scan("See DPB p34 in Dolmenwood.")}
    app = _app(tmp_path, data_root=DATA_ROOT)
    pat, _ = _sign_in(app, "tok-pat")
    thorin = _thorin(app, "uid-pat")
    findings = []
    for url in ("/", f"/character/{thorin}", f"/character/{thorin}/print", "/settings"):
        for headers in ({}, SPA):
            response = pat.get(url, headers=headers)
            assert response.status_code == 200, url
            findings += check.scan(response.text, url)
    assert [str(f) for f in findings] == []
