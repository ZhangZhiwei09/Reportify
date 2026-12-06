"""MCP OAuth 2.1: discovery, dynamic registration, PKCE and token refresh (M15).

Every URL that is fetched passes the same SSRF policy as MCP endpoints, and no
redirect is followed implicitly — a redirect could point at a private address.
Tokens live in the encrypted ``secret`` table; only non-secret metadata (endpoints,
client id, redirect uri) is cached on ``mcp_server``.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlsplit
from uuid import UUID, uuid4

import httpx2
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from reportify.core.errors import NotFound
from reportify.core.ssrf import SSRFError, validate_url
from reportify.db.models import MCPServer, Secret
from reportify.db.repositories import mcp as mcp_repo
from reportify.modules.security.secrets import SecretService

logger = logging.getLogger(__name__)

PROTECTED_RESOURCE_PATH = "/.well-known/oauth-protected-resource"
AUTHORIZATION_SERVER_PATH = "/.well-known/oauth-authorization-server"
OPENID_CONFIGURATION_PATH = "/.well-known/openid-configuration"
STATE_MAX_AGE_SECONDS = 600
REFRESH_SKEW_SECONDS = 60
TOKEN_SECRET_NAME = "mcp-oauth:{slug}"
CLIENT_SECRET_NAME = "mcp-oauth-client:{slug}"
CLIENT_KEY_NAME = "mcp-oauth-key:{slug}"
OAUTH_STATE_COOKIE = "reportify_oauth_state"

# Client authentication (RFC 7523, M24).
CLIENT_ASSERTION_TYPE = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
ASSERTION_TTL_SECONDS = 300

# Device grant (M23, RFC 8628).
DEVICE_GRANT_TYPE = "urn:ietf:params:oauth:grant-type:device_code"
DEVICE_DEFAULT_EXPIRES_SECONDS = 900
DEVICE_DEFAULT_INTERVAL_SECONDS = 5.0
DEVICE_SLOW_DOWN_INCREMENT_SECONDS = 5.0
DEVICE_FINISHED_TTL_SECONDS = 300


class OAuthError(RuntimeError):
    """An authorization step failed; safe to show to a local operator."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


@dataclass(frozen=True)
class OAuthDiscovery:
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    registration_endpoint: str | None
    scopes_supported: tuple[str, ...]
    device_authorization_endpoint: str | None = None


@dataclass
class DeviceSession:
    """One in-flight device authorization (M23).

    ``device_code`` is the bearer of the pending grant: it stays in this process
    and is never returned to the browser. The API only exposes ``device_id`` and
    the human-readable ``user_code``.
    """

    device_id: str
    server_id: UUID
    device_code: str
    user_code: str
    verification_uri: str
    verification_uri_complete: str | None
    interval: float
    expires_at: float
    client_id: str
    token_endpoint: str
    client_secret: str | None
    auth_method: str = ""
    private_key: str | None = None
    status: str = "pending"
    error: str | None = None
    task: asyncio.Task[None] | None = field(default=None)

    @property
    def expires_in(self) -> int:
        return max(0, int(self.expires_at - time.monotonic()))


@dataclass(frozen=True)
class OAuthStart:
    authorization_url: str
    state: str
    redirect_uri: str


# --------------------------------------------------------------------- PKCE


def new_verifier() -> str:
    return secrets.token_urlsafe(64)


def challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


# --------------------------------------------------------------- assertions


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def client_assertion(private_key_pem: str, *, client_id: str, audience: str) -> str:
    """Sign an RFC 7523 ``private_key_jwt`` assertion with RS256 (M24)."""
    header = {"alg": "RS256", "typ": "JWT"}
    now = int(time.time())
    claims = {
        "iss": client_id,
        "sub": client_id,
        "aud": audience,
        "iat": now,
        "exp": now + ASSERTION_TTL_SECONDS,
        "jti": uuid4().hex,
    }
    signing_input = ".".join(
        _b64url(json.dumps(part, separators=(",", ":")).encode("utf-8"))
        for part in (header, claims)
    )
    try:
        key = serialization.load_pem_private_key(
            private_key_pem.encode("utf-8"),
            password=None,
        )
    except Exception as exc:
        raise OAuthError("oauth private key is not a valid PEM key") from exc
    if not isinstance(key, rsa.RSAPrivateKey):
        raise OAuthError("only RSA private keys are supported for client assertions")
    signature = key.sign(signing_input.encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    return f"{signing_input}.{_b64url(signature)}"


# -------------------------------------------------------------------- state


def sign_state(payload: dict[str, Any], key: str) -> str:
    body = (
        base64.urlsafe_b64encode(
            json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        )
        .rstrip(b"=")
        .decode("ascii")
    )
    signature = hmac.new(key.encode("utf-8"), body.encode("ascii"), hashlib.sha256)
    return f"{body}.{signature.hexdigest()}"


def verify_state(
    token: str,
    key: str,
    *,
    max_age: int = STATE_MAX_AGE_SECONDS,
) -> dict[str, Any]:
    try:
        body, signature = token.split(".", 1)
    except ValueError as exc:
        raise OAuthError("malformed oauth state") from exc
    expected = hmac.new(key.encode("utf-8"), body.encode("ascii"), hashlib.sha256)
    if not hmac.compare_digest(signature, expected.hexdigest()):
        raise OAuthError("oauth state signature mismatch")
    try:
        padding = "=" * (-len(body) % 4)
        payload = json.loads(base64.urlsafe_b64decode(body + padding))
    except Exception as exc:  # noqa: BLE001 - any decode failure is a bad state
        raise OAuthError("malformed oauth state payload") from exc
    issued_at = int(payload.get("iat") or 0)
    if issued_at <= 0 or issued_at + max_age < int(time.time()):
        raise OAuthError("oauth state expired; start the authorization again")
    return payload


# ---------------------------------------------------------------- discovery


def _origin(url: str) -> str:
    parts = urlsplit(url)
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{parts.hostname}{port}"


async def discover(
    url: str,
    *,
    allow_loopback: bool,
    request_timeout: float = 15.0,
) -> OAuthDiscovery:
    """Discover protected-resource and authorization-server metadata."""
    origin = _origin(url)
    path = urlsplit(url).path.rstrip("/")
    candidates = [origin + PROTECTED_RESOURCE_PATH]
    if path:
        candidates.append(origin + PROTECTED_RESOURCE_PATH + path)

    resource: dict[str, Any] | None = None
    for candidate in candidates:
        resource = await _get_json(
            candidate,
            allow_loopback=allow_loopback,
            request_timeout=request_timeout,
            optional=True,
        )
        if resource:
            break
    if not resource:
        raise OAuthError("server did not publish oauth-protected-resource metadata")

    servers = resource.get("authorization_servers") or []
    issuer = str(servers[0]) if servers else origin
    _validate(issuer, allow_loopback)

    metadata = await _get_json(
        issuer.rstrip("/") + AUTHORIZATION_SERVER_PATH,
        allow_loopback=allow_loopback,
        request_timeout=request_timeout,
        optional=True,
    )
    if not metadata:
        metadata = await _get_json(
            issuer.rstrip("/") + OPENID_CONFIGURATION_PATH,
            allow_loopback=allow_loopback,
            request_timeout=request_timeout,
            optional=True,
        )
    if not metadata:
        raise OAuthError("authorization server metadata is unavailable")

    authorization_endpoint = str(metadata.get("authorization_endpoint") or "")
    token_endpoint = str(metadata.get("token_endpoint") or "")
    if not authorization_endpoint or not token_endpoint:
        raise OAuthError("authorization server metadata is incomplete")
    registration_endpoint = str(metadata.get("registration_endpoint") or "") or None
    device_endpoint = str(metadata.get("device_authorization_endpoint") or "") or None

    methods = metadata.get("code_challenge_methods_supported")
    if methods is not None and "S256" not in methods:
        raise OAuthError("authorization server does not support PKCE S256")

    for endpoint in (
        authorization_endpoint,
        token_endpoint,
        registration_endpoint,
        device_endpoint,
    ):
        if endpoint:
            _validate(endpoint, allow_loopback)

    return OAuthDiscovery(
        issuer=str(metadata.get("issuer") or issuer),
        authorization_endpoint=authorization_endpoint,
        token_endpoint=token_endpoint,
        registration_endpoint=registration_endpoint,
        scopes_supported=tuple(str(item) for item in metadata.get("scopes_supported") or ()),
        device_authorization_endpoint=device_endpoint,
    )


def _validate(url: str, allow_loopback: bool) -> None:
    try:
        validate_url(url, allow_loopback=allow_loopback)
    except SSRFError as exc:
        raise OAuthError(f"oauth url rejected by SSRF policy: {exc.reason}") from exc


async def _get_json(
    url: str,
    *,
    allow_loopback: bool,
    request_timeout: float,
    optional: bool = False,
) -> dict[str, Any] | None:
    _validate(url, allow_loopback)
    try:
        async with httpx2.AsyncClient(
            timeout=request_timeout,
            follow_redirects=False,
        ) as client:
            response = await client.get(url, headers={"Accept": "application/json"})
    except httpx2.HTTPError as exc:
        if optional:
            return None
        raise OAuthError(f"oauth discovery failed: {type(exc).__name__}") from exc
    if response.status_code != 200:
        if optional:
            return None
        raise OAuthError(f"oauth discovery returned HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise OAuthError("oauth discovery did not return JSON") from exc
    if not isinstance(payload, dict):
        raise OAuthError("oauth discovery returned an unexpected document")
    return payload


# ------------------------------------------------------------------ service


class MCPOAuthService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        secret_service: SecretService,
        *,
        state_key: str,
        allow_loopback: bool = False,
        timeout: float = 15.0,
    ) -> None:
        self._session_factory = session_factory
        self._secret_service = secret_service
        self._state_key = state_key
        self._allow_loopback = allow_loopback
        self._timeout = timeout
        self._devices: dict[str, DeviceSession] = {}

    async def start(self, server_id: UUID, *, redirect_uri: str) -> OAuthStart:
        async with self._session_factory() as session:
            server = await mcp_repo.get_server(session, server_id)
        if server is None:
            raise NotFound(f"mcp server not found: {server_id}")
        if not server.url:
            raise OAuthError("mcp server has no url")
        if not server.enabled:
            raise OAuthError("mcp server is disabled")

        discovery = await discover(
            server.url,
            allow_loopback=self._allow_loopback,
            request_timeout=self._timeout,
        )
        client_id = await self._ensure_client(server, discovery, redirect_uri)

        verifier = new_verifier()
        state = sign_state(
            {
                "s": str(server.id),
                "v": verifier,
                "c": client_id,
                "iat": int(time.time()),
            },
            self._state_key,
        )
        query = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "state": state,
            "code_challenge": challenge(verifier),
            "code_challenge_method": "S256",
        }
        if discovery.scopes_supported:
            query["scope"] = " ".join(discovery.scopes_supported)
        separator = "&" if "?" in discovery.authorization_endpoint else "?"
        return OAuthStart(
            authorization_url=(discovery.authorization_endpoint + separator + urlencode(query)),
            state=state,
            redirect_uri=redirect_uri,
        )

    async def start_device(self, server_id: UUID, *, redirect_uri: str) -> DeviceSession:
        """Begin an RFC 8628 device authorization (M23).

        The server publishes ``device_authorization_endpoint``; we keep the
        ``device_code`` in this process and poll the token endpoint in the
        background. The browser only ever sees the human-readable code.
        """
        async with self._session_factory() as session:
            server = await mcp_repo.get_server(session, server_id)
        if server is None:
            raise NotFound(f"mcp server not found: {server_id}")
        if not server.url:
            raise OAuthError("mcp server has no url")
        if not server.enabled:
            raise OAuthError("mcp server is disabled")

        discovery = await discover(
            server.url,
            allow_loopback=self._allow_loopback,
            request_timeout=self._timeout,
        )
        if not discovery.device_authorization_endpoint:
            raise OAuthError("authorization server does not support the device authorization grant")
        # Registration is shared with the code flow, so the redirect URI keeps a
        # valid client document even though this grant never redirects.
        client_id = await self._ensure_client(server, discovery, redirect_uri)
        async with self._session_factory() as session:
            stored = await mcp_repo.get_server(session, server_id)
            client_secret = (
                await self._client_secret(session, stored) if stored is not None else None
            )
            private_key = await self._private_key(session, stored) if stored is not None else None
            auth_method = self._auth_method(stored) if stored is not None else ""

        form = {"client_id": client_id}
        if discovery.scopes_supported:
            form["scope"] = " ".join(discovery.scopes_supported)
        status_code, payload = await self._post_json(
            discovery.device_authorization_endpoint,
            form,
        )
        if status_code != 200:
            raise OAuthError(f"device authorization endpoint returned HTTP {status_code}")
        device_code = str(payload.get("device_code") or "")
        user_code = str(payload.get("user_code") or "")
        verification_uri = str(payload.get("verification_uri") or "")
        if not device_code or not user_code or not verification_uri:
            raise OAuthError("device authorization response is incomplete")

        raw_expires = payload.get("expires_in")
        raw_interval = payload.get("interval")
        device_session = DeviceSession(
            device_id=uuid4().hex,
            server_id=server.id,
            device_code=device_code,
            user_code=user_code,
            verification_uri=verification_uri,
            verification_uri_complete=(
                str(payload["verification_uri_complete"])
                if payload.get("verification_uri_complete")
                else None
            ),
            interval=(
                float(raw_interval)
                if isinstance(raw_interval, int | float) and raw_interval > 0
                else DEVICE_DEFAULT_INTERVAL_SECONDS
            ),
            expires_at=time.monotonic()
            + (
                float(raw_expires)
                if isinstance(raw_expires, int | float) and raw_expires > 0
                else DEVICE_DEFAULT_EXPIRES_SECONDS
            ),
            client_id=client_id,
            token_endpoint=discovery.token_endpoint,
            client_secret=client_secret,
            auth_method=auth_method,
            private_key=private_key,
        )
        self._purge_devices()
        self._devices[device_session.device_id] = device_session
        device_session.task = asyncio.create_task(self._poll_device(device_session))
        return device_session

    def device_status(self, device_id: str, server_id: UUID) -> DeviceSession:
        device_session = self._devices.get(device_id)
        if device_session is None or device_session.server_id != server_id:
            raise NotFound(f"oauth device session not found: {device_id}")
        return device_session

    async def aclose(self) -> None:
        """Cancel every pending device poller (called from ``close_services``)."""
        tasks = [
            item.task
            for item in self._devices.values()
            if item.task is not None and not item.task.done()
        ]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._devices.clear()

    async def complete(self, *, code: str, state: str, cookie_state: str | None) -> UUID:
        if not cookie_state or not hmac.compare_digest(state, cookie_state):
            raise OAuthError("oauth state does not match this browser session")
        payload = verify_state(state, self._state_key)
        try:
            server_id = UUID(str(payload["s"]))
        except (KeyError, ValueError) as exc:
            raise OAuthError("oauth state is missing the server id") from exc

        async with self._session_factory() as session:
            server = await mcp_repo.get_server(session, server_id)
            if server is None:
                raise NotFound(f"mcp server not found: {server_id}")
            metadata = dict(server.oauth_metadata or {})
            token_endpoint = str(metadata.get("token_endpoint") or "")
            client_id = str(payload.get("c") or metadata.get("client_id") or "")
            auth = await self._client_auth(
                session,
                server,
                client_id=client_id,
                audience=token_endpoint,
            )
            bundle = await self._exchange(
                code=code,
                verifier=str(payload.get("v") or ""),
                client_id=client_id,
                auth=auth,
                redirect_uri=str(metadata.get("redirect_uri") or ""),
                token_endpoint=token_endpoint,
            )
            await self._store_tokens(session, server, bundle)
            server.auth_type = "oauth"
            server.status = "connected"
            server.last_error = None
            await session.commit()
        return server_id

    async def access_token(self, server_id: UUID) -> str:
        async with self._session_factory() as session:
            server = await mcp_repo.get_server(session, server_id)
            if server is None:
                raise OAuthError(f"mcp server not found: {server_id}")
            if server.auth_type != "oauth" or server.secret_id is None:
                raise OAuthError("mcp server is not authorized with oauth")
            secret = await session.get(Secret, server.secret_id)
            if secret is None:
                raise OAuthError("mcp oauth credential is missing")
            try:
                bundle = json.loads(
                    self._secret_service.decrypt(
                        secret.ciphertext,
                        secret.nonce,
                        secret.key_version,
                    )
                )
            except Exception as exc:  # noqa: BLE001 - corrupt bundle means re-auth
                raise OAuthError("stored oauth token is unreadable") from exc

            if not self._expiring(bundle):
                return str(bundle["access_token"])

            refreshed = await self._refresh(
                bundle,
                auth=await self._client_auth(
                    session,
                    server,
                    client_id=str(bundle.get("client_id") or ""),
                    audience=str(bundle.get("token_endpoint") or ""),
                ),
            )
            bundle.update(refreshed)
            await self._store_tokens(session, server, bundle)
        return str(bundle["access_token"])

    # ------------------------------------------------------------- internals

    async def _ensure_client(
        self,
        server: MCPServer,
        discovery: OAuthDiscovery,
        redirect_uri: str,
    ) -> str:
        metadata = dict(server.oauth_metadata or {})
        configured = str(metadata.get("client_id") or "")
        if configured:
            # A pre-registered client skips dynamic registration entirely.
            if metadata.get("redirect_uri") != redirect_uri:
                async with self._session_factory() as session:
                    stored = await mcp_repo.get_server(session, server.id)
                    if stored is not None:
                        stored.oauth_metadata = {
                            **dict(stored.oauth_metadata or {}),
                            **self._discovery_metadata(discovery),
                            "client_id": configured,
                            "redirect_uri": redirect_uri,
                        }
                        await session.commit()
            return configured
        if not discovery.registration_endpoint:
            raise OAuthError("authorization server does not support dynamic client registration")
        _validate(discovery.registration_endpoint, self._allow_loopback)
        document = {
            "client_name": "Reportify",
            "redirect_uris": [redirect_uri],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        }
        try:
            async with httpx2.AsyncClient(
                timeout=self._timeout,
                follow_redirects=False,
            ) as client:
                response = await client.post(
                    discovery.registration_endpoint,
                    json=document,
                )
        except httpx2.HTTPError as exc:
            raise OAuthError("oauth client registration failed") from exc
        if response.status_code not in {200, 201}:
            raise OAuthError(f"oauth client registration returned HTTP {response.status_code}")
        payload = response.json()
        client_id = str(payload.get("client_id") or "")
        if not client_id:
            raise OAuthError("oauth registration response has no client_id")

        async with self._session_factory() as session:
            stored = await mcp_repo.get_server(session, server.id)
            if stored is not None:
                stored.oauth_metadata = {
                    **metadata,
                    **self._discovery_metadata(discovery),
                    "client_id": client_id,
                    "redirect_uri": redirect_uri,
                }
                await session.commit()
        return client_id

    @staticmethod
    def _discovery_metadata(discovery: OAuthDiscovery) -> dict[str, Any]:
        return {
            "authorization_server": discovery.issuer,
            "authorization_endpoint": discovery.authorization_endpoint,
            "token_endpoint": discovery.token_endpoint,
            "registration_endpoint": discovery.registration_endpoint,
            "scopes_supported": list(discovery.scopes_supported),
        }

    async def _client_secret(
        self,
        session: AsyncSession,
        server: MCPServer,
    ) -> str | None:
        """Pre-registered client secret, stored encrypted by server slug."""
        name = CLIENT_SECRET_NAME.format(slug=server.slug)
        secret = await session.scalar(select(Secret).where(Secret.name == name))
        if secret is None:
            return None
        try:
            return self._secret_service.decrypt(
                secret.ciphertext,
                secret.nonce,
                secret.key_version,
            )
        except Exception:  # noqa: BLE001 - a corrupt client secret means re-auth
            logger.warning(
                "stored oauth client secret is unreadable",
                extra={"mcp_slug": server.slug},
            )
            return None

    async def _private_key(self, session: AsyncSession, server: MCPServer) -> str | None:
        """Pre-registered client private key (PEM), stored encrypted by slug."""
        name = CLIENT_KEY_NAME.format(slug=server.slug)
        secret = await session.scalar(select(Secret).where(Secret.name == name))
        if secret is None:
            return None
        try:
            return self._secret_service.decrypt(
                secret.ciphertext,
                secret.nonce,
                secret.key_version,
            )
        except Exception:  # noqa: BLE001 - a corrupt key means re-save the client
            logger.warning(
                "stored oauth private key is unreadable",
                extra={"mcp_slug": server.slug},
            )
            return None

    @staticmethod
    def _auth_method(server: MCPServer) -> str:
        metadata = server.oauth_metadata or {}
        return str(metadata.get("token_endpoint_auth_method") or "")

    @staticmethod
    def _auth_fields(
        *,
        method: str,
        client_id: str,
        audience: str,
        private_key: str | None,
        client_secret: str | None,
    ) -> dict[str, str]:
        """Token-endpoint client authentication for one request (M24)."""
        if method == "private_key_jwt" and private_key:
            return {
                "client_assertion_type": CLIENT_ASSERTION_TYPE,
                "client_assertion": client_assertion(
                    private_key,
                    client_id=client_id,
                    audience=audience,
                ),
            }
        return {"client_secret": client_secret} if client_secret else {}

    async def _client_auth(
        self,
        session: AsyncSession,
        server: MCPServer,
        *,
        client_id: str,
        audience: str,
    ) -> dict[str, str]:
        return self._auth_fields(
            method=self._auth_method(server),
            client_id=client_id,
            audience=audience,
            private_key=await self._private_key(session, server),
            client_secret=await self._client_secret(session, server),
        )

    async def _exchange(
        self,
        *,
        code: str,
        verifier: str,
        client_id: str,
        auth: dict[str, str],
        redirect_uri: str,
        token_endpoint: str,
    ) -> dict[str, Any]:
        if not token_endpoint:
            raise OAuthError("oauth metadata lost the token endpoint; restart authorization")
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": verifier,
            **auth,
        }
        payload = await self._post_token(token_endpoint, form)
        return self._bundle(payload, client_id=client_id, token_endpoint=token_endpoint)

    async def _refresh(
        self,
        bundle: dict[str, Any],
        *,
        auth: dict[str, str],
    ) -> dict[str, Any]:
        refresh_token = str(bundle.get("refresh_token") or "")
        if not refresh_token:
            raise OAuthError("oauth token expired and no refresh token is available")
        form = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": str(bundle.get("client_id") or ""),
            **auth,
        }
        payload = await self._post_token(
            str(bundle.get("token_endpoint") or ""),
            form,
        )
        refreshed = self._bundle(
            payload,
            client_id=str(bundle.get("client_id") or ""),
            token_endpoint=str(bundle.get("token_endpoint") or ""),
        )
        if not refreshed.get("refresh_token"):
            refreshed["refresh_token"] = refresh_token
        return refreshed

    async def _post_token(
        self,
        token_endpoint: str,
        data: dict[str, str],
    ) -> dict[str, Any]:
        status_code, payload = await self._post_json(token_endpoint, data)
        if status_code != 200:
            raise OAuthError(f"oauth token endpoint returned HTTP {status_code}")
        if not payload.get("access_token"):
            raise OAuthError("oauth token response has no access_token")
        return payload

    async def _post_json(
        self,
        url: str,
        data: dict[str, str],
    ) -> tuple[int, dict[str, Any]]:
        """POST a form and return ``(status, json)``; errors stay inspectable."""
        if not url:
            raise OAuthError("oauth endpoint is unknown")
        _validate(url, self._allow_loopback)
        try:
            async with httpx2.AsyncClient(
                timeout=self._timeout,
                follow_redirects=False,
            ) as client:
                response = await client.post(
                    url,
                    data=data,
                    headers={"Accept": "application/json"},
                )
        except httpx2.HTTPError as exc:
            raise OAuthError("oauth token request failed") from exc
        try:
            payload: Any = response.json()
        except ValueError:
            payload = {}
        return response.status_code, payload if isinstance(payload, dict) else {}

    # ----------------------------------------------------------- device grant

    async def _poll_device(self, device_session: DeviceSession) -> None:
        try:
            while True:
                remaining = device_session.expires_at - time.monotonic()
                if remaining <= 0:
                    self._finish(device_session, "expired", "device code expired")
                    return
                await asyncio.sleep(min(device_session.interval, remaining))
                if time.monotonic() >= device_session.expires_at:
                    self._finish(device_session, "expired", "device code expired")
                    return

                form = {
                    "grant_type": DEVICE_GRANT_TYPE,
                    "device_code": device_session.device_code,
                    "client_id": device_session.client_id,
                    **self._auth_fields(
                        method=device_session.auth_method,
                        client_id=device_session.client_id,
                        audience=device_session.token_endpoint,
                        private_key=device_session.private_key,
                        client_secret=device_session.client_secret,
                    ),
                }
                status_code, payload = await self._post_json(
                    device_session.token_endpoint,
                    form,
                )
                if status_code == 200 and payload.get("access_token"):
                    await self._complete_device(device_session, payload)
                    return

                error = str(payload.get("error") or "")
                if error == "authorization_pending":
                    continue
                if error == "slow_down":
                    device_session.interval += DEVICE_SLOW_DOWN_INCREMENT_SECONDS
                    continue
                if error == "expired_token":
                    self._finish(device_session, "expired", "device code expired")
                    return
                if error == "access_denied":
                    self._finish(device_session, "error", "authorization was denied")
                    return
                self._finish(
                    device_session,
                    "error",
                    f"device authorization failed: {error or 'HTTP ' + str(status_code)}",
                )
                return
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a background task must stay quiet
            logger.warning(
                "device authorization poll failed",
                extra={"error": str(exc)[:200]},
            )
            self._finish(device_session, "error", str(exc)[:200])

    async def _complete_device(
        self,
        device_session: DeviceSession,
        payload: dict[str, Any],
    ) -> None:
        bundle = self._bundle(
            payload,
            client_id=device_session.client_id,
            token_endpoint=device_session.token_endpoint,
        )
        async with self._session_factory() as session:
            server = await mcp_repo.get_server(session, device_session.server_id)
            if server is None:
                self._finish(device_session, "error", "mcp server disappeared")
                return
            await self._store_tokens(session, server, bundle)
            server.auth_type = "oauth"
            server.status = "connected"
            server.last_error = None
            await session.commit()
        self._finish(device_session, "authorized", None)
        logger.info(
            "device authorization completed",
            extra={"mcp_server_id": str(device_session.server_id)},
        )

    @staticmethod
    def _finish(
        device_session: DeviceSession,
        status: str,
        error: str | None,
    ) -> None:
        device_session.status = status
        device_session.error = error

    def _purge_devices(self) -> None:
        now = time.monotonic()
        stale = [
            key
            for key, item in self._devices.items()
            if item.status != "pending" and item.expires_at + DEVICE_FINISHED_TTL_SECONDS < now
        ]
        for key in stale:
            self._devices.pop(key, None)

    @staticmethod
    def _bundle(
        payload: dict[str, Any],
        *,
        client_id: str,
        token_endpoint: str,
    ) -> dict[str, Any]:
        expires_in = payload.get("expires_in")
        expires_at = None
        if isinstance(expires_in, int | float):
            expires_at = (datetime.now(UTC) + timedelta(seconds=float(expires_in))).isoformat()
        return {
            "access_token": str(payload["access_token"]),
            "refresh_token": (
                str(payload["refresh_token"]) if payload.get("refresh_token") else None
            ),
            "token_type": str(payload.get("token_type") or "Bearer"),
            "scope": payload.get("scope"),
            "expires_at": expires_at,
            "client_id": client_id,
            "token_endpoint": token_endpoint,
        }

    @staticmethod
    def _expiring(bundle: dict[str, Any]) -> bool:
        raw = bundle.get("expires_at")
        if not raw:
            return False
        try:
            expires_at = datetime.fromisoformat(str(raw))
        except ValueError:
            return True
        return expires_at <= datetime.now(UTC) + timedelta(seconds=REFRESH_SKEW_SECONDS)

    async def _store_tokens(
        self,
        session: AsyncSession,
        server: MCPServer,
        bundle: dict[str, Any],
    ) -> None:
        encrypted = self._secret_service.encrypt(json.dumps(bundle))
        secret = (
            await session.get(Secret, server.secret_id) if server.secret_id is not None else None
        )
        if secret is None:
            secret = Secret(
                name=TOKEN_SECRET_NAME.format(slug=server.slug),
                ciphertext=encrypted.ciphertext,
                nonce=encrypted.nonce,
                key_version=encrypted.key_version,
            )
            session.add(secret)
            await session.flush()
            server.secret_id = secret.id
        else:
            secret.ciphertext = encrypted.ciphertext
            secret.nonce = encrypted.nonce
            secret.key_version = encrypted.key_version
        await session.commit()
