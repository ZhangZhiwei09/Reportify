"""HTML → PDF for report export (M30).

A report is a self-contained HTML file with inline ECharts; only a real browser
renders the canvases, so export uses headless Chromium through Playwright. The
browser binary is optional: when it is missing the API reports
``dependency_unavailable`` instead of failing with a 500.
"""

from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger(__name__)

CHART_SETTLE_MS = 400


class PdfUnavailable(RuntimeError):
    """Chromium (or Playwright) is not installed in this deployment."""


def _playwright_factory():
    """Import indirection: tests can replace this without a browser."""
    from playwright.sync_api import sync_playwright

    return sync_playwright


def render_pdf(html: str) -> bytes:
    """Render one HTML document to PDF bytes; raises ``PdfUnavailable``."""
    try:
        sync_playwright = _playwright_factory()
    except ImportError as exc:
        raise PdfUnavailable("playwright is not installed") from exc

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page()
                page.set_content(html, wait_until="load")
                # ECharts paints on canvas after load; let it settle before printing.
                page.wait_for_timeout(CHART_SETTLE_MS)
                return page.pdf(format="A4", print_background=True)
            finally:
                browser.close()
    except Exception as exc:  # noqa: BLE001 - any launch failure means unavailable
        raise PdfUnavailable(f"chromium is not available: {exc}") from exc


async def html_to_pdf(html: str) -> bytes:
    """Run the blocking browser work off the event loop."""
    return await asyncio.to_thread(render_pdf, html)
