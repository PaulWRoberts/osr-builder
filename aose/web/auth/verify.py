"""ID-token verification.

Deliberately *not* built on ``firebase-admin``: its ``auth.verify_id_token``
resolves Application Default Credentials while constructing its API client,
before it ever inspects the token, so a container with no service-account key
fails every sign-in with ``DefaultCredentialsError`` — a valid token and a
forged one are rejected identically. Verifying against Google's public
certificates needs no credentials at all, which is what lets this deploy with
no long-lived secret on the box.
"""

from __future__ import annotations

import base64
import binascii
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass

_ISSUER_PREFIX = "https://securetoken.google.com/"


@dataclass(frozen=True)
class VerifiedUser:
    uid: str
    email: str
    email_verified: bool


class TokenError(Exception):
    """Raised when an ID token cannot be verified."""


class Verifier(ABC):
    @abstractmethod
    def verify(self, id_token: str) -> VerifiedUser: ...


class _ProjectBoundVerifier(Verifier):
    """Shared claim checks: a token is only ours if it names our project.

    The signing key is shared across all Google projects, so the signature
    alone proves nothing about origin — ``aud`` and ``iss`` are what bind a
    token to this deployment.
    """

    def __init__(self, project_id: str) -> None:
        self._project_id = project_id

    def _user_from_claims(self, claims: dict) -> VerifiedUser:
        if claims.get("aud") != self._project_id:
            raise TokenError("token was issued for a different project")
        if claims.get("iss") != _ISSUER_PREFIX + self._project_id:
            raise TokenError("token issuer is not this project")
        uid = claims.get("sub") or ""
        if not uid:
            raise TokenError("token has no subject")
        return VerifiedUser(
            uid=uid,
            email=claims.get("email", ""),
            email_verified=bool(claims.get("email_verified", False)),
        )


class GoogleIdTokenVerifier(_ProjectBoundVerifier):
    """Production verifier — checks the JWT against Google's public certs.

    ``decode`` is injectable so the claim handling can be tested without
    reaching the network.
    """

    def __init__(self, project_id: str, decode=None) -> None:
        super().__init__(project_id)
        self._decode = decode or _decode_with_google_auth

    def verify(self, id_token: str) -> VerifiedUser:
        try:
            claims = self._decode(id_token, self._project_id)
        except Exception as exc:  # google-auth raises ValueError subclasses
            raise TokenError(str(exc)) from exc
        if not claims:
            raise TokenError("token did not verify")
        return self._user_from_claims(claims)


def _decode_with_google_auth(id_token: str, project_id: str) -> dict:
    """Verify signature, expiry and audience against Google's public certs.

    Imported lazily so the test suite never needs ``google-auth`` installed.
    """
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token as google_id_token

    return google_id_token.verify_firebase_token(
        id_token, google_requests.Request(), audience=project_id
    )


class EmulatorTokenVerifier(_ProjectBoundVerifier):
    """Dev verifier for the Firebase Auth emulator, whose tokens are unsigned.

    There is no signature to check, so this reads the payload and relies on the
    project checks alone. Only ever selected when ``FIREBASE_AUTH_EMULATOR_HOST``
    is set, which never happens in a deployed container.
    """

    def verify(self, id_token: str) -> VerifiedUser:
        parts = id_token.split(".")
        if len(parts) < 2:
            raise TokenError("not a JWT")
        payload = parts[1]
        padded = payload + "=" * (-len(payload) % 4)
        try:
            claims = json.loads(base64.urlsafe_b64decode(padded))
        except (ValueError, binascii.Error) as exc:
            raise TokenError(f"undecodable token payload: {exc}") from exc
        if not isinstance(claims, dict):
            raise TokenError("token payload is not an object")
        return self._user_from_claims(claims)


class FakeVerifier(Verifier):
    """Test verifier — maps known token strings to users, no network."""

    def __init__(self, tokens: dict[str, VerifiedUser]) -> None:
        self._tokens = tokens

    def verify(self, id_token: str) -> VerifiedUser:
        try:
            return self._tokens[id_token]
        except KeyError as exc:
            raise TokenError("unknown token") from exc


def build_verifier(config) -> Verifier:
    """Build the verifier for an :class:`AuthConfig`."""
    if getattr(config, "use_emulator", False):
        return EmulatorTokenVerifier(config.firebase_project_id)
    return GoogleIdTokenVerifier(config.firebase_project_id)
