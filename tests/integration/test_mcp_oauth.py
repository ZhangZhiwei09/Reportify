from __future__ import annotations

import uuid
from urllib.parse import urlsplit

import httpx2


def _create_oauth_server(client, url: str, **extra) -> dict:
    response = client.post(
        "/api/v1/mcp/servers",
        json={
            "name": f"oauth-{uuid.uuid4().hex[:6]}",
            "slug": f"oauth-{uuid.uuid4().hex[:6]}",
            "url": url,
            "auth_type": "oauth",
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _authorize(client, server_id: str) -> str:
    """Run the browser leg: consent at the AS, then hit our callback."""
    started = client.post(f"/api/v1/mcp/servers/{server_id}/oauth/start")
    assert started.status_code == 200, started.text
    authorization_url = started.json()["authorization_url"]
    assert "code_challenge=" in authorization_url
    assert "code_challenge_method=S256" in authorization_url

    with httpx2.Client(follow_redirects=False) as raw:
        consent = raw.get(authorization_url)
    assert consent.status_code == 302, consent.text
    location = consent.headers["location"]
    parts = urlsplit(location)
    callback_path = parts.path + ("?" + parts.query if parts.query else "")

    callback = client.get(callback_path, follow_redirects=False)
    assert callback.status_code == 303, callback.text
    assert callback.headers["location"].endswith("/mcp?oauth=connected")
    return location


def test_authorization_flow_connects_a_protected_server(
    client_factory,
    settings,
    oauth_pair,
) -> None:
    oauth, mcp = oauth_pair()
    client = client_factory(
        [],
        settings_override=settings.model_copy(
            update={"public_base_url": "http://testserver"}
        ),
    )
    server = _create_oauth_server(client, mcp.url)

    _authorize(client, server["id"])

    detail = client.get(f"/api/v1/mcp/servers/{server['id']}").json()
    assert detail["auth_type"] == "oauth"
    assert detail["has_secret"] is True
    assert detail["status"] == "connected"

    tested = client.post(f"/api/v1/mcp/servers/{server['id']}/test")
    assert tested.status_code == 200
    assert tested.json()["ok"] is True, tested.text

    discovered = client.post(f"/api/v1/mcp/servers/{server['id']}/discover")
    assert discovered.status_code == 200, discovered.text
    assert discovered.json()["tools_discovered"] >= 1
    assert oauth.token_calls >= 1


def test_expired_access_token_is_refreshed(
    client_factory,
    settings,
    oauth_pair,
) -> None:
    oauth, mcp = oauth_pair(expires_in=0)
    client = client_factory(
        [],
        settings_override=settings.model_copy(
            update={"public_base_url": "http://testserver"}
        ),
    )
    server = _create_oauth_server(client, mcp.url)
    _authorize(client, server["id"])

    tested = client.post(f"/api/v1/mcp/servers/{server['id']}/test")
    assert tested.status_code == 200
    assert tested.json()["ok"] is True, tested.text
    assert oauth.refresh_calls == 1


def test_private_authorization_server_is_rejected_by_ssrf(
    client_factory,
    settings,
    oauth_pair,
) -> None:
    _oauth, mcp = oauth_pair(authorization_server="http://10.0.0.1:9")
    client = client_factory(
        [],
        settings_override=settings.model_copy(
            update={"public_base_url": "http://testserver"}
        ),
    )
    server = _create_oauth_server(client, mcp.url)

    started = client.post(f"/api/v1/mcp/servers/{server['id']}/oauth/start")
    assert started.status_code == 400
    assert "SSRF" in started.json()["detail"]


def test_pre_registered_private_client_skips_registration(
    client_factory,
    settings,
    oauth_pair,
) -> None:
    oauth, mcp = oauth_pair(
        client_id="confidential-client",
        client_secret="s3cret",
        allow_registration=False,
    )
    client = client_factory(
        [],
        settings_override=settings.model_copy(
            update={"public_base_url": "http://testserver"}
        ),
    )
    server = _create_oauth_server(
        client,
        mcp.url,
        oauth_client_id="confidential-client",
        oauth_client_secret="s3cret",
    )

    _authorize(client, server["id"])

    detail = client.get(f"/api/v1/mcp/servers/{server['id']}").json()
    assert detail["status"] == "connected"
    assert detail["has_secret"] is True
    tested = client.post(f"/api/v1/mcp/servers/{server['id']}/test")
    assert tested.status_code == 200
    assert tested.json()["ok"] is True, tested.text


def test_registration_disabled_and_no_client_id_is_rejected(
    client_factory,
    settings,
    oauth_pair,
) -> None:
    _oauth, mcp = oauth_pair(allow_registration=False)
    client = client_factory(
        [],
        settings_override=settings.model_copy(
            update={"public_base_url": "http://testserver"}
        ),
    )
    server = _create_oauth_server(client, mcp.url)

    started = client.post(f"/api/v1/mcp/servers/{server['id']}/oauth/start")
    assert started.status_code == 400
    assert "registration" in started.json()["detail"]


def test_client_secret_without_client_id_is_rejected(client_factory, oauth_pair) -> None:
    _oauth, mcp = oauth_pair()
    client = client_factory([])
    response = client.post(
        "/api/v1/mcp/servers",
        json={
            "name": "bad-oauth",
            "slug": "bad-oauth",
            "url": mcp.url,
            "auth_type": "oauth",
            "oauth_client_secret": "s3cret",
        },
    )
    assert response.status_code == 422


def test_tampered_state_is_rejected(client_factory, settings, oauth_pair) -> None:
    _oauth, mcp = oauth_pair()
    client = client_factory(
        [],
        settings_override=settings.model_copy(
            update={"public_base_url": "http://testserver"}
        ),
    )
    server = _create_oauth_server(client, mcp.url)
    client.post(f"/api/v1/mcp/servers/{server['id']}/oauth/start")

    callback = client.get("/api/v1/mcp/oauth/callback", follow_redirects=False,
        params={"code": "code-1", "state": "tampered"},
    )
    assert callback.status_code == 303
    assert callback.headers["location"].endswith("/mcp?oauth=error")
