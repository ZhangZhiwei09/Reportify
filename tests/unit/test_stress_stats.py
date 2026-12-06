"""Pure statistics of the queue load harness (M27)."""

from __future__ import annotations

from scripts.stress_queue import percentile, summarize


def test_percentile_uses_nearest_rank() -> None:
    values = [1.0, 2.0, 3.0, 4.0, 5.0]

    assert percentile(values, 0.50) == 3.0
    assert percentile(values, 0.95) == 5.0
    assert percentile(values, 0.90) == 5.0


def test_percentile_edge_cases() -> None:
    assert percentile([], 0.5) == 0.0
    assert percentile([7.0], 0.9) == 7.0
    assert percentile([0.5, 0.1], 0.0) == 0.1


def test_summarize_reports_throughput_and_tails() -> None:
    summary = summarize([0.2, 0.4, 0.6, 0.8], wall_seconds=2.0)

    assert summary["runs"] == 4
    assert summary["wall_seconds"] == 2.0
    assert summary["throughput_per_second"] == 2.0
    assert summary["p50_seconds"] == 0.4
    assert summary["p95_seconds"] == 0.8
    assert summary["max_seconds"] == 0.8


def test_summarize_without_runs_is_zero() -> None:
    assert summarize([], wall_seconds=0.0) == {
        "runs": 0,
        "wall_seconds": 0.0,
        "throughput_per_second": 0.0,
        "p50_seconds": 0.0,
        "p95_seconds": 0.0,
        "max_seconds": 0.0,
    }
