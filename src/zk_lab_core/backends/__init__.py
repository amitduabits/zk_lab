"""Proof-assistant adapters."""

from __future__ import annotations

from .base import (
    DEFAULT_TIMEOUT_SECONDS,
    ERROR,
    FAIL,
    PASS,
    Adapter,
    CheckOutcome,
)

__all__ = [
    "ADAPTERS",
    "DEFAULT_TIMEOUT_SECONDS",
    "ERROR",
    "FAIL",
    "PASS",
    "Adapter",
    "CheckOutcome",
    "get_adapter",
]

#: Populated in adapters.py to keep this module import-cheap.
ADAPTERS: dict[str, type[Adapter]] = {}


def get_adapter(name: str) -> type[Adapter]:
    from . import coq, easycrypt, lean4  # noqa: F401  (registers the adapters)

    if name not in ADAPTERS:
        raise KeyError(f"no adapter for backend {name!r}")
    return ADAPTERS[name]


def load_all() -> dict[str, type[Adapter]]:
    from . import coq, easycrypt, lean4  # noqa: F401

    return dict(ADAPTERS)
