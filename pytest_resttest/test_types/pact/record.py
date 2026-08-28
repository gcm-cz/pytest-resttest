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

SECRET_MATCHER: dict[str, Any] = {"match": "redacted"}
"""
Installed for a ``pact_secret`` response leaf instead of ``TYPE_MATCHER``. A placeholder cannot
preserve the real value's type -- an int or object redacted to the string ``REDACTED`` would fail a
``type`` matcher on the very next run -- so this accepts any value at all. See
``matching.apply_single_matcher``'s explicit ``"redacted"`` case.
"""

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


def _require_navigable(original: str, rooted: str) -> None:
    """
    ``rooted`` (a ``$``-prefixed path -- never the bare ``"$"`` itself; callers special-case that
    and never reach here) must parse to at least one token.

    A dangling trailing dot (``$.``, ``$request.``) parses to zero tokens -- the same as a bare
    ``$``/prefix -- but is not the same *intent*: the author wrote something after the prefix and
    it failed to parse, which is a mistake, not a deliberate "the whole body"/"names no field"
    declaration (both of those are handled by the caller before this is ever reached).

    Raises:
        RestAssertionError: ``rooted`` parses to no navigable segment.
    """
    if not parse_path(rooted):
        raise RestAssertionError(f"{original!r} is not a valid path -- nothing follows the prefix.")


def _classify_target(path: str) -> tuple[str, str]:
    """
    Classify one ``pact_volatile``/``pact_secret`` entry by its target.

    Returns ``(kind, remainder)``: ``kind`` is ``"response"``, ``"request"``, or ``"query"``; for
    ``"response"`` ``remainder`` is ``path`` itself, for the others it is the part after the prefix
    (still starting with ``.`` or ``[``).

    Raises:
        RestAssertionError: ``path`` is neither a plain response JSONPath (``$``, ``$.field``,
            ``$[0]``, ...) nor a well-formed ``$request``/``$query`` target -- including a bare
            prefix naming no field, or a prefix followed by nothing navigable (``$.``,
            ``$request.``). A misspelled, incomplete, or otherwise unrecognised target must fail
            loudly rather than silently do nothing -- recorded as a no-op it would look exactly
            like the value had been protected when it had not.
    """
    if path == "$":
        return "response", path

    if path.startswith(("$.", "$[")):
        _require_navigable(path, path)
        return "response", path

    for prefix, kind in ((REQUEST_PATH_PREFIX, "request"), (QUERY_PATH_PREFIX, "query")):
        if path == prefix:
            raise RestAssertionError(f"{path!r} names no field -- use e.g. {prefix}.field, not bare {prefix!r}.")
        if path.startswith((f"{prefix}.", f"{prefix}[")):
            remainder = path[len(prefix) :]
            _require_navigable(path, f"${remainder}")
            return kind, remainder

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


SecretPath = tuple[str, str]
"""``(original, normalized)``: ``original`` is the path exactly as declared (for error messages);
``normalized`` is ready for resolution -- a "$"-rooted JSONPath (response/request) or a bare
parameter name (query). Kept as a pair rather than ``normalized`` alone so a request/query path's
error message can still show what the author actually wrote, not the internal "$"-rerooted form."""


def split_secret_paths(paths: Sequence[str]) -> tuple[list[SecretPath], list[SecretPath], list[SecretPath]]:
    """
    Classify ``pact_secret`` entries by target.

    Returns:
        ``(response_paths, request_paths, query_keys)`` -- see ``SecretPath``.

    Raises:
        RestAssertionError: An entry is malformed (see ``_classify_target``), or a ``$query`` entry
            names more than a single parameter (query values have no nested structure).
    """
    response: list[SecretPath] = []
    request: list[SecretPath] = []
    query: list[SecretPath] = []

    for path in paths:
        kind, remainder = _classify_target(path)
        if kind == "response":
            response.append((path, remainder))
        elif kind == "request":
            request.append((path, f"${remainder}"))
        else:
            match = _QUERY_KEY_RE.fullmatch(remainder)
            if not match:
                raise RestAssertionError(f"{path!r}: a {QUERY_PATH_PREFIX} target must be a single parameter name.")
            query.append((path, match.group(1)))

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


def _shape(value: Any) -> str:
    """Describe ``value``'s shape without printing its content -- see ``_shape_at``."""
    if isinstance(value, dict):
        return f"an object with keys {sorted(value.keys())!r}"
    if isinstance(value, list):
        return f"a list of {len(value)} item{'' if len(value) == 1 else 's'}"
    return f"a {type(value).__name__}"


def _shape_at(body: Any, path: str) -> str:
    """
    Describe the shape of the deepest node reached while navigating ``path`` into ``body``, up to
    the first missing key/index -- key names (or a list length), never values.

    An error naming a failed ``pact_secret`` path must stay diagnosable without ever printing what
    the body actually contains: the body is exactly the thing a secret declaration exists to keep
    out of logs, and a typo'd path is the single most likely way to end up dumping it there anyway.
    """
    node = body
    for token in parse_path(path):
        if isinstance(token, int):
            if not isinstance(node, list) or token >= len(node):
                break
            node = node[token]
        elif isinstance(node, dict) and token in node:
            node = node[token]
        else:
            break
    return _shape(node)


def _resolve_secret_leaves(body: Any, paths: Sequence[SecretPath]) -> list[str]:
    """
    Resolve each ``pact_secret`` path against ``body``, returning the concrete absolute leaf paths
    matched (in declaration order; a path matching several leaves -- a wildcard -- contributes one
    entry per concrete leaf actually present). ``"$"`` resolves to the single path ``"$"``,
    meaning the whole body.

    This is the one place the pact_secret invariant is enforced: a declared secret path is either
    provably present here (so redaction and matcher installation both have something concrete to
    act on) or this raises. There is no third outcome where a path silently matches nothing.

    Args:
        body: The body (response or request) to resolve against.
        paths: Already-classified paths (see ``split_secret_paths``); empty is a no-op.

    Raises:
        RestAssertionError: ``body`` is None (this interaction has no body at all, so nothing a
            secret path could target exists), or a path matches zero leaves in this particular
            body -- including a field path against a non-dict/non-list body (a raw-string request
            body, for instance), which cannot be navigated at all.
    """
    if not paths:
        return []

    if body is None:
        raise RestAssertionError(f"pact_secret path {paths[0][0]!r} matched nothing: this interaction has no body.")

    resolved: list[str] = []
    for original, normalized in paths:
        if normalized == "$":
            resolved.append("$")
            continue

        matches = resolve_paths(body, parse_path(normalized))
        if not matches:
            raise RestAssertionError(
                f"pact_secret path {original!r} matched nothing in the recorded body ({_shape_at(body, normalized)})."
            )
        resolved.extend(absolute_path for absolute_path, _ in matches)

    return resolved


def select_matchers(
    body: Any,
    probe_body: Any | None,
    volatile_paths: Sequence[str],
    secret_paths: Sequence[SecretPath] = (),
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
            ``split_secret_paths``), resolved here against ``body`` the same way
            ``redact_body`` resolves them for the write -- the two can never disagree on which
            leaves are covered. Each resolved leaf gets ``SECRET_MATCHER`` (not ``TYPE_MATCHER``):
            the value's type is exactly what a placeholder cannot preserve, so a secret leaf must
            accept any value at all, not just any value of the original's type.

    Returns:
        The ``body`` section of a v3 ``matchingRules`` object.
    """
    out: dict[str, dict[str, Any]] = {}
    _walk(body, probe_body if probe_body is not None else _MISSING, "$", "", out)

    for path in volatile_paths:
        out[path] = {"matchers": [dict(TYPE_MATCHER)]}

    for absolute_path in _resolve_secret_leaves(body, secret_paths):
        out[absolute_path] = {"matchers": [dict(SECRET_MATCHER)]}

    return out


def _set_path(data: Any, tokens: list[str | int], value: Any) -> None:
    """Set the leaf navigated by ``tokens`` (as returned by ``resolve_paths``, so always concrete)."""
    node = data
    for token in tokens[:-1]:
        node = node[token]
    node[tokens[-1]] = value


def redact_body(body: Any, paths: Sequence[SecretPath]) -> Any:
    """
    Replace every value matched by one of ``paths`` with ``REDACTED`` -- or replace the whole body
    if ``"$"`` is among them, even when the body is a scalar or plain-text string rather than JSON.
    Used for both the response body and the request body; the same resolution applies to either.

    Field-level paths are all resolved against the ORIGINAL body before any mutation, so a ``"$"``
    entry mixed into the same list can't make an earlier-processed field path spuriously fail to
    resolve against an already-redacted (no longer navigable) value.

    Args:
        body: The body as it would otherwise be recorded.
        paths: pact_secret paths already classified as targeting this body (response or request;
            see ``split_secret_paths``).

    Returns:
        A copy of ``body`` with matched leaves replaced, or ``REDACTED`` itself if ``"$"`` was
        declared, or ``body`` unchanged if ``paths`` is empty. See ``_resolve_secret_leaves`` for
        when this raises instead.
    """
    if not paths:
        return body

    leaves = _resolve_secret_leaves(body, paths)
    if "$" in leaves:
        return REDACTED

    redacted = copy.deepcopy(body)
    for absolute_path in leaves:
        _set_path(redacted, parse_path(absolute_path), REDACTED)

    return redacted


def redact_query(query: dict[str, list[str]] | str | None, keys: Sequence[SecretPath]) -> dict[str, list[str]] | str | None:
    """
    Replace every value of each query parameter named in ``keys`` with ``REDACTED``.

    Query parameters are a flat ``name -> [values]`` mapping (see ``PactRequest.query``), never
    nested JSON, so this redacts by key rather than JSONPath navigation -- each matched value is
    replaced individually so the list shape (and therefore the field's declared type) is
    preserved, rather than collapsing the whole entry to a bare string.

    Args:
        query: The query as it would otherwise be recorded.
        keys: ``(original, bare parameter name)`` pairs (from ``split_secret_paths``).

    Returns:
        A copy of ``query`` with matched parameters' values replaced by ``REDACTED``, or ``query``
        unchanged if ``keys`` is empty.

    Raises:
        RestAssertionError: ``keys`` is non-empty but ``query`` has no per-parameter structure to
            redact into (None, or a raw query string), or a named key is absent from this
            particular request's recorded query -- same no-silent-third-outcome rule as
            ``redact_body``.
    """
    if not keys:
        return query

    if not isinstance(query, dict):
        raise RestAssertionError(f"pact_secret path {keys[0][0]!r} matched nothing: this request has no query parameters.")

    redacted = dict(query)
    for original, key in keys:
        if key not in redacted:
            raise RestAssertionError(f"pact_secret path {original!r} matched nothing in the recorded query ({_shape(redacted)}).")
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
