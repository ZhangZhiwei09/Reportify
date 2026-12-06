"""Layout invariants for every console page (M33, extended for phones in M41).

Pixel baselines would need one fixed rendering platform; these checks instead
pin the things that actually break: the shell must not scroll horizontally, the
navigation must stay complete, and each page must render its title without JS
errors. Phones (M41) swap the sidebar for a horizontal nav and make each card its
own scroll container.
"""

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

DESKTOP_VIEWPORTS = [(1280, 800), (1024, 768)]


def _assert_no_horizontal_scroll(page, label: str) -> None:
    metrics = page.evaluate(
        """() => ({
            scrollWidth: document.documentElement.scrollWidth,
            clientWidth: document.documentElement.clientWidth,
        })"""
    )
    assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, (
        f"{label}: page scrolls horizontally ({metrics})"
    )


@pytest.mark.parametrize(("width", "height"), DESKTOP_VIEWPORTS)
def test_pages_keep_the_shell_without_horizontal_scroll(
    browser, live_server, width, height
) -> None:
    context = browser.new_context(
        base_url=live_server,
        viewport={"width": width, "height": height},
    )
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        for path in PAGES:
            page.goto(path)
            expect(page.locator(".sidebar")).to_be_visible()
            expect(page.locator(".topbar h1")).not_to_be_empty()
            assert page.locator(".nav-item").count() == 9, path
            _assert_no_horizontal_scroll(page, f"{path} @ {width}px")
    finally:
        context.close()

    assert errors == []


def test_cards_do_not_escape_the_content_column(browser, live_server) -> None:
    context = browser.new_context(base_url=live_server, viewport={"width": 1024, "height": 768})
    page = context.new_page()
    try:
        page.goto("/reports")
        overflow = page.evaluate(
            """() => {
                const page_ = document.querySelector('main.page');
                const limit = page_.getBoundingClientRect().right + 1;
                return [...document.querySelectorAll('.card')]
                    .map((card) => card.getBoundingClientRect().right)
                    .filter((right) => right > limit);
            }"""
        )
        assert overflow == [], f"cards overflow the content column: {overflow}"
    finally:
        context.close()


@pytest.mark.parametrize(("width", "height"), [(390, 844), (360, 780)])
def test_phone_viewport_swaps_the_sidebar_for_a_nav_bar(
    browser, live_server, width, height
) -> None:
    """M41: at phone widths the nav turns horizontal and nothing widens the page."""
    context = browser.new_context(
        base_url=live_server,
        viewport={"width": width, "height": height},
    )
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        for path in PAGES:
            page.goto(path)
            expect(page.locator(".sidebar")).to_be_visible()
            expect(page.locator(".topbar h1")).not_to_be_empty()
            assert page.locator(".nav-item").count() == 9, path
            direction = page.evaluate(
                "() => getComputedStyle(document.querySelector('.sidebar')).flexDirection"
            )
            assert direction == "row", f"{path}: sidebar is still a column"
            _assert_no_horizontal_scroll(page, f"{path} @ {width}px")
    finally:
        context.close()

    assert errors == []
