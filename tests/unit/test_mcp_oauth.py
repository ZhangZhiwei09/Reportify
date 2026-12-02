from __future__ import annotations

import time

import pytest

from reportify.modules.mcp.oauth import (
    OAuthError,
    challenge,
    new_verifier,
    sign_state,
    verify_state,
)

KEY = "test-state-key"


def test_pkce_challenge_matches_the_rfc_vector() -> None:
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert challenge(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


def test_new_verifier_is_high_entropy() -> None:
    first = new_verifier()
    second = new_verifier()
    assert first != second
    assert 43 <= len(first) <= 128


def test_state_round_trip() -> None:
    payload = {"s": "server-id", "v": "verifier", "c": "client", "iat": int(time.time())}
    token = sign_state(payload, KEY)
    assert verify_state(token, KEY) == payload


def test_state_tampering_is_rejected() -> None:
    token = sign_state({"s": "x", "iat": int(time.time())}, KEY)
    with pytest.raises(OAuthError):
        verify_state(token + "0", KEY)
    with pytest.raises(OAuthError):
        verify_state(token, "other-key")


def test_state_expiry_is_rejected() -> None:
    token = sign_state({"s": "x", "iat": int(time.time()) - 10_000}, KEY)
    with pytest.raises(OAuthError):
        verify_state(token, KEY)


def test_malformed_state_is_rejected() -> None:
    with pytest.raises(OAuthError):
        verify_state("not-a-token", KEY)
