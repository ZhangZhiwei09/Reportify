"""``pdf.render_pdf`` maps missing browsers onto one error (M30)."""

from __future__ import annotations

import pytest

from reportify.modules.reports import pdf


class _BrokenPlaywright:
    """Stands in for ``sync_playwright()`` when the browser is missing."""

    def __call__(self):
        return self

    def __enter__(self):
        raise RuntimeError("Executable doesn't exist")

    def __exit__(self, *exc_info) -> bool:
        return False


def test_missing_playwright_becomes_pdf_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    def _missing():
        raise ImportError("no playwright")

    monkeypatch.setattr(pdf, "_playwright_factory", _missing)

    with pytest.raises(pdf.PdfUnavailable) as excinfo:
        pdf.render_pdf("<html></html>")

    assert "playwright is not installed" in str(excinfo.value)


def test_browser_launch_failure_becomes_pdf_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(pdf, "_playwright_factory", lambda: _BrokenPlaywright())

    with pytest.raises(pdf.PdfUnavailable) as excinfo:
        pdf.render_pdf("<html></html>")

    assert "chromium is not available" in str(excinfo.value)
