"""Which game a host serves (``AOSE_SITES``), and each request's game registry.

``AOSE_SITES`` maps host names to games, for example
``ose-builder.example=ose,dolmenwood-builder.example=dolmenwood``. With it
set, each host offers only its own game, and any other host gets a 404
(except ``/healthz`` and ``/robots.txt``, which the container's health check
and crawlers reach by any name). Unset, there is no host check and the app
offers the games ``AOSE_GAMES`` names, as before.

A host may end ``:public`` (``builder.example=ose:public``): a public site.
It always serves the public view of its game (aose/data/public.py), whatever
the signed-in user's tier, and lets public-tier accounts in even without
``AOSE_PUBLIC_TIER``. Once any site is public, the other sites are full-only:
a public-tier account can't sign in to them or use them (:func:`view_for`).

Separately from the host, signed-in requests see only the game packs their
grant covers (:class:`aose.characters.access.Access`): :func:`registry_for`
builds the per-request registry that :func:`aose.web.game_context.request_games`
returns, so a pack the user may not reach can't be loaded by any route.
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping

from aose.data.games import Games

SITES_ENV = "AOSE_SITES"
# Paths every host answers, before the host check.
HOSTLESS_PATHS = ("/healthz", "/robots.txt")
PUBLIC_VIEW = "public"
_HOST_RE = re.compile(r"^(\*\.)?[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$")


class CrossSiteRedirect(Exception):
    """Answered with a 303 to the host that serves the subject's game."""

    def __init__(self, url: str) -> None:
        super().__init__(url)
        self.url = url


def other_site_url(request, game_id: str) -> str | None:
    """The same path on the host serving ``game_id``, when that's another site."""
    sites = getattr(request.app.state, "sites", None) or {}
    here = getattr(request.state, "site_game", None)
    if not sites or here is None or here == game_id:
        return None
    host = host_for_game(sites, game_id, getattr(request.app.state, "public_sites", ()))
    if host is None:
        return None
    query = f"?{request.url.query}" if request.url.query else ""
    return f"https://{host}{request.url.path}{query}"


class SitesError(ValueError):
    """``AOSE_SITES`` is malformed or names a game with no pack."""


def parse_sites(value: str, games: Games) -> dict[str, str]:
    """``{host: game id}`` from ``AOSE_SITES``. A host may start with ``*.``
    to match any subdomain (for local use, such as ``*.ose.localhost``), and
    may end ``:public`` (see :func:`public_sites`)."""
    sites: dict[str, str] = {}
    for part in (value or "").split(","):
        part = part.strip()
        if not part:
            continue
        host, sep, game_id = part.partition("=")
        host, game_id = host.strip().lower(), game_id.strip()
        game_id, colon, view = game_id.partition(":")
        if colon and view != PUBLIC_VIEW:
            raise SitesError(f"{SITES_ENV}: {part!r}: the only view a site can name is "
                             f"{PUBLIC_VIEW!r}")
        if not sep or not host or not game_id:
            raise SitesError(f"{SITES_ENV}: expected host=game, got {part!r}")
        if not _HOST_RE.match(host):
            raise SitesError(f"{SITES_ENV}: {host!r} is not a host name")
        if not games.is_loaded(game_id):
            raise SitesError(f"{SITES_ENV}: {host!r} names game {game_id!r}, which has no pack")
        if host in sites:
            raise SitesError(f"{SITES_ENV}: {host!r} is listed twice")
        sites[host] = game_id
    return sites


def public_sites(value: str) -> frozenset[str]:
    """The hosts (as :func:`parse_sites` keys them) that ``AOSE_SITES`` marks
    ``:public``. Call after :func:`parse_sites` has validated ``value``."""
    hosts = set()
    for part in (value or "").split(","):
        host, _, game_id = part.partition("=")
        if game_id.strip().partition(":")[2] == PUBLIC_VIEW:
            hosts.add(host.strip().lower())
    return frozenset(hosts)


def sites_from_env(games: Games) -> dict[str, str]:
    return parse_sites(os.environ.get(SITES_ENV, ""), games)


def public_sites_from_env() -> frozenset[str]:
    return public_sites(os.environ.get(SITES_ENV, ""))


def request_host(headers: Mapping[str, str]) -> str:
    """The request's ``Host`` without port, lowercased (never X-Forwarded-Host)."""
    host = (headers.get("host") or "").strip().lower()
    if host.startswith("["):  # [::1]:8000
        return host[: host.find("]") + 1] if "]" in host else host
    return host.rsplit(":", 1)[0] if ":" in host else host


def site_key(sites: Mapping[str, str], host: str) -> str | None:
    """The ``sites`` entry ``host`` matches (itself or a wildcard), or ``None``."""
    if host in sites:
        return host
    # The longest matching wildcard wins (*.dolmenwood.localhost before *.localhost).
    for pattern in sorted((p for p in sites if p.startswith("*.")), key=len, reverse=True):
        if host.endswith(pattern[1:]):
            return pattern
    return None


def site_game(sites: Mapping[str, str], host: str) -> str | None:
    """The game ``host`` serves, or ``None`` when it isn't a site."""
    key = site_key(sites, host)
    return sites[key] if key is not None else None


def host_for_game(sites: Mapping[str, str], game_id: str,
                  public: frozenset[str] | tuple = ()) -> str | None:
    """The first exact host serving ``game_id`` (for cross-site redirects),
    preferring a full site to a ``public`` one: someone sent across from
    another site is signed in to a full view there."""
    hosts = [h for h, served in sites.items() if served == game_id and not h.startswith("*.")]
    hosts.sort(key=lambda h: h in public)
    return hosts[0] if hosts else None


def view_for(tier: str, *, site_public: bool, full_only: bool,
             public_tier_on: bool) -> bool | None:
    """Whether an account of ``tier`` sees the public view on this site
    (``True``), the full view (``False``), or may not use it (``None``).

    A public site shows everyone the public view. Elsewhere a public-tier
    account needs ``AOSE_PUBLIC_TIER`` and a site that isn't ``full_only``
    (once any site is public, the others are).
    """
    if site_public:
        return True
    if tier == "public":
        return True if public_tier_on and not full_only else None
    return False


def registry_for(games: Games, allowed: set[str] | frozenset[str] | None,
                 site: str | None, *, public: bool = False) -> Games | None:
    """The registry one request may use, or ``None`` when the user may not
    use this site at all.

    With a site, only the site's game. Without, every loaded pack, as before
    (a switched-off game's characters and campaigns keep their pages and exits),
    with the site's available games offered. Either way narrowed to the
    ``allowed`` packs of the user's grant (``None``: no narrowing, auth off),
    so a pack outside the grant can't be loaded by any route.

    ``public``: the user has the public tier, so the registry is the public
    view (aose/data/public.py): only public packs, with closed text replaced
    and private sources gone.
    """
    if public:
        games = games.public_registry()
        if games is None:
            return None
        if site is not None and not games.is_loaded(site):
            return None
    if site is not None:
        packs, available = [site], [site]
    else:
        packs, available = list(games.loaded_ids), list(games.available_ids)
    if allowed is not None and "*" not in allowed:
        packs = [g for g in packs if g in allowed]
        available = [g for g in available if g in allowed]
    if not available:
        return None
    return games.subset(packs, available)
