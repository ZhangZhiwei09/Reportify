"""A real OAuth 2.1 authorization server for integration tests (M15).

It speaks the metadata, dynamic-registration, authorization-code + PKCE and
refresh flows over loopback, so the production code path is exercised end to end.
"""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
from typing import Any
from urllib.parse import urlencode

import uvicorn
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from fastapi import FastAPI, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse

from tests.integration.fake_mcp import free_port


def _b64url_decode(value: str) -> str:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding).decode("utf-8")


def _b64url_decode_bytes(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


class FakeOAuthServer:
    def __init__(
        self,
        *,
        expires_in: int = 3600,
        authorization_server: str | None = None,
        client_id: str = "test-client",
        client_secret: str | None = None,
        allow_registration: bool = True,
        device: bool = False,
        device_interval: int = 1,
        device_expires_in: int = 30,
        device_auto_approve_after: int | None = None,
        device_deny_after: int | None = None,
        device_slow_down_polls: int = 0,
        require_private_key_jwt: bool = False,
        client_public_key_pem: str | None = None,
    ) -> None:
        self.port = free_port()
        self.issuer = f"http://127.0.0.1:{self.port}"
        self.advertised_server = authorization_server or self.issuer
        self.expires_in = expires_in
        self.client_id = client_id
        self.client_secret = client_secret
        self.allow_registration = allow_registration
        self.device = device
        self.device_interval = device_interval
        self.device_expires_in = device_expires_in
        self.device_auto_approve_after = device_auto_approve_after
        self.device_deny_after = device_deny_after
        self.device_slow_down_polls = device_slow_down_polls
        self.require_private_key_jwt = require_private_key_jwt
        self.client_public_key_pem = client_public_key_pem
        self.codes: dict[str, dict[str, str]] = {}
        self.device_codes: dict[str, dict[str, Any]] = {}
        self.refresh_tokens: set[str] = set()
        self.access_tokens: set[str] = set()
        self.refresh_calls = 0
        self.token_calls = 0
        self.device_polls = 0
        self.assertion_calls = 0
        self._counter = 0
        self.app = FastAPI()
        self._routes()
        self._uvicorn = uvicorn.Server(
            uvicorn.Config(
                self.app,
                host="127.0.0.1",
                port=self.port,
                log_level="error",
            )
        )
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------- lifecycle

    def start(self) -> FakeOAuthServer:
        self._thread = threading.Thread(target=self._uvicorn.run, daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if getattr(self._uvicorn, "started", False):
                return self
            time.sleep(0.05)
        raise RuntimeError("fake oauth server did not start")

    def stop(self) -> None:
        self._uvicorn.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=10)

    # ---------------------------------------------------------------- routes

    def _routes(self) -> None:
        app = self.app

        @app.get("/.well-known/oauth-protected-resource")
        async def protected_resource() -> dict[str, Any]:
            return {
                "resource": self.issuer,
                "authorization_servers": [self.advertised_server],
                "scopes_supported": ["mcp"],
            }

        @app.get("/.well-known/oauth-authorization-server")
        async def metadata() -> dict[str, Any]:
            document: dict[str, Any] = {
                "issuer": self.issuer,
                "authorization_endpoint": f"{self.issuer}/authorize",
                "token_endpoint": f"{self.issuer}/token",
                "scopes_supported": ["mcp"],
                "code_challenge_methods_supported": ["S256"],
            }
            if self.allow_registration:
                document["registration_endpoint"] = f"{self.issuer}/register"
            if self.device:
                document["device_authorization_endpoint"] = f"{self.issuer}/device"
            return document

        @app.post("/register")
        async def register(request: Request) -> JSONResponse:
            if not self.allow_registration:
                return JSONResponse({"error": "registration_disabled"}, status_code=404)
            body = await request.json()
            return JSONResponse(
                {
                    "client_id": self.client_id,
                    "redirect_uris": body.get("redirect_uris", []),
                    "token_endpoint_auth_method": "none",
                },
                status_code=201,
            )

        @app.get("/authorize")
        async def authorize(
            client_id: str,
            redirect_uri: str,
            state: str,
            code_challenge: str,
            code_challenge_method: str = "S256",
        ) -> RedirectResponse:
            if client_id != self.client_id or code_challenge_method != "S256":
                return RedirectResponse(
                    f"{redirect_uri}?error=invalid_request&state={state}",
                    status_code=302,
                )
            self._counter += 1
            code = f"code-{self._counter}"
            self.codes[code] = {
                "challenge": code_challenge,
                "redirect_uri": redirect_uri,
            }
            return RedirectResponse(
                f"{redirect_uri}?{urlencode({'code': code, 'state': state})}",
                status_code=302,
            )

        @app.post("/device")
        async def device_authorization(
            client_id: str | None = Form(default=None),
            scope: str | None = Form(default=None),
        ) -> JSONResponse:
            if not self.device:
                return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)
            self._counter += 1
            code = f"device-{self._counter}"
            user_code = f"CODE-{self._counter:04d}"
            self.device_codes[code] = {
                "state": "pending",
                "polls": 0,
                "deadline": time.monotonic() + self.device_expires_in,
                "client_id": client_id,
            }
            return JSONResponse(
                {
                    "device_code": code,
                    "user_code": user_code,
                    "verification_uri": f"{self.issuer}/device/verify",
                    "verification_uri_complete": (
                        f"{self.issuer}/device/verify?user_code={user_code}"
                    ),
                    "expires_in": self.device_expires_in,
                    "interval": self.device_interval,
                }
            )

        @app.post("/token")
        async def token(
            grant_type: str = Form(...),
            code: str | None = Form(default=None),
            code_verifier: str | None = Form(default=None),
            redirect_uri: str | None = Form(default=None),
            refresh_token: str | None = Form(default=None),
            client_id: str | None = Form(default=None),
            client_secret: str | None = Form(default=None),
            device_code: str | None = Form(default=None),
            client_assertion: str | None = Form(default=None),
            client_assertion_type: str | None = Form(default=None),
        ) -> JSONResponse:
            self.token_calls += 1
            if self.require_private_key_jwt:
                if client_assertion_type != (
                    "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
                ) or not self._verify_assertion(client_assertion, client_id):
                    return JSONResponse({"error": "invalid_client"}, status_code=401)
            if self.client_secret is not None and client_secret != self.client_secret:
                return JSONResponse({"error": "invalid_client"}, status_code=401)
            if grant_type == "urn:ietf:params:oauth:grant-type:device_code":
                return self._device_token(device_code)
            if grant_type == "authorization_code":
                stored = self.codes.pop(code or "", None)
                if stored is None or code_verifier is None:
                    return JSONResponse({"error": "invalid_grant"}, status_code=400)
                digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
                expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
                if expected != stored["challenge"]:
                    return JSONResponse({"error": "invalid_grant"}, status_code=400)
                if redirect_uri != stored["redirect_uri"]:
                    return JSONResponse({"error": "invalid_grant"}, status_code=400)
                return self._issue()
            if grant_type == "refresh_token":
                self.refresh_calls += 1
                if refresh_token not in self.refresh_tokens:
                    return JSONResponse({"error": "invalid_grant"}, status_code=400)
                return self._issue(refresh_token=refresh_token)
            return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)

    def _verify_assertion(self, token: str | None, client_id: str | None) -> bool:
        """Validate an RS256 client assertion the way a real AS would (M24)."""
        self.assertion_calls += 1
        if not token or self.client_public_key_pem is None:
            return False
        try:
            header_b64, claims_b64, signature_b64 = token.split(".")
            header = json.loads(_b64url_decode(header_b64))
            claims = json.loads(_b64url_decode(claims_b64))
            signature = _b64url_decode_bytes(signature_b64)
        except Exception:  # noqa: BLE001 - any malformed assertion is invalid
            return False
        if header.get("alg") != "RS256":
            return False
        public_key = serialization.load_pem_public_key(self.client_public_key_pem.encode("utf-8"))
        try:
            public_key.verify(
                signature,
                f"{header_b64}.{claims_b64}".encode("ascii"),
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
        except Exception:  # noqa: BLE001 - invalid signature
            return False
        if claims.get("iss") != client_id or claims.get("sub") != client_id:
            return False
        if claims.get("aud") != f"{self.issuer}/token":
            return False
        return int(claims.get("exp") or 0) > time.time()

    def _device_token(self, device_code: str | None) -> JSONResponse:
        """RFC 8628 §3.5 polling outcomes, driven by the test knobs."""
        stored = self.device_codes.get(device_code or "")
        if stored is None:
            return JSONResponse({"error": "invalid_grant"}, status_code=400)
        self.device_polls += 1
        stored["polls"] += 1
        if time.monotonic() > stored["deadline"]:
            return JSONResponse({"error": "expired_token"}, status_code=400)
        if stored["polls"] <= self.device_slow_down_polls:
            return JSONResponse({"error": "slow_down"}, status_code=400)
        if self.device_deny_after is not None and stored["polls"] >= self.device_deny_after:
            stored["state"] = "denied"
        if stored["state"] == "denied":
            return JSONResponse({"error": "access_denied"}, status_code=400)
        if (
            stored["state"] == "pending"
            and self.device_auto_approve_after is not None
            and stored["polls"] >= self.device_auto_approve_after
        ):
            stored["state"] = "approved"
        if stored["state"] != "approved":
            return JSONResponse({"error": "authorization_pending"}, status_code=400)
        return self._issue()

    def _issue(self, *, refresh_token: str | None = None) -> JSONResponse:
        self._counter += 1
        access = f"access-{self._counter}"
        refresh = refresh_token or f"refresh-{self._counter}"
        self.access_tokens.add(access)
        self.refresh_tokens.add(refresh)
        return JSONResponse(
            {
                "access_token": access,
                "refresh_token": refresh,
                "token_type": "Bearer",
                "expires_in": self.expires_in,
                "scope": "mcp",
            }
        )
