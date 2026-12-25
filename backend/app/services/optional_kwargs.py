"""Pass optional keyword arguments only to collaborators whose signature accepts them."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any


def accepts_keyword(function: Callable[..., Any], keyword: str) -> bool:
    parameters = inspect.signature(function).parameters.values()
    return any(
        parameter.name == keyword or parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in parameters
    )


def supported_kwargs(function: Callable[..., Any], **candidates: Any) -> dict[str, Any]:
    """The subset of `candidates` that `function` accepts, values passed through unchanged."""
    return {key: value for key, value in candidates.items() if accepts_keyword(function, key)}
