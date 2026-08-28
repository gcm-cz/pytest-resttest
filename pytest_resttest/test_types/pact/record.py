"""Recording support for Pact contracts: matcher selection and contract file writing."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pytest_resttest.test_types.pact.matching import parse_path, resolve_paths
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

REQUEST_PATH_PREFIX = "$request"
"""
A ``pact_volatile`` entry prefixed this way targets the request body instead of the response.

``$request.refresh_token`` redacts the request; ``$.access_token`` (or any other path) type-matches
the response, as before -- one list, two targets, distinguished by prefix.
"""

REDACTED = "[REDACTED]"
"""Placeholder a request-targeting volatile path's value is replaced with when recorded."""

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
        volatile_paths: JSONPaths the author has declared volatile; these always win. Entries
            prefixed ``$request`` target the request instead and are ignored here -- see
            ``redact_request_body``.

    Returns:
        The ``body`` section of a v3 ``matchingRules`` object.
    """
    out: dict[str, dict[str, Any]] = {}
    _walk(body, probe_body if probe_body is not None else _MISSING, "$", "", out)

    for path in volatile_paths:
        if path.startswith(REQUEST_PATH_PREFIX):
            continue
        out[path] = {"matchers": [dict(TYPE_MATCHER)]}

    return out


def _set_path(data: Any, tokens: list[str | int], value: Any) -> None:
    """Set the leaf navigated by ``tokens`` (as returned by ``resolve_paths``, so always concrete)."""
    node = data
    for token in tokens[:-1]:
        node = node[token]
    node[tokens[-1]] = value


def redact_request_body(body: Any, volatile_paths: Sequence[str]) -> Any:
    """
    Replace every value matched by a ``$request``-prefixed volatile path with a placeholder.

    Unlike the response, the request carries no matching rules -- ``_pact_verify`` never reads
    ``interaction.request`` at all, so a matcher there would be inert. Redaction removes the value
    from what gets written instead: the secret must be absent from the file, not merely unasserted.

    A path with no match in this particular body is a no-op, same as an unmatched response-side
    volatile path.

    Args:
        body: The request body as it would otherwise be recorded.
        volatile_paths: The suite's full ``pact_volatile`` list; entries not prefixed ``$request``
            are ignored here (they target the response -- see ``select_matchers``).

    Returns:
        A copy of ``body`` with matched leaves replaced by ``REDACTED``, or ``body`` unchanged if
        nothing applies.
    """
    request_paths = [path for path in volatile_paths if path.startswith(REQUEST_PATH_PREFIX)]
    if not request_paths or body is None:
        return body

    redacted = copy.deepcopy(body)
    for path in request_paths:
        relative = "$" + path[len(REQUEST_PATH_PREFIX) :]
        for absolute_path, _ in resolve_paths(redacted, parse_path(relative)):
            tokens = parse_path(absolute_path)
            if tokens:
                _set_path(redacted, tokens, REDACTED)

    return redacted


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
