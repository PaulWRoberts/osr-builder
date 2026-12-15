"""Environment loader for auth config (GCIP web SDK + emulator detection)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from aose.web.auth.identity import normalise_email


@dataclass(frozen=True)
class AuthConfig:
    """Immutable Firebase/GCIP auth configuration loaded from environment variables."""

    session_secret: str
    whitelist_path: Path
    users_root: Path
    firebase_project_id: str
    firebase_api_key: str
    firebase_auth_domain: str
    use_emulator: bool
    emulator_host: str
    cookie_secure: bool
    # Local-only ``/dev/login`` (see aose/web/auth/dev_login.py). Never on in a
    # deployment: ``from_env`` refuses it unless cookies are also insecure.
    dev_login: bool = False
    # Always admins with every pack (aose.characters.access), whatever the
    # access table says, so the owner can't lock themselves out.
    admin_emails: frozenset[str] = frozenset()
    # AOSE_PUBLIC_TIER=1 lets public-tier grants in, to the safe view
    # (aose/data/public.py). Off, a public grant is treated as no grant.
    public_tier: bool = False
    # AOSE_PUBLIC_OPEN=1 (with AOSE_PUBLIC_TIER=1) lets any verified Google
    # account in to the safe view, with no grant: open sign-up for the public
    # tier. A grant still wins (full access, or packs and admin as granted).
    public_open: bool = False

    @staticmethod
    def from_env(project_root: Path) -> "AuthConfig | None":
        """Return a config when ``AOSE_AUTH`` is truthy, else ``None`` (auth off).

        Args:
            project_root: Root directory for relative paths (whitelist_path, users_root).

        Returns:
            AuthConfig if AOSE_AUTH is "1", "true", or "yes"; None otherwise.
        """
        if os.environ.get("AOSE_AUTH", "").lower() not in ("1", "true", "yes"):
            return None
        session_secret = os.environ.get("AOSE_SESSION_SECRET", "")
        if not session_secret:
            raise ValueError(
                "AOSE_SESSION_SECRET must be set when AOSE_AUTH is enabled. "
                "Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(32))\""
            )
        emulator_host = os.environ.get("FIREBASE_AUTH_EMULATOR_HOST", "")
        cookie_secure = os.environ.get("AOSE_COOKIE_INSECURE", "").lower() not in ("1", "true", "yes")
        dev_login = os.environ.get("AOSE_DEV_LOGIN", "").lower() in ("1", "true", "yes")
        if dev_login and cookie_secure:
            raise ValueError(
                "AOSE_DEV_LOGIN is a localhost-only development tool and needs "
                "AOSE_COOKIE_INSECURE=1 as well. Never set it in a deployment."
            )
        public_tier = os.environ.get("AOSE_PUBLIC_TIER") == "1"
        public_open = os.environ.get("AOSE_PUBLIC_OPEN") == "1"
        if public_open and not public_tier:
            raise ValueError("AOSE_PUBLIC_OPEN=1 opens the safe view to everyone and needs "
                             "AOSE_PUBLIC_TIER=1 as well.")
        return AuthConfig(
            session_secret=session_secret,
            whitelist_path=project_root / os.environ.get("AOSE_WHITELIST", "whitelist.txt"),
            users_root=project_root / os.environ.get("AOSE_USERS_DIR", "users"),
            firebase_project_id=os.environ.get("AOSE_FIREBASE_PROJECT_ID", ""),
            firebase_api_key=os.environ.get("AOSE_FIREBASE_API_KEY", ""),
            firebase_auth_domain=os.environ.get("AOSE_FIREBASE_AUTH_DOMAIN", ""),
            use_emulator=bool(emulator_host),
            emulator_host=emulator_host,
            cookie_secure=cookie_secure,
            dev_login=dev_login,
            admin_emails=frozenset(
                normalise_email(e) for e in os.environ.get("AOSE_ADMIN_EMAILS", "").split(",")
                if e.strip()),
            public_tier=public_tier,
            public_open=public_open,
        )
