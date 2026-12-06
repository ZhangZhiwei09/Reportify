"""MCP API models."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)

AuthType = Literal["none", "bearer", "oauth"]
RiskLevel = Literal["read", "write", "destructive"]


class MCPOptions(BaseModel):
    read_timeout_seconds: float = Field(default=60.0, gt=0, le=600)
    max_result_bytes: int = Field(default=200_000, ge=1_000, le=5_000_000)


class MCPServerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    slug: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]*$")
    url: str = Field(min_length=1, max_length=2048)
    auth_type: AuthType = "none"
    token: SecretStr | None = None
    oauth_client_id: str | None = Field(default=None, max_length=200)
    oauth_client_secret: SecretStr | None = None
    oauth_private_key: SecretStr | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    options: MCPOptions = Field(default_factory=MCPOptions)
    enabled: bool = True

    @field_validator("headers")
    @classmethod
    def _reject_secret_headers(cls, headers: dict[str, str]) -> dict[str, str]:
        for key in headers:
            if key.lower() in {"authorization", "cookie", "proxy-authorization"}:
                raise ValueError("credentials must be supplied via token, not headers")
        return headers

    @model_validator(mode="after")
    def _oauth_has_no_static_token(self) -> MCPServerCreate:
        if self.auth_type == "oauth" and self.token is not None:
            raise ValueError("oauth servers must not include a static token")
        if self.auth_type != "oauth" and (
            self.oauth_client_id is not None
            or self.oauth_client_secret is not None
            or self.oauth_private_key is not None
        ):
            raise ValueError("oauth client fields require auth_type=oauth")
        if self.oauth_client_secret is not None and not self.oauth_client_id:
            raise ValueError("oauth_client_secret requires oauth_client_id")
        if self.oauth_private_key is not None and not self.oauth_client_id:
            raise ValueError("oauth_private_key requires oauth_client_id")
        if self.oauth_client_secret is not None and self.oauth_private_key is not None:
            raise ValueError("choose either oauth_client_secret or oauth_private_key")
        return self


class MCPServerUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    url: str | None = Field(default=None, min_length=1, max_length=2048)
    auth_type: AuthType | None = None
    token: SecretStr | None = None
    oauth_client_id: str | None = Field(default=None, max_length=200)
    oauth_client_secret: SecretStr | None = None
    oauth_private_key: SecretStr | None = None
    headers: dict[str, str] | None = None
    options: MCPOptions | None = None
    enabled: bool | None = None


class MCPServerRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    transport: str
    url: str | None
    auth_type: str
    has_secret: bool = False
    headers: dict[str, Any] = Field(default_factory=dict)
    options: dict[str, Any] = Field(default_factory=dict)
    enabled: bool
    status: str
    last_tested_at: datetime | None
    last_error: str | None
    protocol_version: str | None
    server_info: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class MCPTestResult(BaseModel):
    ok: bool
    status: str
    tool_count: int = 0
    server_info: dict[str, Any] = Field(default_factory=dict)
    protocol_version: str | None = None
    error: str | None = None


class OAuthStart(BaseModel):
    """Where to send the browser for consent (M15)."""

    authorization_url: str
    redirect_uri: str


class OAuthDeviceStart(BaseModel):
    """Device grant: the operator enters a code on another device (M23)."""

    device_id: str
    user_code: str
    verification_uri: str
    verification_uri_complete: str | None = None
    expires_in: int
    interval: int
    status: Literal["pending"] = "pending"


class OAuthDeviceStatus(BaseModel):
    """Server-side state of one device authorization; never exposes the code."""

    device_id: str
    server_id: UUID
    status: Literal["pending", "authorized", "expired", "error"]
    user_code: str
    verification_uri: str
    error: str | None = None


class DiscoveryResult(BaseModel):
    server_id: UUID
    tools_discovered: int = 0
    tools_added: int = 0
    tools_updated: int = 0
    tools_removed: int = 0
    schema_changed: list[str] = Field(default_factory=list)
    status: str = "unknown"
    server_info: dict[str, Any] = Field(default_factory=dict)


class MCPToolView(BaseModel):
    id: UUID
    name: str
    model_name: str
    server_id: UUID
    server_slug: str
    display_name: str
    description: str
    risk_level: str
    enabled: bool
    requires_approval: bool
    granted: bool
    risk_acknowledged: bool


class GrantRequest(BaseModel):
    allowed: bool = True
    risk_level: RiskLevel | None = None
    risk_acknowledged: bool = False
