"""A real OAuth 2.1 authorization server for integration tests (M15).

It speaks the metadata, dynamic-registration, authorization-code + PKCE and
refresh flows over loopback, so the production code path is exercised end to end.
"""

from __future__ import annotations

import base64
import hashlib
import threading
import time
from typing import Any
from urllib.parse import urlencode

import uvicorn
from fastapi import FastAPI, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse

from tests.integration.fake_mcp import free_port


class FakeOAuthServer:
    def __init__(
        self,
        *,
        expires_in: int = 3600,
        authorization_server: str | None = None,
        client_id: str = "test-client",
        client_secret: str | None = None,
        allow_registration: bool = True,
    ) -> None:
        self.port = free_port()
        self.issuer = f"http://127.0.0.1:{self.port}"
        self.advertised_server = authorization_server or self.issuer
        self.expires_in = expires_in
        self.client_id = client_id
        self.client_secret = client_secret
        self.allow_registration = allow_registration
        self.codes: dict[str, dict[str, str]] = {}
        self.refresh_tokens: set[str] = set()
        self.access_tokens: set[str] = set()
        self.refresh_calls = 0
        self.token_calls = 0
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

        @app.post("/token")
        async def token(
            grant_type: str = Form(...),
            code: str | None = Form(default=None),
            code_verifier: str | None = Form(default=None),
            redirect_uri: str | None = Form(default=None),
            refresh_token: str | None = Form(default=None),
            client_id: str | None = Form(default=None),
            client_secret: str | None = Form(default=None),
        ) -> JSONResponse:
            self.token_calls += 1
            if self.client_secret is not None and client_secret != self.client_secret:
                return JSONResponse({"error": "invalid_client"}, status_code=401)
            if grant_type == "authorization_code":
                stored = self.codes.pop(code or "", None)
                if stored is None or code_verifier is None:
                    return JSONResponse({"error": "invalid_grant"}, status_code=400)
                digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
                expected = (
                    base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
                )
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
