"""``private_key_jwt`` client authentication against a verifying fake AS (M24).

The authorization server is configured to require an RS256 client assertion and
verifies it with the public half of a key pair generated here. The private half
goes into the server config, is encrypted into ``secret`` and is re-signed for
every token request (code exchange, refresh, device polling).
"""

from __future__ import annotations

import time
import uuid
from urllib.parse import urlsplit

import httpx2
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

TERMINAL = {"authorized", "expired", "error"}


def _keypair() -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    public_pem = (
        key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )
    return private_pem, public_pem


def _create_server(client, url: str, **extra) -> dict:
    response = client.post(
        "/api/v1/mcp/servers",
        json={
            "name": f"pkjwt-{uuid.uuid4().hex[:6]}",
            "slug": f"pkjwt-{uuid.uuid4().hex[:6]}",
            "url": url,
            "auth_type": "oauth",
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _authorize(client, server_id: str, *, expect_connected: bool = True) -> None:
    started = client.post(f"/api/v1/mcp/servers/{server_id}/oauth/start")
    assert started.status_code == 200, started.text
    authorization_url = started.json()["authorization_url"]

    with httpx2.Client(follow_redirects=False) as raw:
        consent = raw.get(authorization_url)
    assert consent.status_code == 302, consent.text
    parts = urlsplit(consent.headers["location"])
    callback_path = parts.path + ("?" + parts.query if parts.query else "")

    callback = client.get(callback_path, follow_redirects=False)
    assert callback.status_code == 303, callback.text
    expected = "oauth=connected" if expect_connected else "oauth=error"
    assert callback.headers["location"].endswith(f"/mcp?{expected}")


def _wait_device(client, server_id: str, device_id: str, *, timeout: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/mcp/servers/{server_id}/oauth/device/{device_id}")
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] in TERMINAL:
            return last
        time.sleep(0.1)
    raise AssertionError(f"device authorization never finished; last={last}")


def test_private_key_jwt_connects_and_tests(client_factory, settings, oauth_pair) -> None:
    private_pem, public_pem = _keypair()
    oauth, mcp = oauth_pair(
        require_private_key_jwt=True,
        client_id="test-client",
        client_public_key_pem=public_pem,
    )
    client = client_factory(
        [],
        settings_override=settings.model_copy(update={"public_base_url": "http://testserver"}),
    )
    server = _create_server(
        client,
        mcp.url,
        oauth_client_id="test-client",
        oauth_private_key=private_pem,
    )

    _authorize(client, server["id"])

    detail = client.get(f"/api/v1/mcp/servers/{server['id']}").json()
    assert detail["status"] == "connected"
    assert detail["has_secret"] is True
    assert oauth.assertion_calls >= 1

    tested = client.post(f"/api/v1/mcp/servers/{server['id']}/test")
    assert tested.status_code == 200
    assert tested.json()["ok"] is True, tested.text


def test_private_key_jwt_is_used_for_refresh(client_factory, settings, oauth_pair) -> None:
    private_pem, public_pem = _keypair()
    oauth, mcp = oauth_pair(
        require_private_key_jwt=True,
        client_id="test-client",
        client_public_key_pem=public_pem,
        expires_in=0,
    )
    client = client_factory(
        [],
        settings_override=settings.model_copy(update={"public_base_url": "http://testserver"}),
    )
    server = _create_server(
        client,
        mcp.url,
        oauth_client_id="test-client",
        oauth_private_key=private_pem,
    )

    _authorize(client, server["id"])
    before = oauth.assertion_calls

    tested = client.post(f"/api/v1/mcp/servers/{server['id']}/test")

    assert tested.json()["ok"] is True, tested.text
    assert oauth.refresh_calls >= 1
    assert oauth.assertion_calls > before


def test_private_key_jwt_is_used_by_device_polling(client_factory, settings, oauth_pair) -> None:
    private_pem, public_pem = _keypair()
    oauth, mcp = oauth_pair(
        require_private_key_jwt=True,
        client_id="test-client",
        client_public_key_pem=public_pem,
        device=True,
        device_interval=1,
        device_auto_approve_after=1,
    )
    client = client_factory(
        [],
        settings_override=settings.model_copy(update={"public_base_url": "http://testserver"}),
    )
    server = _create_server(
        client,
        mcp.url,
        oauth_client_id="test-client",
        oauth_private_key=private_pem,
    )

    started = client.post(f"/api/v1/mcp/servers/{server['id']}/oauth/device")
    assert started.status_code == 200, started.text
    finished = _wait_device(client, server["id"], started.json()["device_id"])

    assert finished["status"] == "authorized", finished
    assert oauth.assertion_calls >= 1
    assert client.get(f"/api/v1/mcp/servers/{server['id']}").json()["status"] == "connected"


def test_private_key_requires_client_id_and_conflicts_with_secret(
    client_factory,
    settings,
    oauth_pair,
) -> None:
    private_pem, public_pem = _keypair()
    _oauth, mcp = oauth_pair(client_public_key_pem=public_pem)
    client = client_factory(
        [],
        settings_override=settings.model_copy(update={"public_base_url": "http://testserver"}),
    )

    missing_id = client.post(
        "/api/v1/mcp/servers",
        json={
            "name": "no-client-id",
            "slug": "no-client-id",
            "url": mcp.url,
            "auth_type": "oauth",
            "oauth_private_key": private_pem,
        },
    )
    assert missing_id.status_code == 422, missing_id.text

    both = client.post(
        "/api/v1/mcp/servers",
        json={
            "name": "both-auth",
            "slug": "both-auth",
            "url": mcp.url,
            "auth_type": "oauth",
            "oauth_client_id": "test-client",
            "oauth_client_secret": "s3cret",
            "oauth_private_key": private_pem,
        },
    )
    assert both.status_code == 422, both.text

    wrong_type = client.post(
        "/api/v1/mcp/servers",
        json={
            "name": "bearer-with-key",
            "slug": "bearer-with-key",
            "url": mcp.url,
            "auth_type": "bearer",
            "token": "t",
            "oauth_client_id": "test-client",
            "oauth_private_key": private_pem,
        },
    )
    assert wrong_type.status_code == 422, wrong_type.text


def test_a_wrong_private_key_is_rejected(client_factory, settings, oauth_pair) -> None:
    _private_pem, public_pem = _keypair()
    other_private_pem, _other_public = _keypair()
    oauth, mcp = oauth_pair(
        require_private_key_jwt=True,
        client_id="test-client",
        client_public_key_pem=public_pem,
    )
    client = client_factory(
        [],
        settings_override=settings.model_copy(update={"public_base_url": "http://testserver"}),
    )
    server = _create_server(
        client,
        mcp.url,
        oauth_client_id="test-client",
        oauth_private_key=other_private_pem,
    )

    _authorize(client, server["id"], expect_connected=False)

    detail = client.get(f"/api/v1/mcp/servers/{server['id']}").json()
    assert detail["status"] != "connected"
    assert detail["has_secret"] is False
    assert oauth.assertion_calls >= 1
