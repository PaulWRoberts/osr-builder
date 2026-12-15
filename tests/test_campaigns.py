"""Campaign membership, authority and private character projection."""
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from aose.data.games import Games
from aose.models import CharacterSpec, ClassEntry, RuleSet
from tests.conftest import create_campaign_as, request_join_as
from tests.content_helpers import ALL_SOURCES, sources_except
from aose.paths import game_dir


def character(name="Thorin"):
    return CharacterSpec(
        name=name,
        abilities={ability: 10 for ability in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
        race_id="dwarf", classes=[ClassEntry(class_id="fighter", hp_rolls=[5])],
        alignment="neutral", notes="PRIVATE MAIN NOTE",
        items=[{"instance_id": "sword", "catalog_id": "sword", "note": "PRIVATE ITEM NOTE"}],
        magic_items=[{"instance_id": "ring", "catalog_id": "ring_protection_plus_1", "note": "PRIVATE MAGIC NOTE"}],
        animals=[{"instance_id": "mule", "catalog_id": "mule", "magic_note": "PRIVATE ANIMAL NOTE"}],
        vehicles=[{"instance_id": "cart", "catalog_id": "cart", "hull_max": 10, "note": "PRIVATE VEHICLE NOTE"}],
    )


@pytest.fixture(scope='module')
def game_data():
    from aose.data.loader import GameData
    return GameData.load(game_dir("ose"))


@pytest.fixture
def service(tmp_path, game_data):
    from aose.characters.database import Database
    from aose.campaigns.service import CampaignService
    return CampaignService(Database(tmp_path / "campaigns.sqlite3"), Games.from_packs({"ose": game_data}))


def save(service, uid="player", slug="thorin", spec=None):
    """Store a character under a fresh id; ``slug`` is a test-local handle for ``complete``."""
    from uuid import uuid4
    spec = spec or character()
    identity = uuid4().hex
    with service.database.transaction() as conn:
        conn.execute("INSERT INTO characters(id,owner_uid,spec,revision) VALUES(?,?,?,1)",
                     (identity, uid, spec.model_dump_json()))
    service.__dict__.setdefault("_test_handles", {})[(uid, slug)] = identity
    return identity


def complete(service, campaign_id, uid, slug):
    """Simulate the wizard's internal finalization, never an HTTP join path."""
    rules = service.creation_rules(campaign_id, uid)
    with service.database.transaction() as conn:
        identity = service._test_handles[(uid, slug)]
        return service.complete_creation(conn, campaign_id, uid, identity, rules['rules_revision'])


def join(service, campaign_id, uid="player", name="Player"):
    invitation = service.invite(campaign_id, "referee")
    request = request_join_as(service, invitation["token"], uid, name)
    service.review_join(campaign_id, "referee", request["id"], True)
    return next(m["id"] for m in service.detail(campaign_id, uid)["members"] if m["is_self"])


def error(status):
    from aose.campaigns.service import CampaignError
    return pytest.raises(CampaignError, match=".", check=lambda exc: exc.status == status)


def test_referee_needs_no_character_and_unrelated_users_cannot_discover_campaign(service):
    campaign = create_campaign_as(service, "referee", "The Lost Keep", "Ref")
    detail = service.detail(campaign["id"], "referee")
    assert detail["campaign"]["is_referee"] is True
    assert detail["assignments"] == []
    assert detail["members"][0]["display_name"] == "Ref"
    assert service.list_for("stranger") == []
    with error(404):
        service.detail(campaign["id"], "stranger")


def test_invitation_get_does_not_join_and_raw_token_is_not_stored(service):
    campaign = create_campaign_as(service, "referee", "Keep", "Ref")
    invitation = service.invite(campaign["id"], "referee")
    assert service.invitation(invitation["token"], "player")["campaign"]["name"] == "Keep"
    assert service.list_for("player") == []
    with service.database.connect() as conn:
        stored = dict(conn.execute("SELECT * FROM invitations").fetchone())
    assert stored["token_hash"] == hashlib.sha256(invitation["token"].encode()).hexdigest()
    assert invitation["token"] not in json.dumps(stored)
    service.revoke_invitation(campaign["id"], "referee", invitation["id"])
    with error(404):
        request_join_as(service, invitation["token"], "player", "Player")


def test_join_requires_approval_and_invitation_expiry_is_enforced(service):
    campaign = create_campaign_as(service, "referee", "Keep", "Ref")
    invitation = service.invite(campaign["id"], "referee")
    request = request_join_as(service, invitation["token"], "player", "Player")
    assert service.list_for("player") == []
    with error(404):
        service.detail(campaign["id"], "player")
    service.review_join(campaign["id"], "referee", request["id"], False)
    assert service.list_for("player") == []
    with service.database.transaction() as conn:
        conn.execute("UPDATE invitations SET expires_at=?", (time.time() - 1,))
    with error(404):
        service.invitation(invitation["token"], "player")


def test_assignment_scopes_owner_and_same_slug_and_resets_sharing(service):
    campaign = create_campaign_as(service, "referee", "Keep", "Ref")
    join(service, campaign["id"])
    join(service, campaign["id"], "peer", "Peer")
    player_id = save(service)
    peer_id = save(service, "peer", spec=character("Other Thorin"))
    assignment = complete(service, campaign["id"], "player", "thorin")
    other = complete(service, campaign["id"], "peer", "thorin")
    assert player_id != peer_id
    assert assignment["id"] != other["id"]
    with error(403):
        service.set_sharing(campaign["id"], "referee", assignment["id"], True)
    service.set_sharing(campaign["id"], "player", assignment["id"], True)
    assert service.sheet(campaign["id"], "peer", assignment["id"])["character"]["id"] == player_id
    service.withdraw(campaign["id"], "referee", assignment["id"])
    save(service, slug='new-thorin')
    reassigned = complete(service, campaign["id"], "player", "new-thorin")
    assert reassigned["peer_shared"] is False
    with error(403):
        service.sheet(campaign["id"], "peer", reassigned["id"])


def test_unshared_roster_has_only_minimal_information_and_no_account_ids(service):
    campaign = create_campaign_as(service, "secret-referee-uid", "Keep", "Ref")
    invitation = service.invite(campaign["id"], "secret-referee-uid")
    for uid, name in (("secret-player-uid", "Player"), ("secret-peer-uid", "Peer")):
        request = request_join_as(service, invitation["token"], uid, name)
        service.review_join(campaign["id"], "secret-referee-uid", request["id"], True)
    save(service, "secret-player-uid")
    assignment = complete(service, campaign["id"], "secret-player-uid", "thorin")
    detail = service.detail(campaign["id"], "secret-peer-uid")
    row = detail["assignments"][0]
    assert set(row) == {"id", "name", "display_name", "can_view", "can_manage", "is_owner", "peer_shared"}
    assert row["can_view"] is False
    assert "secret-" not in json.dumps(detail)
    with error(403):
        service.sheet(campaign["id"], "secret-peer-uid", assignment["id"])


def test_campaign_projection_excludes_all_personal_nested_notes(service):
    from aose.models.character import Retainer
    campaign = create_campaign_as(service, "referee", "Keep", "Ref")
    join(service, campaign["id"])
    spec = character()
    spec.retainers = [Retainer(id="hench", loyalty=7, role="PRIVATE RETAINER ROLE", spec=character("Hench"))]
    save(service, spec=spec)
    assignment = complete(service, campaign["id"], "player", "thorin")
    for uid in ("referee", "player"):
        result = service.sheet(campaign["id"], uid, assignment["id"])
        assert isinstance(result["spec"], CharacterSpec)
        assert "PRIVATE" not in result["spec"].model_dump_json()
        assert result["spec"].items[0].catalog_id == "sword"
    assert "PRIVATE" not in service.detail(campaign["id"], "referee")["assignments"][0]["spec"].model_dump_json()


def test_one_active_campaign_per_character_even_concurrently(service):
    first = create_campaign_as(service, "referee", "First", "Ref")
    second = create_campaign_as(service, "referee", "Second", "Ref")
    join(service, first["id"])
    join(service, second["id"])
    save(service)
    def assign(campaign):
        try:
            complete(service, campaign["id"], "player", "thorin")
            return 200
        except Exception as exc:
            return exc.status
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(assign, (first, second))) == [200, 409]


def test_remove_leave_and_deleted_character_immediately_revoke_access(service):
    campaign = create_campaign_as(service, "referee", "Keep", "Ref")
    member_id = join(service, campaign["id"])
    character_id = save(service)
    assignment = complete(service, campaign["id"], "player", "thorin")
    service.remove_member(campaign["id"], "referee", member_id)
    with error(404):
        service.detail(campaign["id"], "player")
    with error(404):
        service.sheet(campaign["id"], "referee", assignment["id"])
    join(service, campaign["id"])
    with service.database.transaction() as conn:
        conn.execute('DELETE FROM characters WHERE id=?', (character_id,))
    character_id = save(service)
    assignment = complete(service, campaign["id"], "player", "thorin")
    before = service.detail(campaign["id"], "referee")["campaign"]["revision"]
    with service.database.transaction() as conn:
        conn.execute("DELETE FROM characters WHERE id=?", (character_id,))
    assert service.detail(campaign["id"], "referee")["assignments"] == []
    assert service.detail(campaign["id"], "referee")["campaign"]["revision"] > before
    save(service)
    assert service.own_characters("player")[0]["assigned"] is False
    service.leave(campaign["id"], "player")
    assert service.list_for("player") == []


def test_referee_transfer_requires_acceptance_and_invalidates_invites_and_previews(service):
    campaign = create_campaign_as(service, "referee", "Keep", "Ref")
    member_id = join(service, campaign["id"])
    invitation = service.invite(campaign["id"], "referee")
    nomination = service.nominate(campaign["id"], "referee", member_id)
    with error(409):
        service.leave(campaign["id"], "referee")
    with error(403):
        service.respond_nomination(campaign["id"], "referee", nomination["id"], True)
    with service.database.transaction() as conn:
        conn.execute("INSERT INTO award_previews VALUES(?,?,?,?,?,?)", ("preview", campaign["id"], "referee", 1, time.time() + 99, "{}"))
    service.respond_nomination(campaign["id"], "player", nomination["id"], True)
    assert service.detail(campaign["id"], "player")["campaign"]["is_referee"] is True
    assert service.detail(campaign["id"], "referee")["campaign"]["is_referee"] is False
    with error(403):
        service.invite(campaign["id"], "referee")
    with error(404):
        service.invitation(invitation["token"], "peer")
    with service.database.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM award_previews").fetchone()[0] == 0


def test_nomination_cancel_decline_expiry_and_archive(service):
    campaign = create_campaign_as(service, "referee", "Keep", "Ref")
    member_id = join(service, campaign["id"])
    nomination = service.nominate(campaign["id"], "referee", member_id)
    service.cancel_nomination(campaign["id"], "referee", nomination["id"])
    with error(409):
        service.respond_nomination(campaign["id"], "player", nomination["id"], True)
    nomination = service.nominate(campaign["id"], "referee", member_id)
    service.respond_nomination(campaign["id"], "player", nomination["id"], False)
    nomination = service.nominate(campaign["id"], "referee", member_id)
    with service.database.transaction() as conn:
        conn.execute("UPDATE nominations SET expires_at=0 WHERE id=?", (nomination["id"],))
    with error(409):
        service.respond_nomination(campaign["id"], "player", nomination["id"], True)
    save(service)
    assignment = complete(service, campaign["id"], "player", "thorin")
    service.archive(campaign["id"], "referee")
    assert service.detail(campaign["id"], "player")["campaign"]["status"] == "archived"
    assert service.detail(campaign["id"], "player")["assignments"] == []
    with error(409):
        service.invite(campaign["id"], "referee")
    with error(409):
        complete(service, campaign["id"], "player", "thorin")
    with error(409):
        service.sheet(campaign["id"], "referee", assignment["id"])


def test_reading_campaign_does_not_wait_for_an_open_owner_write(service):
    """Read permissions and data consistently without acquiring a writer lock."""
    campaign = create_campaign_as(service, "referee", "Keep", "Ref")
    save(service, "referee")
    assignment = complete(service, campaign["id"], "referee", "thorin")
    invitation = service.invite(campaign["id"], "referee")
    def read():
        from aose.campaigns.service import CampaignService
        reader = CampaignService(service.database)
        return (reader.detail(campaign["id"], "referee"),
                reader.sheet(campaign["id"], "referee", assignment["id"]),
                reader.invitation(invitation["token"], "player"))
    with ThreadPoolExecutor(max_workers=1) as pool:
        with service.database.transaction() as conn:
            conn.execute("UPDATE characters SET revision=revision+1 WHERE owner_uid='referee'")
            future = pool.submit(read)
            detail, sheet, invite = future.result(timeout=1)
            assert detail["assignments"][0]["revision"] == 1
            assert sheet["character"]["revision"] == 1
            assert invite["campaign"]["name"] == "Keep"


def test_cross_campaign_ids_and_non_referee_actions_do_not_gain_authority(service):
    first = create_campaign_as(service, "referee", "Keep", "Ref")
    second = create_campaign_as(service, "other-referee", "Tower", "Other Ref")
    member_id = join(service, first["id"])
    save(service)
    assignment = complete(service, first["id"], "player", "thorin")
    for action in (
        lambda: service.invite(first["id"], "player"),
        lambda: service.archive(first["id"], "player"),
        lambda: service.nominate(first["id"], "player", member_id),
        lambda: service.remove_member(first["id"], "player", member_id),
    ):
        with error(403):
            action()
    with error(404):
        service.withdraw(second["id"], "other-referee", assignment["id"])
    with error(404):
        service.nominate(second["id"], "other-referee", member_id)
    with error(404):
        service.remove_member(first["id"], "referee", "player")  # Raw account IDs are not UI targets.
    assert service.sheet(first["id"], "referee", assignment["id"])["spec"].name == "Thorin"


def test_archive_keeps_historical_recipients_when_characters_are_deleted(service):
    campaign = create_campaign_as(service, "referee", "Keep", "Ref")
    join(service, campaign["id"])
    character_id = save(service)
    complete(service, campaign["id"], "player", "thorin")
    with service.database.transaction() as conn:
        conn.execute("INSERT INTO operations VALUES(?,?,?,?,?,?,?,?,?)",
                     ("award", campaign["id"], "referee", "award", 1, "", "", "{}", None))
        conn.execute("INSERT INTO operation_recipients VALUES(?,?,?,?,?,?,?,?)",
                     ("award", character_id, "player", "Thorin", "{}", "{}", 2, "{}"))
    service.archive(campaign["id"], "referee")
    with service.database.transaction() as conn:
        conn.execute("DELETE FROM characters WHERE id=?", (character_id,))
        receipt = conn.execute("SELECT character_id,name FROM operation_recipients WHERE operation_id='award'").fetchone()
    assert tuple(receipt) == (character_id, "Thorin")
    assert service.detail(campaign["id"], "player")["campaign"]["status"] == "archived"


def test_campaign_rules_are_gm_controlled_and_versioned(service):
    campaign = create_campaign_as(service, 'referee', 'Keep', 'Ref', ruleset=RuleSet())
    join(service, campaign['id'])
    assert 'strict_mode' not in campaign['ruleset'] and campaign['strict_mode'] is False
    assert campaign['rules_revision'] == 1
    rules = service.creation_rules(campaign['id'], 'player')
    assert isinstance(rules['ruleset'], RuleSet)
    assert rules['strict_mode'] is False
    with error(403):
        service.update_rules(campaign['id'], 'player', RuleSet(ac_system="ascending"))
    with error(404):
        service.creation_rules(campaign['id'], 'unrelated')
    updated = service.update_rules(campaign['id'], 'referee', RuleSet(ac_system="ascending"), expected_revision=1)
    assert updated['rules_revision'] == 2
    assert updated['ruleset']['ac_system'] == "ascending"
    assert service.list_for('player')[0]['rules_revision'] == 2
    with error(409):
        service.update_rules(campaign['id'], 'referee', RuleSet(), expected_revision=1)
    assert service.creation_rules(campaign['id'], 'player')['rules_revision'] == 2


def test_existing_characters_cannot_be_added_to_a_campaign(service):
    save(service, 'referee')
    campaign = create_campaign_as(service, 'referee', 'Keep', 'Ref')
    with error(403):
        service.assign(campaign['id'], 'referee', 'thorin')
    assert service.detail(campaign['id'], 'referee')['assignments'] == []


def test_wizard_completion_rechecks_rules_membership_owner_and_is_atomic(service):
    campaign = create_campaign_as(service, 'referee', 'Keep', 'Ref')
    member_id = join(service, campaign['id'])
    old_rules = service.creation_rules(campaign['id'], 'player')
    service.update_rules(campaign['id'], 'referee', RuleSet(ac_system="ascending"), expected_revision=1)
    with error(409):
        with service.database.transaction() as conn:
            identity = save(service)
            service.complete_creation(conn, campaign['id'], 'player', identity, old_rules['rules_revision'])
    assert service.own_characters('player') == []
    identity = save(service)  # Owner rules do not match the campaign.
    with error(409):
        with service.database.transaction() as conn:
            service.complete_creation(conn, campaign['id'], 'player', identity, 2)
    with error(404):
        with service.database.transaction() as conn:
            service.complete_creation(conn, campaign['id'], 'referee', identity, 2)
    service.remove_member(campaign['id'], 'referee', member_id)
    with error(404):
        with service.database.transaction() as conn:
            service.complete_creation(conn, campaign['id'], 'player', identity, 2)
    assert service.detail(campaign['id'], 'referee')['assignments'] == []


def test_new_campaign_characters_start_private_with_canonical_rules(service):
    campaign = create_campaign_as(service, 'referee', 'Keep', 'Ref', ruleset=RuleSet())
    rules = service.creation_rules(campaign['id'], 'referee')
    spec = character()
    spec.ruleset = rules['ruleset']
    identity = save(service, 'referee', spec=spec)
    with service.database.transaction() as conn:
        assignment = service.complete_creation(conn, campaign['id'], 'referee', identity, rules['rules_revision'])
        stored = conn.execute('SELECT peer_shared,rules_overrides FROM assignments WHERE id=?', (assignment['id'],)).fetchone()
    assert tuple(stored) == (0, '{}')
    service.withdraw(campaign['id'], 'referee', assignment['id'])
    with error(403):
        service.assign(campaign['id'], 'referee', 'thorin')


def test_gm_rules_update_changes_all_current_characters_and_invalidates_previews(service):
    campaign = create_campaign_as(service, 'referee', 'Keep', 'Ref')
    join(service, campaign['id'])
    for uid in ('referee', 'player'):
        save(service, uid)
        complete(service, campaign['id'], uid, 'thorin')
    with service.database.transaction() as conn:
        before = {row['id']: CharacterSpec.model_validate_json(row['spec'])
                  for row in conn.execute('SELECT * FROM characters')}
        conn.execute('INSERT INTO award_previews VALUES(?,?,?,?,?,?)',
                     ('preview', campaign['id'], 'referee', 1, int(time.time()) + 99, '{}'))
    updated = service.update_rules(campaign['id'], 'referee',
        RuleSet(ac_system="ascending", content_sources=sources_except("carcass_crawler_1")),
        expected_revision=1)
    assert updated['rules_revision'] == 2
    with service.database.connect() as conn:
        for row in conn.execute('SELECT * FROM characters'):
            spec = CharacterSpec.model_validate_json(row['spec'])
            assert spec.ruleset.ac_system == "ascending"
            assert spec.ruleset.content_sources == sources_except("carcass_crawler_1")
            assert spec.model_dump(exclude={'ruleset'}) == before[row['id']].model_dump(exclude={'ruleset'})
            assert row['revision'] == 2
        assert conn.execute('SELECT COUNT(*) FROM award_previews').fetchone()[0] == 0
        assert [row[0] for row in conn.execute('SELECT rules_overrides FROM assignments')] == ['{}', '{}']


def test_campaign_rules_authority_is_checked_before_parsing_changes(service):
    campaign = create_campaign_as(service, 'referee', 'Keep', 'Ref')
    join(service, campaign['id'])
    for uid, status in (('unrelated', 404), ('player', 403), ('referee', 400)):
        with error(status):
            service.update_rules(campaign['id'], uid, {'unknown_rule': True})


def test_rules_update_stores_only_required_grandfather_exceptions(service):
    old_rules = RuleSet(secondary_skills=True, content_sources=ALL_SOURCES)
    campaign = create_campaign_as(service, 'referee', 'Keep', 'Ref', ruleset=old_rules)
    spec = character()
    spec.race_id = 'dragonborn'
    spec.secondary_skills = ['hunter']
    spec.ruleset = old_rules
    save(service, 'referee', spec=spec)
    assignment = complete(service, campaign['id'], 'referee', 'thorin')
    new_rules = RuleSet(content_sources=sources_except("carcass_crawler_3"))
    service.update_rules(campaign['id'], 'referee', new_rules)
    result = service.sheet(campaign['id'], 'referee', assignment['id'])
    assert result['spec'].race_id == 'dragonborn'
    assert result['spec'].secondary_skills == ['hunter']
    assert result['spec'].ruleset.secondary_skills is True
    assert result['assignment']['rules_overrides'] == {
        'secondary_skills': True,
        'content_sources': [*sources_except('carcass_crawler_3'), 'carcass_crawler_3'],
    }
    future = service.creation_rules(campaign['id'], 'referee')
    assert future['ruleset'].secondary_skills is False
    assert future['ruleset'].content_sources == new_rules.content_sources


def test_failed_second_recipient_rules_update_rolls_back_the_whole_policy_change(service, monkeypatch):
    from aose.campaigns import policy
    campaign = create_campaign_as(service, 'referee', 'Keep', 'Ref')
    for slug in ('first', 'second'):
        save(service, 'referee', slug=slug)
        complete(service, campaign['id'], 'referee', slug)
    original = policy.derive_effective_rules
    calls = 0
    def reject_second(*args):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise ValueError('Rejected second policy recipient')
        return original(*args)
    monkeypatch.setattr(policy, 'derive_effective_rules', reject_second)
    with pytest.raises(ValueError, match='Rejected second'):
        service.update_rules(campaign['id'], 'referee', RuleSet(ac_system="ascending"))
    with service.database.connect() as conn:
        rows = conn.execute('SELECT spec,revision FROM characters').fetchall()
        assert [row['revision'] for row in rows] == [1, 1]
        assert all(CharacterSpec.model_validate_json(row['spec']).ruleset.ac_system == "descending_thac0" for row in rows)
        assert [row[0] for row in conn.execute('SELECT rules_overrides FROM assignments')] == ['{}', '{}']
    assert service.detail(campaign['id'], 'referee')['campaign']['rules_revision'] == 1


def test_referee_renames_campaign(service):
    campaign = create_campaign_as(service, "referee", "Keep", "Ref")
    service.rename(campaign["id"], "referee", "  The Black March  ")
    assert service.detail(campaign["id"], "referee")["campaign"]["name"] == "The Black March"


def test_member_cannot_rename_campaign(service):
    campaign = create_campaign_as(service, "referee", "Keep", "Ref")
    join(service, campaign["id"])
    with error(403):
        service.rename(campaign["id"], "player", "Mine now")


def test_rename_archived_campaign_409(service):
    campaign = create_campaign_as(service, "referee", "Keep", "Ref")
    service.archive(campaign["id"], "referee")
    with error(409):
        service.rename(campaign["id"], "referee", "New")


def test_rename_empty_400(service):
    campaign = create_campaign_as(service, "referee", "Keep", "Ref")
    with error(400):
        service.rename(campaign["id"], "referee", "   ")
    with error(400):
        service.rename(campaign["id"], "referee", "x" * 81)


def test_rules_overrides_see_rules_left_out_of_ordinary_dumps(service, monkeypatch):  # review M1
    """The override diff compares full dumps: ``slot_str_modifier`` is left
    out of an ordinary dump while off, so a character that keeps it on (or a
    campaign that turns it on) must still show it as an override."""
    from aose.campaigns import policy
    campaign = create_campaign_as(service, 'referee', 'Keep', 'Ref')
    save(service, 'referee')
    assignment = complete(service, campaign['id'], 'referee', 'thorin')
    flip = lambda spec, old, new, data: new.model_copy(  # noqa: E731
        update={'slot_str_modifier': not new.slot_str_modifier})
    monkeypatch.setattr(policy, 'derive_effective_rules', flip)
    for on in (False, True):
        service.update_rules(campaign['id'], 'referee',
                             RuleSet(encumbrance='slots', slot_str_modifier=on))
        overrides = service.sheet(campaign['id'], 'referee', assignment['id'])['assignment']['rules_overrides']
        assert overrides == {'slot_str_modifier': not on}


def test_gm_turns_d6_thief_skills_off_and_the_thief_keeps_it(service, game_data):  # 1c review C1
    """The real service path: a CC1 thief is in the campaign, the GM turns
    the rule off, the save succeeds, and the thief keeps the rule (and its
    points) as a grandfathered override while new characters follow policy."""
    from aose.campaigns.policy import grandfather_reasons
    on = RuleSet(d6_thief_skills=True)
    campaign = create_campaign_as(service, 'referee', 'Keep', 'Ref', ruleset=on)
    spec = character("Nim")
    spec.race_id, spec.classes = 'human', [ClassEntry(class_id='thief', level=2, hp_rolls=[3, 2])]
    spec.ruleset, spec.expertise_points = on, {'thief': {'open_locks': 2}}
    save(service, 'referee', 'nim', spec=spec)
    assignment = complete(service, campaign['id'], 'referee', 'nim')
    service.update_rules(campaign['id'], 'referee', RuleSet())
    result = service.sheet(campaign['id'], 'referee', assignment['id'])
    assert result['spec'].ruleset.d6_thief_skills is True
    assert result['spec'].expertise_points == {'thief': {'open_locks': 2}}
    assert result['assignment']['rules_overrides'] == {'d6_thief_skills': True}
    assert service.creation_rules(campaign['id'], 'referee')['ruleset'].d6_thief_skills is False
    reasons = grandfather_reasons(result['spec'], result['spec'].ruleset, RuleSet(), game_data)
    assert "D6 Thief Skills (Optional Rule)" in reasons['d6_thief_skills']
