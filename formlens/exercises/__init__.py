"""Exercise plugin registry.

Every module in this package (except those starting with "_") is imported
automatically; ``BaseExercise`` subclasses with a ``key`` register themselves.
"""
from __future__ import annotations

import importlib
import os
import pkgutil
import warnings

from .base import (BODY_PARTS, REGISTRY, BaseExercise, ContourCheck, Metric, RepTag,
                   Rule, Variant)

_ORDER = ["legs", "chest", "back", "shoulders", "arms", "core"]


def _discover() -> None:
    for mod in pkgutil.iter_modules(__path__):
        if mod.name.startswith("_") or mod.name == "base":
            continue
        try:
            importlib.import_module(f"{__name__}.{mod.name}")
        except Exception as e:      # noqa: BLE001
            # FORMLENS_DEV_TOLERANT=1: a half-written plug-in must not take the
            # other exercises down while several are being developed in parallel
            if not os.environ.get("FORMLENS_DEV_TOLERANT"):
                raise
            warnings.warn(f"exercise module {mod.name} failed to import: {e!r}")


_discover()


def get_exercise(key: str) -> BaseExercise:
    if key not in REGISTRY:
        raise KeyError(f"unknown exercise {key!r}; available: {', '.join(REGISTRY)}")
    return REGISTRY[key]()


def list_exercises() -> list[dict]:
    items = [cls.info() for cls in REGISTRY.values()]
    items.sort(key=lambda d: (_ORDER.index(d["body_part"]) if d["body_part"] in _ORDER else 99,
                              getattr(REGISTRY[d["key"]], "order", 50)))
    return items


__all__ = ["BaseExercise", "Metric", "Rule", "Variant", "RepTag", "ContourCheck",
           "REGISTRY", "BODY_PARTS", "get_exercise", "list_exercises"]
