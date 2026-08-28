"""Recording support for Pact contracts: matcher selection and contract file writing."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pytest_resttest.models.exceptions import RestAssertionError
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
"""A ``pact_secret``/``pact_volatile`` entry prefixed this way targets the request body."""

QUERY_PATH_PREFIX = "$query"
"""A ``pact_secret`` entry prefixed this way targets one query parameter."""

REDACTED = "[REDACTED]"
"""Placeholder a ``pact_secret`` path's value is replaced with when recorded."""

_QUERY_KEY_RE = re.compile(r"^\.([^.\[]+)$")

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
DATETIME_PATTERN = r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:?\d{2})?$"

_DATE_RE = re.compile(DATE_PATTERN)
_DATETIME_RE = re.compile(DATETIME_PATTERN)

_MISSING = object()


def _classify_target(path: str) -> tuple[str, str]:
    """
    Classify one ``pact_volatile``/``pact_secret`` entry by its target.

    Returns ``(kind, remainder)``: ``kind`` is ``"response"``, ``"request"``, or ``"query"``; for
    ``"response"`` ``remainder`` is ``path`` itself, for the others it is the part after the prefix
    (still starting with ``.`` or ``[``).

    Raises:
        RestAssertionError: ``path`` is neither a plain response JSONPath (``$``, ``$.field``,
            ``$[0]``, ...) nor a well-formed ``$request``/``$query`` target. A misspelled or
            otherwise unrecognised prefix must fail loudly rather than silently do nothing --
            recorded as a no-op it would look like the value was protected when it was not.
    """
    if path == "$" or path.startswith(("$.", "$[")):
        return "response", path

    for prefix, kind in ((REQUEST_PATH_PREFIX, "request"), (QUERY_PATH_PREFIX, "query")):
        if path == prefix:
            raise RestAssertionError(f"{path!r} names no field -- use e.g. {prefix}.field, not bare {prefix!r}.")
        if path.startswith((f"{prefix}.", f"{prefix}[")):
            return kind, path[len(prefix) :]

    raise RestAssertionError(
        f"Unrecognised pact target {path!r}. Use a plain response path ($.field, $[0], $[*], ...), "
        f"a {REQUEST_PATH_PREFIX}.field request path, or a {QUERY_PATH_PREFIX}.field query path."
    )


def validate_volatile_paths(paths: Sequence[str]) -> None:
    """
    Validate that every ``pact_volatile`` entry targets the response.

    ``pact_volatile`` always records the real value -- there is no request/query counterpart to
    redact, so a ``$request``/``$query`` entry here could only ever be a mistake (most likely
    intended for ``pact_secret``). Raising here turns that mistake into a loud failure instead of a
    silent no-op.

    Raises:
        RestAssertionError: An entry is malformed, or targets the request or query.
    """
    for path in paths:
        kind, _ = _classify_target(path)
        if kind != "response":
            raise RestAssertionError(
                f"pact_volatile only targets the response body; {path!r} targets the {kind}. "
                f"Use pact_secret to redact a {kind} value."
            )


def split_secret_paths(paths: Sequence[str]) -> tuple[list[str], list[str], list[str]]:
    """
    Classify ``pact_secret`` entries by target.

    Returns:
        ``(response_paths, request_paths, query_keys)``. ``response_paths``/``request_paths`` are
        plain JSONPaths ready for ``parse_path``/``resolve_paths``. ``query_keys`` are bare query
        parameter names (query has no nested structure to navigate).

    Raises:
        RestAssertionError: An entry is malformed (see ``_classify_target``), or a ``$query`` entry
            names more than a single parameter (query values have no nested structure).
    """
    response: list[str] = []
    request: list[str] = []
    query: list[str] = []

    for path in paths:
        kind, remainder = _classify_target(path)
        if kind == "response":
            response.append(remainder)
        elif kind == "request":
            request.append(f"${remainder}")
        else:
            match = _QUERY_KEY_RE.fullmatch(remainder)
            if not match:
                raise RestAssertionError(f"{path!r}: a {QUERY_PATH_PREFIX} target must be a single parameter name.")
            query.append(match.group(1))

    return response, request, query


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
    secret_paths: Sequence[str] = (),
) -> dict[str, Any]:
    """
    Choose Pact matchers for a recorded response body.

    Precedence per leaf: explicit ``volatile_paths``/``secret_paths``; then a difference between
    ``body`` and ``probe_body``; then integer id-like key names and ISO-8601 date/datetime strings;
    otherwise no rule at all, meaning the value is asserted by equality.

    Paths traversing a list collapse to ``[*]``, so one rule covers every element and the contract
    survives the list growing.

    Args:
        body: The recorded response body.
        probe_body: A second response body from an identical request, or None if not probed.
        volatile_paths: Response JSONPaths the author has declared volatile; these always win.
            Callers must pass only response-targeting paths -- see ``validate_volatile_paths``.
        secret_paths: Response JSONPaths the author has declared secret (see
            ``split_secret_paths``). A ``pact_secret`` response leaf is both redacted (by the
            caller, via ``redact_body``) and type-matched here -- the matcher is what keeps
            verification passing once the recorded value is a placeholder instead of the real one.

    Returns:
        The ``body`` section of a v3 ``matchingRules`` object.
    """
    out: dict[str, dict[str, Any]] = {}
    _walk(body, probe_body if probe_body is not None else _MISSING, "$", "", out)

    for path in (*volatile_paths, *secret_paths):
        out[path] = {"matchers": [dict(TYPE_MATCHER)]}

    return out


def _set_path(data: Any, tokens: list[str | int], value: Any) -> None:
    """Set the leaf navigated by ``tokens`` (as returned by ``resolve_paths``, so always concrete)."""
    node = data
    for token in tokens[:-1]:
        node = node[token]
    node[tokens[-1]] = value


def redact_body(body: Any, paths: Sequence[str]) -> Any:
    """
    Replace every value matched by one of ``paths`` (plain JSONPaths, no target prefix) with
    ``REDACTED``. Used for both the response body and the request body -- both are arbitrary JSON,
    so the same navigation applies to either.

    A path with no match in this particular body is a no-op: nothing is added or raised, so a field
    that only sometimes appears (or a typo caught earlier by ``_classify_target``, which this
    function never sees) behaves the same as any other unmatched leaf.

    Args:
        body: The body as it would otherwise be recorded.
        paths: Already-classified, prefix-stripped JSONPaths (from ``split_secret_paths``).

    Returns:
        A copy of ``body`` with matched leaves replaced by ``REDACTED``, or ``body`` unchanged if
        ``paths`` is empty or ``body`` is None.
    """
    if not paths or body is None:
        return body

    redacted = copy.deepcopy(body)
    for path in paths:
        for absolute_path, _ in resolve_paths(redacted, parse_path(path)):
            tokens = parse_path(absolute_path)
            if tokens:
                _set_path(redacted, tokens, REDACTED)

    return redacted


def redact_query(query: dict[str, list[str]] | str | None, keys: Sequence[str]) -> dict[str, list[str]] | str | None:
    """
    Replace every value of each query parameter named in ``keys`` with ``REDACTED``.

    Query parameters are a flat ``name -> [values]`` mapping (see ``PactRequest.query``), never
    nested JSON, so this redacts by key rather than by ``resolve_paths``/``parse_path`` navigation --
    each matched value is replaced individually so the list shape (and therefore the field's
    declared type) is preserved, rather than collapsing the whole entry to a bare string.

    A key absent from this particular request's query is a no-op, same as ``redact_body``.

    Args:
        query: The query as it would otherwise be recorded.
        keys: Bare parameter names (from ``split_secret_paths``).

    Returns:
        A copy of ``query`` with matched parameters' values replaced by ``REDACTED``, or ``query``
        unchanged if ``keys`` is empty, ``query`` is None, or ``query`` is a raw string (which has
        no per-parameter structure to redact into).
    """
    if not keys or not isinstance(query, dict):
        return query

    redacted = dict(query)
    for key in keys:
        if key in redacted:
            redacted[key] = [REDACTED for _ in redacted[key]]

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
