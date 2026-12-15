import base64
import json

import pytest

from aose.web.auth.verify import (
    EmulatorTokenVerifier,
    FakeVerifier,
    GoogleIdTokenVerifier,
    TokenError,
    VerifiedUser,
    build_verifier,
)

PROJECT = "aose-test-project"


def _claims(**overrides):
    base = {
        "sub": "uid-123",
        "aud": PROJECT,
        "iss": f"https://securetoken.google.com/{PROJECT}",
        "email": "player@gmail.com",
        "email_verified": True,
    }
    base.update(overrides)
    return base


def _verifier(claims=None, raises=None):
    def decode(id_token, project_id):
        if raises is not None:
            raise raises
        return claims

    return GoogleIdTokenVerifier(PROJECT, decode=decode)


def test_fake_verifier_returns_mapped_user():
    v = FakeVerifier({"tok-a": VerifiedUser(uid="u-a", email="a@gmail.com", email_verified=True)})
    user = v.verify("tok-a")
    assert user.uid == "u-a" and user.email == "a@gmail.com" and user.email_verified


def test_fake_verifier_unknown_token_raises():
    v = FakeVerifier({})
    with pytest.raises(TokenError):
        v.verify("nope")


def test_google_verifier_maps_claims_to_user():
    user = _verifier(_claims()).verify("tok")
    assert user == VerifiedUser(uid="uid-123", email="player@gmail.com", email_verified=True)


def test_google_verifier_rejects_another_projects_audience():
    with pytest.raises(TokenError):
        _verifier(_claims(aud="someone-elses-project")).verify("tok")


def test_google_verifier_rejects_another_projects_issuer():
    with pytest.raises(TokenError):
        _verifier(_claims(iss="https://securetoken.google.com/someone-elses-project")).verify("tok")


def test_google_verifier_rejects_token_without_subject():
    with pytest.raises(TokenError):
        _verifier(_claims(sub="")).verify("tok")


def test_google_verifier_wraps_decode_failure_as_token_error():
    # Signature/expiry failures surface from google-auth as ValueError; they must
    # not escape as anything the login route doesn't catch.
    with pytest.raises(TokenError):
        _verifier(raises=ValueError("Wrong number of segments")).verify("tok")


def test_google_verifier_treats_unverified_email_as_a_fact_not_an_error():
    # Rejecting unverified emails is the login route's job, not the verifier's.
    user = _verifier(_claims(email_verified=False)).verify("tok")
    assert user.email_verified is False


def _unsigned_token(claims):
    def seg(obj):
        raw = json.dumps(obj).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    return f"{seg({'alg': 'none', 'typ': 'JWT'})}.{seg(claims)}."


def test_emulator_verifier_reads_unsigned_token():
    user = EmulatorTokenVerifier(PROJECT).verify(_unsigned_token(_claims()))
    assert user.uid == "uid-123" and user.email == "player@gmail.com"


def test_emulator_verifier_still_checks_project():
    with pytest.raises(TokenError):
        EmulatorTokenVerifier(PROJECT).verify(_unsigned_token(_claims(aud="other")))


def test_emulator_verifier_rejects_garbage():
    with pytest.raises(TokenError):
        EmulatorTokenVerifier(PROJECT).verify("not-a-jwt")


class _Cfg:
    def __init__(self, use_emulator):
        self.use_emulator = use_emulator
        self.firebase_project_id = PROJECT


def test_build_verifier_picks_emulator_when_configured():
    assert isinstance(build_verifier(_Cfg(use_emulator=True)), EmulatorTokenVerifier)


def test_build_verifier_picks_public_cert_verifier_by_default():
    assert isinstance(build_verifier(_Cfg(use_emulator=False)), GoogleIdTokenVerifier)
