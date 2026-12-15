"""Transactional membership and lifecycle for hosted campaigns."""
import hashlib
import json
import os
import secrets
import sqlite3
import time
from uuid import uuid4

from aose.data.games import NO_SUCH_GAME_MESSAGE, Games, UnknownGameError, apply_pins
from aose.models import CharacterSpec, RuleSet
from aose.models.omit import full_dump

from .projection import campaign_spec
from .repository import ensure_schema, read_snapshot


CAMPAIGN_NAME_MAX = 80
UNLOADED_GAME_MESSAGE = "This campaign belongs to a game this site doesn't have."
UNAVAILABLE_GAME_MESSAGE = "This campaign's game isn't available on this site."
GAME_CLOSED_TO_JOINS_MESSAGE = ("This campaign's game isn't available on this site, "
                                "so it takes no new players for now.")
INVITATION_LIFETIME = 7 * 24 * 60 * 60
NOMINATION_LIFETIME = 7 * 24 * 60 * 60


DEFAULT_MAX_CAMPAIGNS = 20


def max_campaigns() -> int:
    """Campaigns one account may referee (``AOSE_MAX_CAMPAIGNS``)."""
    try:
        return int(os.environ.get("AOSE_MAX_CAMPAIGNS", DEFAULT_MAX_CAMPAIGNS))
    except ValueError:
        return DEFAULT_MAX_CAMPAIGNS


class CampaignError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.status_code = status
        self.message = message


def require_campaign(conn, campaign_id, uid, referee=False):
    """Resolve current authority; unrelated identities never discover a row."""
    campaign = conn.execute(
        "SELECT c.* FROM campaigns c JOIN members m ON m.campaign_id=c.id "
        "WHERE c.id=? AND m.uid=?", (campaign_id, uid),
    ).fetchone()
    if campaign is None:
        raise CampaignError(404, 'Campaign not found.')
    if referee and campaign['referee_uid'] != uid:
        raise CampaignError(403, 'Only the current referee can perform this action.')
    return campaign


def require_active(campaign):
    if campaign['status'] != 'active':
        raise CampaignError(409, 'This campaign is archived.')
    return campaign


def campaign_identity(conn, character_id, viewer_uid):
    """Sheet-header identity for a character assigned to an *active* campaign."""
    row = conn.execute(
        'SELECT c.id,c.name,c.referee_uid FROM assignments a JOIN campaigns c ON c.id=a.campaign_id '
        "WHERE a.character_id=? AND c.status='active'", (character_id,),
    ).fetchone()
    if row is None:
        return None
    return {'campaign_id': row['id'], 'campaign': row['name'],
            'is_referee': viewer_uid is not None and viewer_uid == row['referee_uid']}


def _text(value, label, maximum):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise CampaignError(400, f'{label} must contain between 1 and {maximum} characters.')
    return value.strip()


def _username(database, uid):
    """Members appear under their site-wide username (a denormalized copy)."""
    from aose.web.auth.usernames import username_for
    username = username_for(database, uid)
    if username is None:
        raise CampaignError(403, 'Choose a username first.')
    return username


def _campaign(row, uid):
    return {key: row[key] for key in ('id', 'name', 'status', 'revision', 'game')} | {
        'is_referee': row['referee_uid'] == uid,
        'ruleset': RuleSet.model_validate_json(row['ruleset']).model_dump(mode='json'),
        'rules_revision': row['rules_revision'],
        'strict_mode': bool(row['strict_mode']),
        'no_magic_shop': bool(row['no_magic_shop']),
        'magic_item_xp': bool(row['magic_item_xp']),
        'players_hire_own': bool(row['players_hire_own']),
        'xp_division': row['xp_division'],
        'monster_xp_timing': row['monster_xp_timing'],
    }


XP_DIVISIONS = ('book', 'per_fight')
MONSTER_XP_TIMINGS = ('town', 'immediate')


def _ruleset(value):
    try:
        return RuleSet() if value is None else RuleSet.model_validate(value).model_copy(deep=True)
    except ValueError as exc:
        raise CampaignError(400, 'Invalid campaign rules.') from exc


def _strict(value):
    if not isinstance(value, bool):
        raise CampaignError(400, 'Strict Mode must be on or off.')
    return value


def _no_magic_shop(value):
    if not isinstance(value, bool):
        raise CampaignError(400, 'The magic shop restriction must be on or off.')
    return value


def _magic_item_xp(value):
    if not isinstance(value, bool):
        raise CampaignError(400, 'XP for magic items must be on or off.')
    return value


def _players_hire_own(value):
    if not isinstance(value, bool):
        raise CampaignError(400, 'Players hiring their own retainers must be on or off.')
    return value


def _bump(conn, campaign_id):
    conn.execute('UPDATE campaigns SET revision=revision+1 WHERE id=?', (campaign_id,))


def _invalidate(conn, campaign_id):
    conn.execute('UPDATE invitations SET revoked=1 WHERE campaign_id=?', (campaign_id,))
    conn.execute('DELETE FROM award_previews WHERE campaign_id=?', (campaign_id,))
    conn.execute("UPDATE join_requests SET status='cancelled' WHERE campaign_id=? AND status='pending'", (campaign_id,))
    conn.execute("UPDATE nominations SET status='cancelled' WHERE campaign_id=? AND status='pending'", (campaign_id,))


def _assignment(conn, campaign_id, assignment_id):
    row = conn.execute(
        'SELECT a.*, ch.owner_uid, ch.spec, ch.revision '
        'FROM assignments a JOIN characters ch ON ch.id=a.character_id '
        'WHERE a.id=? AND a.campaign_id=?', (assignment_id, campaign_id),
    ).fetchone()
    if row is None:
        raise CampaignError(404, 'Character assignment not found.')
    return row


def _invitation(conn, token):
    if not isinstance(token, str) or not token or len(token) > 256:
        raise CampaignError(404, 'Invitation not found or expired.')
    row = conn.execute(
        'SELECT i.*, c.name, c.status, c.game FROM invitations i '
        'JOIN campaigns c ON c.id=i.campaign_id WHERE i.token_hash=?',
        (hashlib.sha256(token.encode()).hexdigest(),),
    ).fetchone()
    if row is None or row['revoked'] or row['expires_at'] <= time.time() or row['status'] != 'active':
        raise CampaignError(404, 'Invitation not found or expired.')
    return row


def _same_policy(a: RuleSet, b: RuleSet) -> bool:
    """Whether two rule policies are the same. ``content_sources`` is a set of
    ids: the form may post it in another order, which is not a rules change
    (it must not bump ``rules_revision`` or 409 in-flight drafts)."""
    def norm(rules):
        return rules.model_copy(update={'content_sources': sorted(set(rules.content_sources))})
    return norm(a) == norm(b)


class CampaignService:
    """A campaign plays one game (``campaigns.game``). ``games`` is the
    registry its data comes from; without one (lifecycle-only callers) no
    pins apply and nothing that needs game data can run."""

    def __init__(self, database, games: Games | None = None):
        self.database = database
        self.games = games
        ensure_schema(database)

    def _data(self, game_id):
        """The pack of a campaign's game; None without a registry."""
        if self.games is None:
            return None
        try:
            return self.games.get(game_id)
        except UnknownGameError:
            raise CampaignError(404, UNLOADED_GAME_MESSAGE) from None

    def _offers_magic_item_xp(self, game_id):
        """400 unless the game offers the XP for magic items rule (Dolmenwood
        doesn't); without a registry nothing is known, so nothing is refused."""
        data = self._data(game_id)
        if data is not None and not data.game.xp_awards.magic_item_xp:
            raise CampaignError(400, f'{data.game.name} has no XP for magic items.')

    def _closed_to_joins(self, game_id):
        """The reason a campaign takes no new players, or None: its game is
        off on this site (A100), so a new member could make no character.
        Without a registry nothing is known, so nothing is refused."""
        if self.games is None or self.games.is_available(game_id):
            return None
        return GAME_CLOSED_TO_JOINS_MESSAGE

    def game_of(self, campaign_id, uid):
        """The campaign's game id, for a member only (404 otherwise)."""
        with self.database.connect() as conn:
            return require_campaign(conn, campaign_id, uid)['game']

    def create(self, uid, name, ruleset=None, strict=False, no_magic_shop=False, magic_item_xp=False,
               game=None, players_hire_own=False):
        """A new campaign run by ``uid``. Its game is ``game``, else the game
        ``ruleset`` names (a passed ruleset, a dict included, always names
        one; the two must agree), else the default game. With a registry the
        rules get that game's pins (no ruleset: the default rules); without
        one they are stored as given."""
        name = _text(name, 'Campaign name', CAMPAIGN_NAME_MAX)
        display_name = _username(self.database, uid)
        given = None if ruleset is None else _ruleset(ruleset)
        if game is not None and given is not None and given.game != game:
            raise CampaignError(400, 'Campaign rules are for another game.')
        if self.games is None:
            rules = given if given is not None else _ruleset(None if game is None else {'game': game})
        else:
            game_id = game or (given.game if given is not None else self.games.default_id)
            if not self.games.is_available(game_id):
                raise CampaignError(404, NO_SUCH_GAME_MESSAGE)
            rules = apply_pins(given if given is not None else RuleSet(game=game_id),
                               self._data(game_id))
        strict = _strict(strict)
        no_magic_shop = _no_magic_shop(no_magic_shop)
        magic_item_xp = _magic_item_xp(magic_item_xp)
        if magic_item_xp:
            self._offers_magic_item_xp(rules.game)
        players_hire_own = _players_hire_own(players_hire_own)
        identity = uuid4().hex
        with self.database.transaction() as conn:
            refereed = conn.execute("SELECT COUNT(*) FROM campaigns WHERE referee_uid=?",
                                    (uid,)).fetchone()[0]
            if refereed >= max_campaigns():
                raise CampaignError(403, f"This account already runs {refereed} campaigns, the "
                                         "most one account can. Delete one to make room.")
            conn.execute("INSERT INTO campaigns(id,name,referee_uid,status,revision,ruleset,rules_revision,"
                         "strict_mode,no_magic_shop,magic_item_xp,game,players_hire_own) "
                         "VALUES(?,?,?,'active',1,?,1,?,?,?,?,?)",
                         (identity, name, uid, rules.model_dump_json(), int(strict), int(no_magic_shop),
                          int(magic_item_xp), rules.game, int(players_hire_own)))
            conn.execute('INSERT INTO members(campaign_id,uid,display_name,id) VALUES(?,?,?,?)',
                         (identity, uid, display_name, uuid4().hex))
            return _campaign(require_campaign(conn, identity, uid), uid)

    def update_rules(self, campaign_id, uid, ruleset, expected_revision=None):
        """Apply GM policy atomically, preserving existing selections via policy.
        The rules stay in the campaign's game; with a registry they get its
        pins, and its data re-derives each character's effective rules."""
        with self.database.transaction() as conn:
            campaign = require_active(require_campaign(conn, campaign_id, uid, referee=True))
            rules = _ruleset(ruleset)
            if expected_revision is not None and expected_revision != campaign['rules_revision']:
                raise CampaignError(409, 'Campaign rules changed. Refresh the rules before saving.')
            if rules.game != campaign['game']:
                raise CampaignError(400, "Campaign rules can't change game.")
            game_data = self._data(campaign['game'])
            if game_data is not None:
                rules = apply_pins(rules, game_data)
            if _same_policy(rules, RuleSet.model_validate_json(campaign['ruleset'])):
                return _campaign(campaign, uid)
            characters = conn.execute(
                'SELECT ch.id,ch.spec,a.id AS assignment_id,a.grandfathered_items FROM assignments a '
                'JOIN characters ch ON ch.id=a.character_id WHERE a.campaign_id=?', (campaign_id,),
            ).fetchall()
            if characters and game_data is None:
                raise CampaignError(400, 'Game data is required to update existing campaign characters.')
            if characters:
                from .policy import derive_effective_rules, grandfather_equipment_ids
                # Full dumps: a rule left out of an ordinary dump while off
                # (OmitWhen) is still an override when the two sides differ.
                base = full_dump(rules, mode='json')
                old_campaign_rules = RuleSet.model_validate_json(campaign['ruleset'])
                for row in characters:
                    spec = CharacterSpec.model_validate_json(row['spec'])
                    effective = derive_effective_rules(spec, spec.ruleset, rules, game_data)
                    equipment_ids = grandfather_equipment_ids(spec, old_campaign_rules, rules,
                        json.loads(row['grandfathered_items']), game_data)
                    overrides = {key: value for key, value
                                 in full_dump(effective, mode='json').items()
                                 if value != base[key]}
                    spec.ruleset = effective
                    conn.execute('UPDATE characters SET spec=?,revision=revision+1 WHERE id=?',
                                 (spec.model_dump_json(), row['id']))
                    conn.execute('UPDATE assignments SET rules_overrides=?,grandfathered_items=? WHERE id=?',
                                 (json.dumps(overrides, sort_keys=True), json.dumps(equipment_ids), row['assignment_id']))
            conn.execute('UPDATE campaigns SET ruleset=?,rules_revision=rules_revision+1,revision=revision+1 WHERE id=?',
                         (rules.model_dump_json(), campaign_id))
            conn.execute('DELETE FROM award_previews WHERE campaign_id=?', (campaign_id,))
            return _campaign(require_campaign(conn, campaign_id, uid), uid)

    def creation_rules(self, campaign_id, uid):
        """Read the current campaign policy for a newly bound wizard draft."""
        with read_snapshot(self.database) as conn:
            campaign = require_active(require_campaign(conn, campaign_id, uid))
            return {'id': campaign['id'], 'name': campaign['name'], 'game': campaign['game'],
                    'ruleset': RuleSet.model_validate_json(campaign['ruleset']),
                    'rules_revision': campaign['rules_revision'],
                    'strict_mode': bool(campaign['strict_mode']),
                    'no_magic_shop': bool(campaign['no_magic_shop']),
                    'is_referee': campaign['referee_uid'] == uid}

    # ── Strict Mode: a live restriction on the whole campaign ──────────────
    # Not a rule: it is never part of a RuleSet, so changing it doesn't bump
    # rules_revision, invalidate in-flight drafts or touch rules_overrides.
    # Every character in an *active* campaign reads it live; everything else
    # (no campaign, archived campaign, local mode) is never strict.

    def strict_for_campaign(self, campaign_id):
        with self.database.connect() as conn:
            row = conn.execute("SELECT strict_mode FROM campaigns WHERE id=? AND status='active'",
                               (campaign_id,)).fetchone()
        return bool(row and row['strict_mode'])

    def in_campaign_for_character(self, character_id) -> bool:
        """Whether the character is assigned to an active campaign."""
        with self.database.connect() as conn:
            row = conn.execute(
                'SELECT 1 FROM assignments a JOIN campaigns c ON c.id=a.campaign_id '
                "WHERE a.character_id=? AND c.status='active'", (character_id,),
            ).fetchone()
        return row is not None

    def strict_for_character(self, character_id):
        with self.database.connect() as conn:
            row = conn.execute(
                'SELECT c.strict_mode FROM assignments a JOIN campaigns c ON c.id=a.campaign_id '
                "WHERE a.character_id=? AND c.status='active'", (character_id,),
            ).fetchone()
        return bool(row and row['strict_mode'])

    def set_strict(self, campaign_id, uid, strict):
        """GM only. Live for every campaign character from its next request."""
        strict = _strict(strict)
        with self.database.transaction() as conn:
            campaign = require_active(require_campaign(conn, campaign_id, uid, referee=True))
            if bool(campaign['strict_mode']) != strict:
                conn.execute('UPDATE campaigns SET strict_mode=? WHERE id=?', (int(strict), campaign_id))
        return {'id': campaign_id, 'strict_mode': strict}

    # ── No magic in the shop: the same kind of live campaign restriction ────
    # When on, a campaign character's sheet shop offers no magic items,
    # enchanted items, spell books or scrolls (buy or add): magic arrives only
    # through GM awards. Outside an active campaign the shop is unrestricted.

    def magic_shop_closed_for_character(self, character_id):
        with self.database.connect() as conn:
            row = conn.execute(
                'SELECT c.no_magic_shop FROM assignments a JOIN campaigns c ON c.id=a.campaign_id '
                "WHERE a.character_id=? AND c.status='active'", (character_id,),
            ).fetchone()
        return bool(row and row['no_magic_shop'])

    def set_no_magic_shop(self, campaign_id, uid, closed):
        """GM only. Live for every campaign character from its next request."""
        closed = _no_magic_shop(closed)
        with self.database.transaction() as conn:
            campaign = require_active(require_campaign(conn, campaign_id, uid, referee=True))
            if bool(campaign['no_magic_shop']) != closed:
                conn.execute('UPDATE campaigns SET no_magic_shop=? WHERE id=?', (int(closed), campaign_id))
        return {'id': campaign_id, 'no_magic_shop': closed}

    # ── XP for magic items (optional rule, Referee's Tome p11) ─────────────
    # A referee's award setting, not a character rule: it only decides whether
    # magic items in a treasure haul count toward its XP when it is returned.

    def set_magic_item_xp(self, campaign_id, uid, enabled):
        enabled = _magic_item_xp(enabled)
        with self.database.transaction() as conn:
            campaign = require_active(require_campaign(conn, campaign_id, uid, referee=True))
            if enabled:
                self._offers_magic_item_xp(campaign['game'])
            if bool(campaign['magic_item_xp']) != enabled:
                conn.execute('UPDATE campaigns SET magic_item_xp=? WHERE id=?', (int(enabled), campaign_id))
        return {'id': campaign_id, 'magic_item_xp': enabled}

    # ── Session flow (spec 2026-12-14-session-xp-flow): how Back in town
    # divides the party's XP and when Monster XP is paid. Referee settings.

    def set_xp_division(self, campaign_id, uid, division):
        if division not in XP_DIVISIONS:
            raise CampaignError(400, 'Choose how XP is divided: by the book or per fight.')
        with self.database.transaction() as conn:
            campaign = require_active(require_campaign(conn, campaign_id, uid, referee=True))
            if campaign['xp_division'] != division:
                conn.execute('UPDATE campaigns SET xp_division=? WHERE id=?', (division, campaign_id))
        return {'id': campaign_id, 'xp_division': division}

    def set_monster_xp_timing(self, campaign_id, uid, timing):
        if timing not in MONSTER_XP_TIMINGS:
            raise CampaignError(400, 'Choose when Monster XP is paid: back in town or at once.')
        with self.database.transaction() as conn:
            campaign = require_active(require_campaign(conn, campaign_id, uid, referee=True))
            if campaign['monster_xp_timing'] != timing:
                conn.execute('UPDATE campaigns SET monster_xp_timing=? WHERE id=?', (timing, campaign_id))
        return {'id': campaign_id, 'monster_xp_timing': timing}

    # ── Players hire their own retainers (spec 2026-12-11-hireable-characters)
    # Whether a player may hire their own for-hire characters into their
    # campaign characters. The referee's Retainers for hire are always open.

    def set_players_hire_own(self, campaign_id, uid, enabled):
        enabled = _players_hire_own(enabled)
        with self.database.transaction() as conn:
            campaign = require_active(require_campaign(conn, campaign_id, uid, referee=True))
            if bool(campaign['players_hire_own']) != enabled:
                conn.execute('UPDATE campaigns SET players_hire_own=? WHERE id=?', (int(enabled), campaign_id))
        return {'id': campaign_id, 'players_hire_own': enabled}

    def complete_creation(self, conn, campaign_id, uid, character_id, expected_rules_revision):
        """Internal wizard completion hook; never expose arbitrary attachment.

        The wizard creates the immutable character identity in this same unit of
        work. Any rejected policy or membership check rolls both writes back.
        """
        if not conn.in_transaction:
            raise RuntimeError('Campaign character creation requires a transaction.')
        campaign = require_active(require_campaign(conn, campaign_id, uid))
        if expected_rules_revision != campaign['rules_revision']:
            raise CampaignError(409, 'Campaign rules changed. Restart creation using the current rules.')
        character = conn.execute('SELECT * FROM characters WHERE id=? AND owner_uid=?', (character_id, uid)).fetchone()
        if character is None:
            raise CampaignError(404, 'Character not found.')
        spec = CharacterSpec.model_validate_json(character['spec'])
        if spec.ruleset != RuleSet.model_validate_json(campaign['ruleset']):
            raise CampaignError(409, 'This character was not created with the campaign rules.')
        data = self._data(campaign['game'])
        if data is None:
            raise CampaignError(400, 'Game data is required to validate a new campaign character.')
        from .content import CampaignContentError, validate_campaign_creation
        try:
            validate_campaign_creation(spec, RuleSet.model_validate_json(campaign['ruleset']), data)
        except CampaignContentError as exc:
            raise CampaignError(403, str(exc)) from exc
        identity = uuid4().hex
        try:
            conn.execute('INSERT INTO assignments(id,campaign_id,character_id,peer_shared,rules_overrides) VALUES(?,?,?,0,?)',
                         (identity, campaign_id, character_id, '{}'))
        except sqlite3.IntegrityError as exc:
            raise CampaignError(409, 'This character is already assigned to a campaign.') from exc
        _bump(conn, campaign_id)
        return {'id': identity, 'peer_shared': False, 'name': spec.name}

    def list_for(self, uid):
        """The user's campaigns. ``available``: its game is offered here (no
        registry: every game is), else the list offers its exits. ``loaded``:
        its game's pack is loaded, so its page still opens (A89) and the list
        links to it; without the pack it has no page."""
        with self.database.connect() as conn:
            rows = conn.execute('SELECT c.* FROM campaigns c JOIN members m ON m.campaign_id=c.id '
                                'WHERE m.uid=? ORDER BY c.status,c.name,c.id', (uid,)).fetchall()
            return [{**_campaign(row, uid),
                     'available': self.games is None or self.games.is_available(row['game']),
                     'loaded': self.games is None or self.games.is_loaded(row['game'])}
                    for row in rows]

    def detail(self, campaign_id, uid):
        with read_snapshot(self.database) as conn:
            campaign = require_campaign(conn, campaign_id, uid)
            is_referee = campaign['referee_uid'] == uid
            members = [
                {'id': row['id'], 'name': row['display_name'], 'display_name': row['display_name'],
                 'is_self': row['uid'] == uid, 'is_referee': row['uid'] == campaign['referee_uid']}
                for row in conn.execute('SELECT * FROM members WHERE campaign_id=? ORDER BY display_name,id', (campaign_id,))
            ]
            assignments = []
            if campaign['status'] == 'active':
                rows = conn.execute(
                    'SELECT a.*,ch.owner_uid,ch.spec,ch.revision,m.display_name FROM assignments a '
                    'JOIN characters ch ON ch.id=a.character_id '
                    'JOIN members m ON m.campaign_id=a.campaign_id AND m.uid=ch.owner_uid '
                    'WHERE a.campaign_id=? ORDER BY m.display_name,a.id', (campaign_id,),
                ).fetchall()
                for row in rows:
                    spec = CharacterSpec.model_validate_json(row['spec'])
                    is_owner = row['owner_uid'] == uid
                    can_view = is_owner or is_referee or bool(row['peer_shared'])
                    entry = {'id': row['id'], 'name': spec.name, 'display_name': row['display_name'],
                             'can_view': can_view, 'can_manage': is_referee,
                             'is_owner': is_owner, 'peer_shared': bool(row['peer_shared'])}
                    if can_view:
                        entry.update(revision=row['revision'], spec=campaign_spec(spec),
                                     rules_overrides=json.loads(row['rules_overrides']))
                    assignments.append(entry)
            requests = []
            invitations = []
            if is_referee:
                requests = [dict(row) for row in conn.execute(
                    "SELECT id,display_name,status FROM join_requests WHERE campaign_id=? AND status='pending' ORDER BY rowid",
                    (campaign_id,),
                )]
                invitations = [{**dict(row), 'revoked': bool(row['revoked'])} for row in conn.execute(
                    'SELECT id,expires_at,revoked FROM invitations WHERE campaign_id=? ORDER BY rowid DESC', (campaign_id,),
                )]
            nominations = [
                {'id': row['id'], 'display_name': row['display_name'], 'expires_at': row['expires_at'],
                 'status': row['status'], 'can_respond': row['nominee_uid'] == uid and row['expires_at'] > time.time()}
                for row in conn.execute(
                    "SELECT n.*,m.display_name FROM nominations n JOIN members m "
                    "ON m.campaign_id=n.campaign_id AND m.uid=n.nominee_uid "
                    "WHERE n.campaign_id=? AND n.status='pending'", (campaign_id,),
                )
            ]
            return {'campaign': _campaign(campaign, uid), 'members': members, 'assignments': assignments,
                    'join_requests': requests, 'nominations': nominations, 'invitations': invitations,
                    'closed_to_joins': self._closed_to_joins(campaign['game'])}

    def own_characters(self, uid):
        with self.database.connect() as conn:
            characters = [
                {'id': row['id'], 'name': CharacterSpec.model_validate_json(row['spec']).name,
                 'revision': row['revision'], 'assigned': row['assignment_id'] is not None}
                for row in conn.execute('SELECT ch.*,a.id AS assignment_id FROM characters ch '
                                        'LEFT JOIN assignments a ON a.character_id=ch.id WHERE ch.owner_uid=?',
                                        (uid,))
            ]
        return sorted(characters, key=lambda c: (c['name'].casefold(), c['id']))

    def invite(self, campaign_id, uid):
        token = secrets.token_urlsafe(32)
        invitation = {'id': uuid4().hex, 'token': token, 'expires_at': int(time.time()) + INVITATION_LIFETIME}
        with self.database.transaction() as conn:
            require_active(require_campaign(conn, campaign_id, uid, referee=True))
            conn.execute('INSERT INTO invitations(id,campaign_id,token_hash,expires_at,revoked) VALUES(?,?,?,?,0)',
                         (invitation['id'], campaign_id, hashlib.sha256(token.encode()).hexdigest(), invitation['expires_at']))
        return invitation

    def revoke_invitation(self, campaign_id, uid, invitation_id):
        with self.database.transaction() as conn:
            require_active(require_campaign(conn, campaign_id, uid, referee=True))
            result = conn.execute('UPDATE invitations SET revoked=1 WHERE id=? AND campaign_id=?', (invitation_id, campaign_id))
            if not result.rowcount:
                raise CampaignError(404, 'Invitation not found.')

    def invitation(self, token, uid):
        with read_snapshot(self.database) as conn:
            invitation = _invitation(conn, token)
            membership = conn.execute('SELECT 1 FROM members WHERE campaign_id=? AND uid=?',
                                      (invitation['campaign_id'], uid)).fetchone()
            pending = conn.execute("SELECT 1 FROM join_requests WHERE campaign_id=? AND uid=? AND status='pending'",
                                   (invitation['campaign_id'], uid)).fetchone()
            return {'campaign': {'id': invitation['campaign_id'], 'name': invitation['name'], 'status': invitation['status']},
                    'already_member': membership is not None, 'requested': pending is not None,
                    'expires_at': invitation['expires_at'],
                    'closed_reason': self._closed_to_joins(invitation['game'])}

    def request_join(self, token, uid):
        display_name = _username(self.database, uid)
        with self.database.transaction() as conn:
            invitation = _invitation(conn, token)
            campaign_id = invitation['campaign_id']
            if conn.execute('SELECT 1 FROM members WHERE campaign_id=? AND uid=?', (campaign_id, uid)).fetchone():
                raise CampaignError(409, 'You are already a member of this campaign.')
            request = conn.execute("SELECT id,status FROM join_requests WHERE campaign_id=? AND uid=? AND status='pending'",
                                   (campaign_id, uid)).fetchone()
            if request:
                return dict(request)
            if reason := self._closed_to_joins(invitation['game']):
                raise CampaignError(409, reason)
            identity = uuid4().hex
            conn.execute("INSERT INTO join_requests(id,campaign_id,uid,display_name,status) VALUES(?,?,?,?,'pending')",
                         (identity, campaign_id, uid, display_name))
            return {'id': identity, 'status': 'pending'}

    def review_join(self, campaign_id, uid, request_id, approve):
        with self.database.transaction() as conn:
            campaign = require_active(require_campaign(conn, campaign_id, uid, referee=True))
            request = conn.execute('SELECT * FROM join_requests WHERE id=? AND campaign_id=?', (request_id, campaign_id)).fetchone()
            if request is None:
                raise CampaignError(404, 'Join request not found.')
            if request['status'] != 'pending':
                raise CampaignError(409, 'This join request has already been reviewed.')
            if approve and (reason := self._closed_to_joins(campaign['game'])):
                raise CampaignError(409, reason)
            status = 'approved' if approve else 'declined'
            conn.execute('UPDATE join_requests SET status=? WHERE id=?', (status, request_id))
            if approve:
                conn.execute('INSERT INTO members(campaign_id,uid,display_name,id) VALUES(?,?,?,?)',
                             (campaign_id, request['uid'], request['display_name'], uuid4().hex))
                _bump(conn, campaign_id)
            return {'id': request_id, 'status': status}

    def assign(self, campaign_id, uid, character_id):
        """Existing characters cannot join a campaign; use its creation wizard."""
        with read_snapshot(self.database) as conn:
            require_active(require_campaign(conn, campaign_id, uid))
            raise CampaignError(403, 'Create a new character for this campaign. Existing characters cannot be added.')

    def set_sharing(self, campaign_id, uid, assignment_id, shared):
        if not isinstance(shared, bool):
            raise CampaignError(400, 'Sharing must be enabled or disabled.')
        with self.database.transaction() as conn:
            require_active(require_campaign(conn, campaign_id, uid))
            assignment = _assignment(conn, campaign_id, assignment_id)
            if assignment['owner_uid'] != uid:
                raise CampaignError(403, 'Only the character owner can change sharing.')
            if bool(assignment['peer_shared']) != shared:
                conn.execute('UPDATE assignments SET peer_shared=? WHERE id=?', (int(shared), assignment_id))
                _bump(conn, campaign_id)
            return {'id': assignment_id, 'peer_shared': shared}

    # ── The referee's grant-roll modifier (DPB p92 Rune Granted, A83) ──────
    # Under Strict Mode the player rolls without choosing a modifier; the roll
    # uses this one, which the referee sets per character (-2 to +2).

    def set_grant_roll_modifier(self, campaign_id, uid, assignment_id, modifier):
        if isinstance(modifier, bool) or not isinstance(modifier, int) or not -2 <= modifier <= 2:
            raise CampaignError(400, 'The modifier runs from −2 to +2.')
        with self.database.transaction() as conn:
            campaign = require_active(require_campaign(conn, campaign_id, uid, referee=True))
            assignment = _assignment(conn, campaign_id, assignment_id)
            # Only a character whose classes make grant rolls takes one (the
            # page offers the select only then); without a registry nothing
            # is known, so nothing is refused.
            data = self._data(campaign['game'])
            if data is not None:
                spec = CharacterSpec.model_validate_json(assignment['spec'])
                if not any(cls.grant_rolls for entry in spec.classes
                           if (cls := data.classes.get(entry.class_id))):
                    raise CampaignError(400, f'{spec.name} makes no grant rolls.')
            if assignment['grant_roll_modifier'] != modifier:
                conn.execute('UPDATE assignments SET grant_roll_modifier=? WHERE id=?',
                             (modifier, assignment_id))
                _bump(conn, campaign_id)
            return {'id': assignment_id, 'grant_roll_modifier': modifier}

    def grant_roll_modifier_for_character(self, character_id) -> int:
        """The referee's modifier for the character's active campaign, else 0."""
        with self.database.connect() as conn:
            row = conn.execute(
                'SELECT a.grant_roll_modifier FROM assignments a JOIN campaigns c ON c.id=a.campaign_id '
                "WHERE a.character_id=? AND c.status='active'", (character_id,),
            ).fetchone()
        return int(row['grant_roll_modifier']) if row else 0

    def withdraw(self, campaign_id, uid, assignment_id):
        with self.database.transaction() as conn:
            campaign = require_active(require_campaign(conn, campaign_id, uid))
            assignment = _assignment(conn, campaign_id, assignment_id)
            if assignment['owner_uid'] != uid and campaign['referee_uid'] != uid:
                raise CampaignError(403, 'Only the owner or referee can withdraw this character.')
            self._release_retainers(conn, campaign_id, [assignment['character_id']])
            conn.execute('DELETE FROM assignments WHERE id=?', (assignment_id,))

    def remove_member(self, campaign_id, uid, member_uid):
        """The historical parameter name denotes an opaque membership ID."""
        with self.database.transaction() as conn:
            campaign = require_active(require_campaign(conn, campaign_id, uid, referee=True))
            member = conn.execute('SELECT * FROM members WHERE campaign_id=? AND id=?', (campaign_id, member_uid)).fetchone()
            if member is None:
                raise CampaignError(404, 'Member not found.')
            if member['uid'] == campaign['referee_uid']:
                raise CampaignError(409, 'Hand over or archive the campaign before leaving.')
            self._remove_member(conn, campaign_id, member['uid'])

    def _remove_member(self, conn, campaign_id, member_uid):
        self._release_retainers(conn, campaign_id, [row[0] for row in conn.execute(
            'SELECT a.character_id FROM assignments a JOIN characters ch ON ch.id=a.character_id '
            'WHERE a.campaign_id=? AND ch.owner_uid=?', (campaign_id, member_uid))])
        conn.execute('DELETE FROM assignments WHERE campaign_id=? AND character_id IN '
                     '(SELECT id FROM characters WHERE owner_uid=?)', (campaign_id, member_uid))
        conn.execute('DELETE FROM members WHERE campaign_id=? AND uid=?', (campaign_id, member_uid))
        conn.execute("UPDATE nominations SET status='cancelled' WHERE campaign_id=? AND nominee_uid=? AND status='pending'",
                     (campaign_id, member_uid))
        _bump(conn, campaign_id)

    def _release_retainers(self, conn, campaign_id, character_ids):
        """Characters leaving the campaign give back the retainers they hired
        from its Retainers for hire (spec 2026-12-11-hireable-characters)."""
        from .retainer_pool import RetainerPoolService
        # Releasing reads no game data (the working copy goes home as it is), so
        # it also runs for a campaign whose game is off.
        RetainerPoolService(self.database).release_for(conn, campaign_id, character_ids)

    def leave(self, campaign_id, uid):
        with self.database.transaction() as conn:
            campaign = require_campaign(conn, campaign_id, uid)
            if campaign['status'] == 'active' and campaign['referee_uid'] == uid:
                raise CampaignError(409, 'Hand over or archive the campaign before leaving.')
            self._remove_member(conn, campaign_id, uid)

    def nominate(self, campaign_id, uid, member_uid):
        with self.database.transaction() as conn:
            campaign = require_active(require_campaign(conn, campaign_id, uid, referee=True))
            member = conn.execute('SELECT * FROM members WHERE campaign_id=? AND id=?', (campaign_id, member_uid)).fetchone()
            if member is None:
                raise CampaignError(404, 'Member not found.')
            if member['uid'] == campaign['referee_uid']:
                raise CampaignError(409, 'Choose another campaign member.')
            conn.execute("UPDATE nominations SET status='cancelled' WHERE campaign_id=? AND status='pending'", (campaign_id,))
            identity, expiry = uuid4().hex, int(time.time()) + NOMINATION_LIFETIME
            conn.execute("INSERT INTO nominations(id,campaign_id,nominee_uid,expires_at,status) VALUES(?,?,?,?,'pending')",
                         (identity, campaign_id, member['uid'], expiry))
            return {'id': identity, 'display_name': member['display_name'], 'expires_at': expiry, 'status': 'pending'}

    def respond_nomination(self, campaign_id, uid, nomination_id, accept):
        with self.database.transaction() as conn:
            require_active(require_campaign(conn, campaign_id, uid))
            nomination = conn.execute('SELECT * FROM nominations WHERE id=? AND campaign_id=?', (nomination_id, campaign_id)).fetchone()
            if nomination is None:
                raise CampaignError(404, 'Nomination not found.')
            if nomination['nominee_uid'] != uid:
                raise CampaignError(403, 'Only the nominated member can respond.')
            if nomination['status'] != 'pending' or nomination['expires_at'] <= time.time():
                raise CampaignError(409, 'This nomination has expired or is no longer pending.')
            status = 'accepted' if accept else 'declined'
            conn.execute('UPDATE nominations SET status=? WHERE id=?', (status, nomination_id))
            if accept:
                conn.execute('UPDATE campaigns SET referee_uid=?,revision=revision+1 WHERE id=?', (uid, campaign_id))
                _invalidate(conn, campaign_id)
                from .retainer_pool import RetainerPoolService
                RetainerPoolService.hand_over(conn, campaign_id, uid)
            return {'id': nomination_id, 'status': status}

    def cancel_nomination(self, campaign_id, uid, nomination_id):
        with self.database.transaction() as conn:
            require_active(require_campaign(conn, campaign_id, uid, referee=True))
            nomination = conn.execute('SELECT * FROM nominations WHERE id=? AND campaign_id=?', (nomination_id, campaign_id)).fetchone()
            if nomination is None:
                raise CampaignError(404, 'Nomination not found.')
            if nomination['status'] != 'pending':
                raise CampaignError(409, 'This nomination is no longer pending.')
            conn.execute("UPDATE nominations SET status='cancelled' WHERE id=?", (nomination_id,))

    def rename(self, campaign_id, uid, name):
        name = _text(name, 'Campaign name', CAMPAIGN_NAME_MAX)
        with self.database.transaction() as conn:
            require_active(require_campaign(conn, campaign_id, uid, referee=True))
            conn.execute('UPDATE campaigns SET name=? WHERE id=?', (name, campaign_id))
            _bump(conn, campaign_id)
        return {'id': campaign_id, 'name': name}

    def archive(self, campaign_id, uid):
        with self.database.transaction() as conn:
            require_active(require_campaign(conn, campaign_id, uid, referee=True))
            _invalidate(conn, campaign_id)
            conn.execute('DELETE FROM assignments WHERE campaign_id=?', (campaign_id,))
            conn.execute("UPDATE campaigns SET status='archived',revision=revision+1 WHERE id=?", (campaign_id,))

    def sheet(self, campaign_id, uid, assignment_id):
        with read_snapshot(self.database) as conn:
            campaign = require_active(require_campaign(conn, campaign_id, uid))
            assignment = _assignment(conn, campaign_id, assignment_id)
            is_owner = assignment['owner_uid'] == uid
            is_referee = campaign['referee_uid'] == uid
            if not (is_owner or is_referee or assignment['peer_shared']):
                raise CampaignError(403, 'This character is not shared with other players.')
            spec = campaign_spec(CharacterSpec.model_validate_json(assignment['spec']))
            return {'spec': spec,
                    'assignment': {'id': assignment_id, 'peer_shared': bool(assignment['peer_shared']),
                                   'is_owner': is_owner, 'can_manage': is_referee, 'can_view': True,
                                   'rules_overrides': json.loads(assignment['rules_overrides'])},
                    'character': {'id': assignment['character_id'], 'name': spec.name, 'revision': assignment['revision']}}
