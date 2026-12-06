"""RFC 8628 device authorization against a real fake AS (M23).

The API keeps the ``device_code``; the browser only receives the user code and a
verification URI. These tests drive the whole path over loopback HTTP: discovery
of ``device_authorization_endpoint``, the background poller, and the resulting
encrypted token that the MCP probe then uses.
"""

from __future__ import annotations

import time
import uuid

TERMINAL = {"authorized", "expired", "error"}


def _create_server(client, url: str) -> dict:
    response = client.post(
        "/api/v1/mcp/servers",
        json={
            "name": f"device-{uuid.uuid4().hex[:6]}",
            "slug": f"device-{uuid.uuid4().hex[:6]}",
            "url": url,
            "auth_type": "oauth",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _start_device(client, server_id: str) -> dict:
    response = client.post(f"/api/v1/mcp/servers/{server_id}/oauth/device")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "pending"
    assert body["user_code"]
    assert body["verification_uri"]
    return body


def _wait_status(client, server_id: str, device_id: str, *, timeout: float = 20.0) -> dict:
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


def test_device_flow_authorizes_and_connects(client_factory, settings, oauth_pair) -> None:
    oauth, mcp = oauth_pair(
        device=True,
        device_interval=1,
        device_auto_approve_after=1,
    )
    client = client_factory(
        [],
        settings_override=settings.model_copy(update={"public_base_url": "http://testserver"}),
    )
    server = _create_server(client, mcp.url)

    started = _start_device(client, server["id"])
    assert started["verification_uri_complete"].startswith(started["verification_uri"])
    assert started["interval"] >= 1
    # The device code is a bearer of the pending grant: it must never leak.
    assert "device_code" not in started

    finished = _wait_status(client, server["id"], started["device_id"])
    assert finished["status"] == "authorized", finished
    assert oauth.device_polls >= 1

    detail = client.get(f"/api/v1/mcp/servers/{server['id']}").json()
    assert detail["auth_type"] == "oauth"
    assert detail["has_secret"] is True
    assert detail["status"] == "connected"

    tested = client.post(f"/api/v1/mcp/servers/{server['id']}/test")
    assert tested.status_code == 200
    assert tested.json()["ok"] is True, tested.text


def test_device_flow_reports_expiry(client_factory, settings, oauth_pair) -> None:
    _oauth, mcp = oauth_pair(device=True, device_interval=1, device_expires_in=1)
    client = client_factory(
        [],
        settings_override=settings.model_copy(update={"public_base_url": "http://testserver"}),
    )
    server = _create_server(client, mcp.url)

    started = _start_device(client, server["id"])
    finished = _wait_status(client, server["id"], started["device_id"])

    assert finished["status"] == "expired", finished
    detail = client.get(f"/api/v1/mcp/servers/{server['id']}").json()
    assert detail["has_secret"] is False


def test_device_flow_reports_denial(client_factory, settings, oauth_pair) -> None:
    _oauth, mcp = oauth_pair(device=True, device_interval=1, device_deny_after=1)
    client = client_factory(
        [],
        settings_override=settings.model_copy(update={"public_base_url": "http://testserver"}),
    )
    server = _create_server(client, mcp.url)

    started = _start_device(client, server["id"])
    finished = _wait_status(client, server["id"], started["device_id"])

    assert finished["status"] == "error", finished
    assert "denied" in (finished["error"] or "")
    assert client.get(f"/api/v1/mcp/servers/{server['id']}").json()["has_secret"] is False


def test_device_flow_survives_slow_down(client_factory, settings, oauth_pair) -> None:
    oauth, mcp = oauth_pair(
        device=True,
        device_interval=1,
        device_slow_down_polls=1,
        device_auto_approve_after=3,
    )
    client = client_factory(
        [],
        settings_override=settings.model_copy(update={"public_base_url": "http://testserver"}),
    )
    server = _create_server(client, mcp.url)

    started = _start_device(client, server["id"])
    finished = _wait_status(client, server["id"], started["device_id"], timeout=30.0)

    assert finished["status"] == "authorized", finished
    # slow_down forced an extra wait; the poller still reached the token.
    assert oauth.device_polls >= 3


def test_device_endpoint_is_required(client_factory, settings, oauth_pair) -> None:
    _oauth, mcp = oauth_pair(device=False)
    client = client_factory(
        [],
        settings_override=settings.model_copy(update={"public_base_url": "http://testserver"}),
    )
    server = _create_server(client, mcp.url)

    response = client.post(f"/api/v1/mcp/servers/{server['id']}/oauth/device")

    assert response.status_code == 400, response.text
    assert "device authorization" in response.json()["detail"]


def test_device_status_is_scoped_to_its_server(client_factory, settings, oauth_pair) -> None:
    _oauth, mcp = oauth_pair(device=True, device_interval=1, device_expires_in=30)
    client = client_factory(
        [],
        settings_override=settings.model_copy(update={"public_base_url": "http://testserver"}),
    )
    first = _create_server(client, mcp.url)
    second = _create_server(client, mcp.url)

    started = _start_device(client, first["id"])

    response = client.get(f"/api/v1/mcp/servers/{second['id']}/oauth/device/{started['device_id']}")
    assert response.status_code == 404, response.text
