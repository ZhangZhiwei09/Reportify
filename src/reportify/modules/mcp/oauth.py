"""MCP OAuth 2.1: discovery, dynamic registration, PKCE and token refresh (M15).

Every URL that is fetched passes the same SSRF policy as MCP endpoints, and no
redirect is followed implicitly — a redirect could point at a private address.
Tokens live in the encrypted ``secret`` table; only non-secret metadata (endpoints,
client id, redirect uri) is cached on ``mcp_server``.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlsplit
from uuid import UUID

import httpx2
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
OAUTH_STATE_COOKIE = "reportify_oauth_state"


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
        raise OAuthError(
            "server did not publish oauth-protected-resource metadata"
        )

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

    methods = metadata.get("code_challenge_methods_supported")
    if methods is not None and "S256" not in methods:
        raise OAuthError("authorization server does not support PKCE S256")

    for endpoint in (authorization_endpoint, token_endpoint, registration_endpoint):
        if endpoint:
            _validate(endpoint, allow_loopback)

    return OAuthDiscovery(
        issuer=str(metadata.get("issuer") or issuer),
        authorization_endpoint=authorization_endpoint,
        token_endpoint=token_endpoint,
        registration_endpoint=registration_endpoint,
        scopes_supported=tuple(
            str(item) for item in metadata.get("scopes_supported") or ()
        ),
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
            authorization_url=(
                discovery.authorization_endpoint + separator + urlencode(query)
            ),
            state=state,
            redirect_uri=redirect_uri,
        )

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
            client_secret = await self._client_secret(session, server)
            bundle = await self._exchange(
                code=code,
                verifier=str(payload.get("v") or ""),
                client_id=str(payload.get("c") or metadata.get("client_id") or ""),
                client_secret=client_secret,
                redirect_uri=str(metadata.get("redirect_uri") or ""),
                token_endpoint=str(metadata.get("token_endpoint") or ""),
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
                client_secret=await self._client_secret(session, server),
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
            raise OAuthError(
                "authorization server does not support dynamic client registration"
            )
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
            raise OAuthError(
                f"oauth client registration returned HTTP {response.status_code}"
            )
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

    async def _exchange(
        self,
        *,
        code: str,
        verifier: str,
        client_id: str,
        client_secret: str | None,
        redirect_uri: str,
        token_endpoint: str,
    ) -> dict[str, Any]:
        if not token_endpoint:
            raise OAuthError(
                "oauth metadata lost the token endpoint; restart authorization"
            )
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": verifier,
        }
        if client_secret:
            form["client_secret"] = client_secret
        payload = await self._post_token(token_endpoint, form)
        return self._bundle(payload, client_id=client_id, token_endpoint=token_endpoint)

    async def _refresh(
        self,
        bundle: dict[str, Any],
        *,
        client_secret: str | None,
    ) -> dict[str, Any]:
        refresh_token = str(bundle.get("refresh_token") or "")
        if not refresh_token:
            raise OAuthError("oauth token expired and no refresh token is available")
        form = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": str(bundle.get("client_id") or ""),
        }
        if client_secret:
            form["client_secret"] = client_secret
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
        if not token_endpoint:
            raise OAuthError("oauth token endpoint is unknown")
        _validate(token_endpoint, self._allow_loopback)
        try:
            async with httpx2.AsyncClient(
                timeout=self._timeout,
                follow_redirects=False,
            ) as client:
                response = await client.post(
                    token_endpoint,
                    data=data,
                    headers={"Accept": "application/json"},
                )
        except httpx2.HTTPError as exc:
            raise OAuthError("oauth token request failed") from exc
        if response.status_code != 200:
            raise OAuthError(
                f"oauth token endpoint returned HTTP {response.status_code}"
            )
        payload = response.json()
        if not isinstance(payload, dict) or not payload.get("access_token"):
            raise OAuthError("oauth token response has no access_token")
        return payload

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
            expires_at = (
                datetime.now(UTC) + timedelta(seconds=float(expires_in))
            ).isoformat()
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
            await session.get(Secret, server.secret_id)
            if server.secret_id is not None
            else None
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
