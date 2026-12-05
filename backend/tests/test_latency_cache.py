"""The dashboard asks for the latency shifts twice at once; they are computed once."""

import datetime as dt
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import pytest

from app.services import blindspots

SEED = 20261203


def latency_frame(step_ms: float = 180.0) -> pd.DataFrame:
    days = pd.date_range("2026-01-01", periods=200)
    values = 800 + np.random.default_rng(SEED).normal(0, 15, len(days))
    values[120:] += step_ms
    return pd.DataFrame({"date": days, "device": "mobile", "value": values})


@pytest.fixture(autouse=True)
def empty_cache():
    blindspots._shift_cache.clear()
    yield
    blindspots._shift_cache.clear()


@pytest.fixture
def computations(monkeypatch):
    """Every real computation, in order."""
    calls = []
    compute = blindspots._find_latency_shifts

    def counted(*args):
        calls.append(args)
        return compute(*args)

    monkeypatch.setattr(blindspots, "_find_latency_shifts", counted)
    return calls


def test_the_same_series_is_computed_once(computations):
    first = blindspots.latency_shifts(latency_frame())
    second = blindspots.latency_shifts(latency_frame())
    assert [s.date for s in first] == [dt.date(2026, 5, 1)]
    assert second == first and second is not first
    assert len(computations) == 1
    assert first[0].magnitude == pytest.approx(180.0, abs=5.0)
    blindspots._shift_cache.clear()
    assert blindspots.latency_shifts(latency_frame()) == second  # recomputed, same numbers


def test_other_data_or_another_window_is_computed_again(computations):
    blindspots.latency_shifts(latency_frame())
    blindspots.latency_shifts(latency_frame(step_ms=240.0))
    assert blindspots.latency_shifts(latency_frame(), since=dt.date(2026, 6, 1)) == []
    assert len(computations) == 3


def test_concurrent_callers_share_one_computation(monkeypatch):
    started, release, calls = threading.Event(), threading.Event(), []

    def slow(*args):
        calls.append(args)
        started.set()
        assert release.wait(5)
        return []

    monkeypatch.setattr(blindspots, "_find_latency_shifts", slow)
    with ThreadPoolExecutor(3) as pool:
        owner = pool.submit(blindspots.latency_shifts, latency_frame())
        assert started.wait(5)
        waiting = [pool.submit(blindspots.latency_shifts, latency_frame()) for _ in range(2)]
        release.set()
        assert [f.result(5) for f in (owner, *waiting)] == [[], [], []]
    assert len(calls) == 1


def test_a_failure_is_raised_and_not_cached(monkeypatch):
    def broken(*args):
        raise RuntimeError("boom")

    monkeypatch.setattr(blindspots, "_find_latency_shifts", broken)
    with pytest.raises(RuntimeError):
        blindspots.latency_shifts(latency_frame())
    assert not blindspots._shift_cache


def test_only_the_latest_results_are_kept(computations, monkeypatch):
    monkeypatch.setattr(blindspots, "_SHIFT_CACHE_SIZE", 2)
    for step in (100.0, 150.0, 200.0):
        blindspots.latency_shifts(latency_frame(step_ms=step))
    assert len(blindspots._shift_cache) == 2
    blindspots.latency_shifts(latency_frame(step_ms=100.0))
    assert len(computations) == 4
