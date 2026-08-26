"""Recording support for Pact contracts: matcher selection and contract file writing."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

IDEMPOTENT_METHODS = frozenset({"GET", "HEAD"})

TYPE_MATCHER: dict[str, Any] = {"match": "type"}

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
DATETIME_PATTERN = r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}"

_DATE_RE = re.compile(DATE_PATTERN)
_DATETIME_RE = re.compile(DATETIME_PATTERN)

_MISSING = object()


def _is_id_key(key: str, value: Any) -> bool:
    """An integer-valued key named ``id`` or ending ``_id`` is assumed server-assigned."""
    return isinstance(value, int) and not isinstance(value, bool) and (key == "id" or key.endswith("_id"))


def _date_matcher(value: Any) -> dict[str, Any] | None:
    """Return a regex matcher for an ISO-8601 date/datetime string, else None."""
    if not isinstance(value, str):
        return None
    if _DATETIME_RE.match(value):
        return {"match": "regex", "regex": DATETIME_PATTERN}
    if _DATE_RE.match(value):
        return {"match": "regex", "regex": DATE_PATTERN}
    return None


def _walk(node: Any, probe: Any, path: str, key: str, out: dict[str, dict[str, Any]]) -> None:
    """Walk a response body, accumulating one matcher per qualifying leaf into ``out``."""
    if isinstance(node, dict):
        for child_key, child in node.items():
            child_probe = probe.get(child_key, _MISSING) if isinstance(probe, dict) else _MISSING
            _walk(child, child_probe, f"{path}.{child_key}", child_key, out)
        return

    if isinstance(node, list):
        for index, child in enumerate(node):
            child_probe = probe[index] if isinstance(probe, list) and index < len(probe) else _MISSING
            _walk(child, child_probe, f"{path}[*]", key, out)
        return

    if probe is not _MISSING and probe != node:
        out[path] = {"matchers": [dict(TYPE_MATCHER)]}
        return

    if probe is not _MISSING:
        # Probed and stable — trust the observation over the heuristics.
        return

    if _is_id_key(key, node):
        out[path] = {"matchers": [dict(TYPE_MATCHER)]}
        return

    date_rule = _date_matcher(node)
    if date_rule is not None:
        out[path] = {"matchers": [date_rule]}


def select_matchers(
    body: Any,
    probe_body: Any | None,
    volatile_paths: Sequence[str],
) -> dict[str, Any]:
    """
    Choose Pact matchers for a recorded response body.

    Precedence per leaf: explicit ``volatile_paths``; then a difference between ``body`` and
    ``probe_body``; then integer id-like key names and ISO-8601 date/datetime strings; otherwise
    no rule at all, meaning the value is asserted by equality.

    Paths traversing a list collapse to ``[*]``, so one rule covers every element and the contract
    survives the list growing.

    Args:
        body: The recorded response body.
        probe_body: A second response body from an identical request, or None if not probed.
        volatile_paths: JSONPaths the author has declared volatile; these always win.

    Returns:
        The ``body`` section of a v3 ``matchingRules`` object.
    """
    out: dict[str, dict[str, Any]] = {}
    _walk(body, probe_body if probe_body is not None else _MISSING, "$", "", out)

    for path in volatile_paths:
        out[path] = {"matchers": [dict(TYPE_MATCHER)]}

    return out
