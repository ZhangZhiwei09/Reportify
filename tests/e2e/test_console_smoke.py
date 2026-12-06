"""Console smoke tests in a real Chromium against a real uvicorn app (M28)."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

PAGES = [
    "/",
    "/analysis",
    "/reports",
    "/scheduler",
    "/sources",
    "/metadata",
    "/mcp",
    "/skills",
    "/templates",
    "/memory",
]


def test_every_page_renders_without_js_errors(console) -> None:
    for path in PAGES:
        console.page.goto(path)
        assert console.page.locator("h1, h2").first.is_visible(), path
        assert "Internal Server Error" not in console.page.content(), path

    assert console.errors == []


def test_conversation_round_trip_shows_the_reply(console) -> None:
    page = console.page
    page.goto("/analysis")

    page.click("#new-conversation")
    page.wait_for_selector("#conversation-list li")

    page.fill("#message-input", "生成一个测试分析")
    page.click("#message-form button[type=submit]")

    page.wait_for_selector("#message-list >> text=完成。", timeout=30_000)
    assert console.errors == []


def test_mcp_server_form_creates_a_server(console) -> None:
    page = console.page
    page.goto("/mcp")

    page.fill("input[name=name]", "E2E Server")
    page.fill("input[name=slug]", "e2e-server")
    page.fill("input[name=url]", "http://127.0.0.1:9/mcp")
    page.click("#server-form button[type=submit]")

    expect(page.locator("#server-list")).to_contain_text("E2E Server", timeout=15_000)
    assert console.errors == []


def test_memory_page_creates_searches_and_deletes(console) -> None:
    page = console.page
    page.goto("/memory")

    page.fill("#memory-form textarea[name=content]", "毛利率按（收入-成本）/收入 计算")
    page.select_option("#memory-form select[name=kind]", "definition")
    page.click("#memory-form button[type=submit]")
    expect(page.locator("#memory-list")).to_contain_text("毛利率按", timeout=15_000)

    page.fill("#memory-search-form input[name=q]", "毛利率")
    page.click("#memory-search-form button[type=submit]")
    expect(page.locator("#memory-search-results")).to_contain_text("毛利率按", timeout=15_000)

    page.locator("#memory-list li button").first.click()
    expect(page.locator("#memory-list")).not_to_contain_text("毛利率按", timeout=15_000)

    assert console.errors == []


def test_reports_page_lists_the_version_table(console) -> None:
    page = console.page
    page.goto("/reports")

    expect(page.locator("table thead")).to_contain_text("版本")
    expect(page.locator("table thead")).to_contain_text("生成时间")
    assert console.errors == []
