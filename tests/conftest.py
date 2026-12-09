import functools

import pytest

from formlens import synthetic
from formlens.analysis import analyze_sequence


@functools.lru_cache(maxsize=None)
def _make(key: str):
    return synthetic.make(key)


@functools.lru_cache(maxsize=None)
def _analyze(key: str, exercise: str):
    sc, seq, render = _make(key)
    return analyze_sequence(seq, exercise or sc.exercise, height_cm=sc.height_cm)


@pytest.fixture
def make():
    return _make


@pytest.fixture
def analyzed():
    """analyzed(scenario_key, exercise=<the scenario's exercise>) -> AnalysisResult (cached)."""
    def f(key, exercise=None):
        return _analyze(key, exercise or "")
    return f


@functools.lru_cache(maxsize=None)
def _analyze_at(key: str, yaw: float, world3d: bool = True):
    """Same scenario filmed from another camera position (yaw deg off its native view)."""
    over = {"yaw": yaw} if yaw else {}
    if not world3d:
        over["world3d"] = False
    sc, seq, render = synthetic.make(key, **over)
    return analyze_sequence(seq, sc.exercise, height_cm=sc.height_cm)


@pytest.fixture
def analyzed_at():
    """analyzed_at(scenario_key, yaw_deg, world3d=True) -> AnalysisResult (cached)."""
    return _analyze_at
