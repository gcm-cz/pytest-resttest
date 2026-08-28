"""Recording support for Pact contracts: matcher selection and contract file writing."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pytest_resttest.test_types.pact.models import (
    PactContract,
    PactInteraction,
    PactMeta,
    PactParty,
    PactRequest,
    PactResponse,
)

RECORD_OPTION = "--pact-record"
"""CLI flag enabling recording. Defined here so http.base can quote it without importing pytest_hooks."""

IDEMPOTENT_METHODS = frozenset({"GET", "HEAD"})

TYPE_MATCHER: dict[str, Any] = {"match": "type"}

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
DATETIME_PATTERN = r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:?\d{2})?$"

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
    if _DATETIME_RE.fullmatch(value):
        return {"match": "regex", "regex": DATETIME_PATTERN}
    if _DATE_RE.fullmatch(value):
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


PACT_SPECIFICATION_VERSION = "3.0.0"


def _load_or_create(path: Path, meta: PactMeta) -> PactContract:
    """Load an existing contract, or build an empty one for ``meta``."""
    if path.exists():
        return PactContract.model_validate(json.loads(path.read_text(encoding="utf-8")))

    return PactContract(
        consumer=PactParty(name=meta.consumer),
        provider=PactParty(name=meta.provider),
        interactions=[],
        metadata={"pactSpecification": {"version": PACT_SPECIFICATION_VERSION}},
    )


def record_interaction(
    path: Path,
    meta: PactMeta,
    description: str,
    request: PactRequest,
    response: PactResponse,
) -> None:
    """
    Merge one interaction into the contract file at ``path``, creating it if absent.

    An interaction is identified by ``description``: re-recording replaces the existing entry in
    place rather than appending, so repeated record runs converge instead of growing the file.

    Args:
        path: Contract file to write. Parent directories are created as needed.
        meta: Consumer/provider names, used only when creating a new contract.
        description: Interaction identity -- the test's name.
        request: The request as issued.
        response: The response as received, including any matching rules.
    """
    contract = _load_or_create(path, meta)
    interaction = PactInteraction(description=description, request=request, response=response)

    for index, existing in enumerate(contract.interactions):
        if existing.description == description:
            contract.interactions[index] = interaction
            break
    else:
        contract.interactions.append(interaction)

    payload = contract.model_dump(mode="json", exclude_none=True, by_alias=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
