"""A real HTTP endpoint that records webhook deliveries (M12)."""

from __future__ import annotations

import threading
import time
from typing import Any

import uvicorn
from fastapi import FastAPI

from tests.integration.fake_mcp import free_port


class FakeWebhook:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.app = FastAPI()

        @self.app.post("/hook")
        async def hook(payload: dict[str, Any]) -> dict[str, bool]:
            self.events.append(payload)
            return {"ok": True}

        self.port = free_port()
        self._uvicorn = uvicorn.Server(
            uvicorn.Config(
                self.app,
                host="127.0.0.1",
                port=self.port,
                log_level="error",
            )
        )
        self._thread: threading.Thread | None = None

    def start(self) -> FakeWebhook:
        self._thread = threading.Thread(target=self._uvicorn.run, daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if getattr(self._uvicorn, "started", False):
                return self
            time.sleep(0.05)
        raise RuntimeError("fake webhook did not start")

    def stop(self) -> None:
        self._uvicorn.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=10)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/hook"
