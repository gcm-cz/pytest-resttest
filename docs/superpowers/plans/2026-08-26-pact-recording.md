# Pact Recording Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let an existing HTTP test record its request/response as a Pact interaction and thereafter verify against that recording.

**Architecture:** A `pact:` annotation on `HttpTestBase` names a contract file. `evaluate_http_response` dispatches to record or verify depending on a `--pact-record` flag threaded through the run context. Matcher selection is a pure function with a precedence ladder (explicit paths → probe-discovered volatile leaves → name/format heuristics → equality). Recording reuses the existing `PactContract` pydantic models for serialisation, so recorded files are readable by `PactContractsTest` by construction.

**Tech Stack:** Python 3.12+, pydantic v2, pytest 9, pytest-asyncio (strict mode), httpx, orjson.

**Spec:** [docs/superpowers/specs/2026-08-26-pact-recording-design.md](../specs/2026-08-26-pact-recording-design.md)

## Global Constraints

- **Gate must pass before every commit**, exactly as CI runs it:
  `poetry run ruff format pytest_resttest` (reformats in place; CI runs `--diff`), then
  `poetry run ruff check pytest_resttest`, `poetry run mypy pytest_resttest`,
  `poetry run pylint pytest_resttest`, `poetry run pytest`.
  **pylint must exit 0** — check `echo $?`, not the printed score.
- `max-line-length = 130` (pylint), `max-args = 8`, `max-positional-arguments = 8`.
- Every public function, method and class needs a docstring — `missing-module-docstring` is the only docstring check disabled.
- `asyncio_mode = "strict"` — every async test needs an explicit `@pytest.mark.asyncio`.
- **Do not modify `PactContractsTest` or `PactInteractionTest`.** Verifying externally-authored contracts is out of scope; this work is an additional, inline path.
- **Do not change matching semantics** in `matching.py`. Task 8 appends to a failure *message* only.
- Emitted `matchingRules` use Pact **v3** shape: `{"body": {"$.path": {"matchers": [{"match": "type"}]}}}`.
- Written contracts declare `metadata.pactSpecification.version = "3.0.0"`.
- Contract JSON is written with **sorted keys and a trailing newline** so diffs are stable.
- No new runtime dependencies.

---

## File Structure

| File | Responsibility |
|------|----------------|
| `pytest_resttest/test_types/pact/record.py` | **NEW.** `select_matchers()` (matcher precedence ladder, pure) and `record_interaction()` (build, merge, write). No HTTP, no pytest. |
| `pytest_resttest/test_types/pact/models.py` | **MODIFY.** Add `PactMeta`. |
| `pytest_resttest/models/suite.py` | **MODIFY.** `PartialSuite.pact_meta` + a validator requiring it when any test carries `pact`. |
| `pytest_resttest/test_types/http/base.py` | **MODIFY.** `HttpTestBase` gains `pact` / `pact_probe` / `pact_volatile`; `__call__` performs the probe fetch; `evaluate_http_response` dispatches record-or-verify. |
| `pytest_resttest/pytest_hooks.py` | **MODIFY.** `pytest_addoption(--pact-record)`, `pytest_configure` CI guard, inject `pact_record` + `suite_dir` into the run context. |
| `pytest_resttest/test_types/pact/matching.py` | **MODIFY.** Volatile-leaf hint appended to failure messages. |
| `tests/test_pact_record_matchers.py` | **NEW.** Unit tests for `select_matchers()`. |
| `tests/test_pact_record_file.py` | **NEW.** Unit tests for `record_interaction()`. |
| `tests/test_pact_record.py` | **NEW.** End-to-end record/verify tests, following `tests/test_pact_e2e.py`. |
| `README.md` | **MODIFY.** Document the three new `tests::http` keys and `pact_meta`. |
| `examples/pact_record/` | **NEW.** Runnable example, following the `examples/*/` convention. |

---

## Background an implementer needs

**How a test runs.** `pytest_hooks.YamlFile.collect()` builds one `YamlTest` (a pytest Item) per test spec. `YamlTest._run_test()` calls `self.suite.run_test(self.spec, stack, context)`. For HTTP tests that reaches `HttpTestBase.__call__`:

```python
async def __call__(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> None:
    session = await self.client(self.target or suite.defaults.target, exit_stack, context)
    request_args = await self.build_request_args(suite, exit_stack, context)

    resp = await session.request(**request_args)
    try:
        await self.evaluate_http_response(resp, {**context, "request": request_args})
    finally:
        session.cookies.clear()
```

`evaluate_http_response` (base.py:737) evaluates status and `response`, then raises `RestAssertionError` if anything failed. This is the extension point `PactInteractionTest` already overrides.

**Why the flag travels in `context`.** The `--pact-record` value and the suite directory both live on the pytest Item, not on the `Suite` model (`Suite` does not store its own path — `collect()` uses `self.path.parent`). Passing them through `context` keeps `HttpTestBase` free of pytest globals and lets the e2e tests, which construct a `Suite` in Python and call `run_test` directly, set them explicitly.

**Path syntax.** `matching.parse_path` accepts `$`, `.field`, `[0]` and `[*]`; `_resolve` expands `*` over both lists and dicts. Collapsing array indices to `[*]` therefore works and keeps a contract stable when a list grows.

**Array partial semantics.** `_compare` zips expected and actual arrays and only compares lengths when `partial` is false. With the default `partial=True`, a longer actual array does not fail — this is what makes an added element non-breaking.

---

### Task 1: Matcher selection

**Files:**
- Create: `pytest_resttest/test_types/pact/record.py`
- Test: `tests/test_pact_record_matchers.py`

**Interfaces:**
- Consumes: nothing (pure function, first task).
- Produces:
  ```python
  IDEMPOTENT_METHODS: frozenset[str]  # {"GET", "HEAD"}

  def select_matchers(
      body: Any,
      probe_body: Any | None,
      volatile_paths: Sequence[str],
  ) -> dict[str, Any]:
      """Returns the v3 body matchingRules section: {"$.path": {"matchers": [...]}}"""
  ```

Precedence per leaf, first match wins:

1. a path listed in `volatile_paths` → `{"match": "type"}`
2. `probe_body` is not `None` and the leaf differs between `body` and `probe_body` → `{"match": "type"}`
3. key is `id` or ends `_id` **and** the value is an `int` → `{"match": "type"}`
4. value is a `str` parsing as ISO-8601 date or datetime → `{"match": "regex"}` with the matching pattern
5. otherwise → no rule (equality)

Paths traversing a list collapse to `[*]`: if a relative path qualifies for a matcher in **any** element, one `[*]` rule is emitted for it.

- [ ] **Step 1: Write the failing tests**

```python
"""Unit tests for Pact matcher selection during recording."""

from __future__ import annotations

from typing import Any

from pytest_resttest.test_types.pact.record import IDEMPOTENT_METHODS, select_matchers

TYPE_RULE: dict[str, Any] = {"matchers": [{"match": "type"}]}


def test_plain_values_get_no_rules() -> None:
    """A body of stable non-id, non-date scalars records as pure equality."""
    assert select_matchers({"display": "badge", "count": 3}, None, []) == {}


def test_explicit_volatile_path_wins() -> None:
    """A path in volatile_paths is type-matched even when nothing else would flag it."""
    assert select_matchers({"rank": "a0z"}, None, ["$.rank"]) == {"$.rank": TYPE_RULE}


def test_probe_difference_marks_leaf_volatile() -> None:
    """A leaf whose value differs between the two probe bodies is type-matched."""
    rules = select_matchers({"id": 1, "name": "x"}, {"id": 2, "name": "x"}, [])
    assert rules == {"$.id": TYPE_RULE}


def test_probe_stable_leaf_stays_equality() -> None:
    """A leaf identical across both probe bodies keeps equality, even if id-named."""
    assert select_matchers({"id": 7}, {"id": 7}, []) == {}


def test_id_heuristic_applies_without_probe() -> None:
    """Without a probe body, integer id-like keys fall back to the name heuristic."""
    rules = select_matchers({"id": 1, "product_id": 2, "name": "x"}, None, [])
    assert rules == {"$.id": TYPE_RULE, "$.product_id": TYPE_RULE}


def test_id_heuristic_ignores_non_integer_ids() -> None:
    """A string id is not assumed volatile — subject ids are stable identifiers."""
    assert select_matchers({"subject_id": "user-42"}, None, []) == {}


def test_datetime_string_gets_regex_matcher() -> None:
    """An ISO-8601 datetime records a regex matcher rather than equality."""
    rules = select_matchers({"created_at": "2026-08-26T09:44:37"}, None, [])
    assert rules["$.created_at"]["matchers"][0]["match"] == "regex"


def test_date_string_gets_regex_matcher() -> None:
    """An ISO-8601 date records a regex matcher distinct from the datetime one."""
    rules = select_matchers({"planned_date": "2026-08-26"}, None, [])
    assert rules["$.planned_date"]["matchers"][0]["match"] == "regex"


def test_non_date_string_stays_equality() -> None:
    """A string that merely contains digits is not treated as a date."""
    assert select_matchers({"code": "20260826000010"}, None, []) == {}


def test_nested_paths_are_emitted_fully() -> None:
    """Rules for nested objects carry their whole dotted path."""
    rules = select_matchers({"product": {"id": 5, "name": "x"}}, None, [])
    assert rules == {"$.product.id": TYPE_RULE}


def test_array_leaves_collapse_to_wildcard() -> None:
    """One [*] rule covers a leaf across every element, so the contract survives growth."""
    body = {"fields": [{"id": 1, "label": "A"}, {"id": 2, "label": "B"}]}
    assert select_matchers(body, None, []) == {"$.fields[*].id": TYPE_RULE}


def test_wildcard_emitted_when_any_element_qualifies() -> None:
    """A leaf volatile in only one element still yields a single wildcard rule."""
    body = {"rows": [{"v": 1}, {"v": 2}]}
    probe = {"rows": [{"v": 1}, {"v": 99}]}
    assert select_matchers(body, probe, []) == {"$.rows[*].v": TYPE_RULE}


def test_top_level_array_body() -> None:
    """A list response body is walked the same way as an object body."""
    assert select_matchers([{"id": 1}], None, []) == {"$[*].id": TYPE_RULE}


def test_null_and_empty_containers_are_safe() -> None:
    """Nulls and empty containers produce no rules and do not raise."""
    assert select_matchers({"a": None, "b": [], "c": {}}, None, []) == {}


def test_probe_shape_mismatch_falls_back_to_heuristics() -> None:
    """If the probe body has a different shape, comparison is skipped for missing leaves."""
    rules = select_matchers({"id": 1, "extra": "x"}, {"id": 1}, [])
    assert rules == {}


def test_idempotent_methods_constant() -> None:
    """Only GET and HEAD are treated as safe to issue twice."""
    assert IDEMPOTENT_METHODS == frozenset({"GET", "HEAD"})
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `poetry run pytest tests/test_pact_record_matchers.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'pytest_resttest.test_types.pact.record'`

- [ ] **Step 3: Implement `record.py`**

```python
"""Recording support for Pact contracts: matcher selection and contract file writing."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

IDEMPOTENT_METHODS = frozenset({"GET", "HEAD"})

TYPE_MATCHER: dict[str, Any] = {"match": "type"}

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}")

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
DATETIME_PATTERN = r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}"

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

    # Leaf.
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `poetry run pytest tests/test_pact_record_matchers.py -v`
Expected: PASS (16 tests)

- [ ] **Step 5: Run the gate**

```bash
poetry run ruff format pytest_resttest && poetry run ruff check pytest_resttest \
  && poetry run mypy pytest_resttest && poetry run pylint pytest_resttest; echo "PYLINT=$?"
```
Expected: clean, `PYLINT=0`.

- [ ] **Step 6: Commit**

```bash
git add pytest_resttest/test_types/pact/record.py tests/test_pact_record_matchers.py
git commit -m "feat(pact): matcher selection for contract recording"
```

---

### Task 2: Contract file writing

**Files:**
- Modify: `pytest_resttest/test_types/pact/models.py`
- Modify: `pytest_resttest/test_types/pact/record.py`
- Test: `tests/test_pact_record_file.py`

**Interfaces:**
- Consumes: `select_matchers` from Task 1; existing `PactContract`, `PactInteraction`, `PactRequest`, `PactResponse` from `models.py`.
- Produces:
  ```python
  class PactMeta(BaseModel):
      consumer: str
      provider: str

  def record_interaction(
      path: Path,
      meta: PactMeta,
      description: str,
      request: PactRequest,
      response: PactResponse,
  ) -> None:
      """Merge one interaction into the contract at `path`, creating the file if absent."""
  ```

- [ ] **Step 1: Write the failing tests**

```python
"""Unit tests for writing and merging recorded Pact contract files."""

from __future__ import annotations

import json
from pathlib import Path

from pytest_resttest.test_types.pact.models import PactContract, PactMeta, PactRequest, PactResponse
from pytest_resttest.test_types.pact.record import record_interaction

META = PactMeta(consumer="frontend", provider="warehouse-api")


def _request() -> PactRequest:
    return PactRequest(method="GET", path="/products/1")


def _response(body: object, rules: dict[str, object] | None = None) -> PactResponse:
    return PactResponse(status=200, body=body, matchingRules={"body": rules} if rules else None)


def test_creates_contract_file(tmp_path: Path) -> None:
    """Recording into a nonexistent path writes a complete, parseable contract."""
    target = tmp_path / "contracts" / "c.json"
    record_interaction(target, META, "get product", _request(), _response({"id": 1}))

    contract = PactContract.model_validate(json.loads(target.read_text()))
    assert contract.consumer.name == "frontend"
    assert contract.provider.name == "warehouse-api"
    assert [i.description for i in contract.interactions] == ["get product"]


def test_declares_pact_v3_metadata(tmp_path: Path) -> None:
    """The written file declares the Pact specification version it uses."""
    target = tmp_path / "c.json"
    record_interaction(target, META, "get product", _request(), _response({"id": 1}))

    data = json.loads(target.read_text())
    assert data["metadata"]["pactSpecification"]["version"] == "3.0.0"


def test_second_description_appends(tmp_path: Path) -> None:
    """Two differently-named interactions accumulate in one contract file."""
    target = tmp_path / "c.json"
    record_interaction(target, META, "get product", _request(), _response({"id": 1}))
    record_interaction(target, META, "list products", _request(), _response([{"id": 1}]))

    contract = PactContract.model_validate(json.loads(target.read_text()))
    assert [i.description for i in contract.interactions] == ["get product", "list products"]


def test_same_description_replaces_in_place(tmp_path: Path) -> None:
    """Re-recording an interaction updates it rather than appending a duplicate."""
    target = tmp_path / "c.json"
    record_interaction(target, META, "get product", _request(), _response({"id": 1}))
    record_interaction(target, META, "get product", _request(), _response({"id": 2}))

    contract = PactContract.model_validate(json.loads(target.read_text()))
    assert len(contract.interactions) == 1
    assert contract.interactions[0].response.body == {"id": 2}


def test_replacement_preserves_order(tmp_path: Path) -> None:
    """Updating an earlier interaction leaves the file's interaction order unchanged."""
    target = tmp_path / "c.json"
    record_interaction(target, META, "a", _request(), _response({"id": 1}))
    record_interaction(target, META, "b", _request(), _response({"id": 2}))
    record_interaction(target, META, "a", _request(), _response({"id": 3}))

    contract = PactContract.model_validate(json.loads(target.read_text()))
    assert [i.description for i in contract.interactions] == ["a", "b"]


def test_matching_rules_round_trip(tmp_path: Path) -> None:
    """Recorded matching rules survive serialisation unchanged."""
    target = tmp_path / "c.json"
    rules = {"$.id": {"matchers": [{"match": "type"}]}}
    record_interaction(target, META, "get product", _request(), _response({"id": 1}, rules))

    contract = PactContract.model_validate(json.loads(target.read_text()))
    assert contract.interactions[0].response.matchingRules == {"body": rules}


def test_written_json_is_stable(tmp_path: Path) -> None:
    """Output has sorted keys and a trailing newline so diffs stay readable."""
    target = tmp_path / "c.json"
    record_interaction(target, META, "get product", _request(), _response({"b": 1, "a": 2}))

    text = target.read_text()
    assert text.endswith("\n")
    assert json.loads(text) == json.loads(json.dumps(json.loads(text), sort_keys=True))
    assert text == json.dumps(json.loads(text), indent=2, sort_keys=True) + "\n"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `poetry run pytest tests/test_pact_record_file.py -v`
Expected: FAIL — `ImportError: cannot import name 'PactMeta'`

- [ ] **Step 3: Add `PactMeta` to `models.py`**

Append to `pytest_resttest/test_types/pact/models.py`:

```python
class PactMeta(BaseModel):
    """Consumer and provider names written into a recorded contract file."""

    consumer: str
    provider: str
```

- [ ] **Step 4: Add `record_interaction` to `record.py`**

Add these imports at the top of `record.py`:

```python
import json
from pathlib import Path

from pytest_resttest.test_types.pact.models import (
    PactContract,
    PactInteraction,
    PactMeta,
    PactParty,
    PactRequest,
    PactResponse,
)
```

and append:

```python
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
        description: Interaction identity — the test's name.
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
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `poetry run pytest tests/test_pact_record_file.py -v`
Expected: PASS (7 tests)

If `test_written_json_is_stable` fails on the exact-text assertion, the cause is `model_dump` emitting a key ordering that `sort_keys=True` then reorders — the assertion compares the file against a re-dump of its own parse, so it can only fail if `indent`/`sort_keys` differ from what was written. Fix the writer, not the test.

- [ ] **Step 6: Run the gate**

```bash
poetry run ruff format pytest_resttest && poetry run ruff check pytest_resttest \
  && poetry run mypy pytest_resttest && poetry run pylint pytest_resttest; echo "PYLINT=$?"
```

- [ ] **Step 7: Commit**

```bash
git add pytest_resttest/test_types/pact/models.py pytest_resttest/test_types/pact/record.py tests/test_pact_record_file.py
git commit -m "feat(pact): write and merge recorded contract files"
```

---

### Task 3: Suite-level `pact_meta`

**Files:**
- Modify: `pytest_resttest/models/suite.py`
- Test: `tests/test_pact_record_file.py` (append)

**Interfaces:**
- Consumes: `PactMeta` from Task 2; `HttpTestBase.pact` is referenced by the validator but added in Task 5 — the validator must therefore use `getattr(test, "pact", None)` so it is correct both before and after Task 5.
- Produces: `PartialSuite.pact_meta: PactMeta | None`.

A recording test needs consumer and provider names. Requiring them at load time turns a missing key into a clear collection error rather than a failure deep inside a run.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_pact_record_file.py`:

```python
import pytest
from pydantic import ValidationError

from pytest_resttest import Suite


def test_suite_accepts_pact_meta() -> None:
    """A suite may declare consumer/provider names for recording."""
    suite = Suite.model_validate(
        {
            "name": "s",
            "pact_meta": {"consumer": "frontend", "provider": "api"},
            "defaults": {"target": "http://localhost"},
            "tests": [{"name": "t", "method": "GET", "endpoint": "/x", "pact": "c.json"}],
        }
    )
    assert suite.pact_meta is not None
    assert suite.pact_meta.consumer == "frontend"


def test_suite_without_pact_meta_is_fine_when_nothing_records() -> None:
    """pact_meta stays optional for suites that use no pact annotation."""
    suite = Suite.model_validate(
        {
            "name": "s",
            "defaults": {"target": "http://localhost"},
            "tests": [{"name": "t", "method": "GET", "endpoint": "/x"}],
        }
    )
    assert suite.pact_meta is None


def test_pact_annotation_without_meta_fails_at_load() -> None:
    """A recording test in a suite with no pact_meta is rejected when the suite loads."""
    with pytest.raises(ValidationError, match="pact_meta"):
        Suite.model_validate(
            {
                "name": "s",
                "defaults": {"target": "http://localhost"},
                "tests": [{"name": "t", "method": "GET", "endpoint": "/x", "pact": "c.json"}],
            }
        )
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `poetry run pytest tests/test_pact_record_file.py -k pact_meta -v`
Expected: FAIL — `pact_meta` is not a field, so `test_suite_accepts_pact_meta` gets `None` and the rejection test does not raise.

- [ ] **Step 3: Add the field and validator**

In `pytest_resttest/models/suite.py`, import `PactMeta` inside the validator to avoid a cyclic import (the pact package imports from `suite`), matching the existing `ensure_target_is_specified` pattern which imports `HttpTestBase` function-locally.

Add to `PartialSuite`, immediately after `defaults`:

```python
    pact_meta: PactMeta | None = None
```

with a module-level `from pytest_resttest.test_types.pact.models import PactMeta` **only if** that does not introduce a cycle; if it does, declare the annotation as a string and rebuild. Verify with `poetry run python -c "import pytest_resttest"`.

Add to `Suite` alongside `ensure_target_is_specified`:

```python
    @model_validator(mode="after")
    def ensure_pact_meta_when_recording(self) -> Self:
        """
        Validate that a suite containing a recording test declares consumer/provider names.

        Raises:
            ValueError: If any test carries ``pact`` while the suite has no ``pact_meta``.
        """
        if self.pact_meta is not None:
            return self

        for test in self.tests:
            if getattr(test, "pact", None):
                raise ValueError(
                    f"Test {test.name!r} declares 'pact' but the suite has no 'pact_meta'. "
                    "Add 'pact_meta: {consumer: ..., provider: ...}' at suite level."
                )

        return self
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `poetry run pytest tests/test_pact_record_file.py -v`
Expected: PASS. Note `test_pact_annotation_without_meta_fails_at_load` passes even before Task 5 adds the `pact` field, because pydantic keeps unknown keys out of the model but the validator reads `getattr(test, "pact", None)` — after Task 5 the same test still passes, now for the intended reason.

- [ ] **Step 5: Run the gate, then the full suite**

```bash
poetry run ruff format pytest_resttest && poetry run ruff check pytest_resttest \
  && poetry run mypy pytest_resttest && poetry run pylint pytest_resttest; echo "PYLINT=$?"
poetry run pytest 2>&1 | tail -5
```
Expected: gate clean, whole suite green — this task touches a shared model, so the existing suite is the regression net.

- [ ] **Step 6: Commit**

```bash
git add pytest_resttest/models/suite.py tests/test_pact_record_file.py
git commit -m "feat(pact): suite-level pact_meta with load-time validation"
```

---

### Task 4: `--pact-record` flag, CI guard, context injection

**Files:**
- Modify: `pytest_resttest/pytest_hooks.py`
- Test: `tests/test_pact_record_cli.py` (create)

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces: `context["pact_record"]: bool` and `context["suite_dir"]: Path`, both set in `YamlTest._run_test` and consumed by `HttpTestBase` in Tasks 5–7.

- [ ] **Step 1: Write the failing tests**

```python
"""Tests for the --pact-record CLI flag and its CI guard."""

from __future__ import annotations

import pytest

from pytest_resttest.pytest_hooks import RECORD_OPTION, is_ci


def test_record_option_name() -> None:
    """The flag name is stable — docs and error messages quote it."""
    assert RECORD_OPTION == "--pact-record"


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes"])
def test_ci_detected_for_truthy_values(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    """Common truthy CI values are recognised."""
    monkeypatch.setenv("CI", value)
    assert is_ci() is True


@pytest.mark.parametrize("value", ["", "0", "false", "no"])
def test_ci_not_detected_for_falsy_values(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    """Explicitly falsy CI values do not count as CI."""
    monkeypatch.setenv("CI", value)
    assert is_ci() is False


def test_ci_not_detected_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    """An unset CI variable means not CI."""
    monkeypatch.delenv("CI", raising=False)
    assert is_ci() is False
```

Add the end-to-end guard check as a `pytester` test in the same file:

```python
pytest_plugins = ["pytester"]


def test_record_under_ci_is_refused(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> None:
    """Passing --pact-record under CI aborts the session instead of writing contracts."""
    monkeypatch.setenv("CI", "true")
    result = pytester.runpytest("--pact-record")
    assert result.ret != 0
    result.stderr.fnmatch_lines(["*refusing to record*"])
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `poetry run pytest tests/test_pact_record_cli.py -v`
Expected: FAIL — `ImportError: cannot import name 'RECORD_OPTION'`

- [ ] **Step 3: Implement the hooks**

Add to `pytest_resttest/pytest_hooks.py`:

```python
RECORD_OPTION = "--pact-record"

_FALSY = frozenset({"", "0", "false", "no", "off"})


def is_ci() -> bool:
    """Return True when the CI environment variable is set to a non-falsy value."""
    return os.environ.get("CI", "").strip().lower() not in _FALSY


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register the Pact recording flag."""
    parser.addoption(
        RECORD_OPTION,
        action="store_true",
        default=False,
        help="Record Pact interactions for tests carrying a 'pact' annotation instead of verifying them.",
    )


def pytest_configure(config: pytest.Config) -> None:
    """
    Refuse to record Pact contracts under CI.

    Raises:
        pytest.UsageError: If recording is requested while CI is detected.
    """
    if config.getoption(RECORD_OPTION) and is_ci():
        raise pytest.UsageError(
            f"refusing to record Pact contracts under CI. {RECORD_OPTION} rewrites the files it "
            "would otherwise verify; run it locally and commit the reviewed diff."
        )
```

In `YamlTest._run_test`, before `await self.suite.run_test(...)`:

```python
        context["pact_record"] = bool(self.config.getoption(RECORD_OPTION))
        context["suite_dir"] = Path(self.parent.path).parent
```

`Path` is already imported in this module via `from pathlib import PosixPath`; add `Path` to that import if absent.

- [ ] **Step 4: Run tests to verify they pass**

Run: `poetry run pytest tests/test_pact_record_cli.py -v`
Expected: PASS (9 tests)

- [ ] **Step 5: Run the gate, then the full suite**

```bash
poetry run ruff format pytest_resttest && poetry run ruff check pytest_resttest \
  && poetry run mypy pytest_resttest && poetry run pylint pytest_resttest; echo "PYLINT=$?"
poetry run pytest 2>&1 | tail -5
```
Expected: gate clean, suite green. A new `pytest_configure` runs for every session, so the whole suite is the regression net here.

- [ ] **Step 6: Commit**

```bash
git add pytest_resttest/pytest_hooks.py tests/test_pact_record_cli.py
git commit -m "feat(pact): --pact-record flag with CI guard and context injection"
```

---

### Task 5: Record dispatch on `HttpTestBase`

**Files:**
- Modify: `pytest_resttest/test_types/http/base.py`
- Test: `tests/test_pact_record.py` (create)

**Interfaces:**
- Consumes: `select_matchers`, `record_interaction`, `PactMeta` (Tasks 1–2); `context["pact_record"]`, `context["suite_dir"]` (Task 4); `Suite.pact_meta` (Task 3).
- Produces: `HttpTestBase.pact: str | None`, `HttpTestBase.pact_volatile: list[str]`, and `HttpTestBase._pact_path(context) -> Path | None`, used by Task 6.

Note `HttpTestJsonBody` declares its body field as `json_data` with `alias="json"`, so YAML says `json:`.

- [ ] **Step 1: Write the failing test**

```python
"""End-to-end tests for Pact contract recording from ordinary HTTP tests."""

from __future__ import annotations

import json
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from pytest_resttest import Suite, SuiteDefaults
from pytest_resttest.models.http_types import ASGITarget
from pytest_resttest.test_types.http.json import HttpTestJsonBody
from pytest_resttest.test_types.pact.models import PactContract, PactMeta

app = FastAPI()


@app.get("/products/{product_id}")
async def get_product(product_id: int) -> JSONResponse:
    return JSONResponse({"id": product_id, "name": "Widget", "display": "badge"})


def _suite(tests: list[Any]) -> Suite:
    return Suite(
        name="pact-record",
        pact_meta=PactMeta(consumer="frontend", provider="api"),
        defaults=SuiteDefaults(target=ASGITarget(asgi=app)),
        tests=tests,
    )


async def _run(suite: Suite, context: dict[str, Any]) -> None:
    async with AsyncExitStack() as stack:
        for test in suite.tests:
            await suite.run_test(test, stack, dict(context))


@pytest.mark.asyncio
async def test_record_creates_contract(tmp_path: Path) -> None:
    """A pact-annotated test writes its interaction when run with recording enabled."""
    suite = _suite(
        [
            HttpTestJsonBody.model_validate(
                {"name": "get product", "method": "GET", "endpoint": "/products/1", "status": 200,
                 "pact": "contracts/products.json"}
            )
        ]
    )

    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    target = tmp_path / "contracts" / "products.json"
    contract = PactContract.model_validate(json.loads(target.read_text()))
    assert [i.description for i in contract.interactions] == ["get product"]
    assert contract.interactions[0].response.body == {"id": 1, "name": "Widget", "display": "badge"}


@pytest.mark.asyncio
async def test_record_applies_id_matcher(tmp_path: Path) -> None:
    """A recorded integer id is type-matched, while a stable string stays equality."""
    suite = _suite(
        [
            HttpTestJsonBody.model_validate(
                {"name": "get product", "method": "GET", "endpoint": "/products/1", "status": 200,
                 "pact": "contracts/products.json"}
            )
        ]
    )

    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    contract = PactContract.model_validate(json.loads((tmp_path / "contracts" / "products.json").read_text()))
    rules = contract.interactions[0].response.matchingRules or {}
    assert rules["body"] == {"$.id": {"matchers": [{"match": "type"}]}}


@pytest.mark.asyncio
async def test_pact_volatile_paths_are_recorded(tmp_path: Path) -> None:
    """An explicitly declared volatile path is type-matched even though nothing else flags it."""
    suite = _suite(
        [
            HttpTestJsonBody.model_validate(
                {"name": "get product", "method": "GET", "endpoint": "/products/1", "status": 200,
                 "pact": "contracts/products.json", "pact_volatile": ["$.display"]}
            )
        ]
    )

    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    contract = PactContract.model_validate(json.loads((tmp_path / "contracts" / "products.json").read_text()))
    rules = (contract.interactions[0].response.matchingRules or {})["body"]
    assert rules["$.display"] == {"matchers": [{"match": "type"}]}


@pytest.mark.asyncio
async def test_normal_assertions_still_run_while_recording(tmp_path: Path) -> None:
    """Recording does not suppress the test's own status assertion."""
    suite = _suite(
        [
            HttpTestJsonBody.model_validate(
                {"name": "get product", "method": "GET", "endpoint": "/products/1", "status": 404,
                 "pact": "contracts/products.json"}
            )
        ]
    )

    with pytest.raises(AssertionError):
        await _run(suite, {"pact_record": True, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_unannotated_test_records_nothing(tmp_path: Path) -> None:
    """A test without a pact annotation writes no file even in record mode."""
    suite = _suite(
        [
            HttpTestJsonBody.model_validate(
                {"name": "get product", "method": "GET", "endpoint": "/products/1", "status": 200}
            )
        ]
    )

    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    assert list(tmp_path.rglob("*.json")) == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `poetry run pytest tests/test_pact_record.py -v`
Expected: FAIL — `pact` is not a field on `HttpTestJsonBody`, so no contract is written and the file reads raise `FileNotFoundError`.

- [ ] **Step 3: Implement the record path**

Add to `HttpTestBase` in `pytest_resttest/test_types/http/base.py`, after `partial`:

```python
    pact: str | None = None
    pact_probe: bool = False
    pact_volatile: list[str] = Field(default_factory=list)
```

Add these methods to `HttpTestBase`:

```python
    def _pact_path(self, context: dict[str, Any]) -> Path | None:
        """Resolve the contract file path relative to the suite directory, or None if unannotated."""
        if not self.pact:
            return None

        suite_dir = context.get("suite_dir")
        return Path(suite_dir) / self.pact if suite_dir else Path(self.pact)

    @staticmethod
    def _decode_body(resp: Response) -> Any:
        """Decode a response body the same way response evaluation does."""
        content_type = resp.headers.get("content-type", "")
        if content_type.startswith("application/json"):
            return orjson.loads(resp.content) if resp.content else None
        if content_type.startswith("text/"):
            return resp.text
        return resp.content

    def _pact_record(self, suite: Suite, resp: Response, context: dict[str, Any]) -> None:
        """
        Record this test's request and response as a Pact interaction.

        Raises:
            RestAssertionError: If the suite has no pact_meta (should be caught at load time).
        """
        path = self._pact_path(context)
        if path is None:
            return

        if suite.pact_meta is None:
            raise RestAssertionError(f"Test {self.name!r} declares 'pact' but the suite has no 'pact_meta'.")

        body = self._decode_body(resp)
        rules = select_matchers(body, context.get("pact_probe_body"), self.pact_volatile)
        request_args = context.get("request", {})

        record_interaction(
            path,
            suite.pact_meta,
            self.name,
            PactRequest(
                method=str(request_args.get("method", self.method)).upper(),
                path=str(request_args.get("url", self.endpoint)),
            ),
            PactResponse(
                status=resp.status_code,
                body=body,
                matchingRules={"body": rules} if rules else None,
            ),
        )
```

At the **end** of `evaluate_http_response`, after the existing error handling, add the dispatch below.

Placement matters: the existing code raises `RestAssertionError` when the test's own status or
`response` assertions fail, so putting the dispatch last means **a test that fails its own assertions
records nothing**. That is deliberate — a response that was already judged wrong must never become the
contract. `test_normal_assertions_still_run_while_recording` pins it.

```python
        if self.pact and context.get("pact_record"):
            self._pact_record(context["suite"], resp, context)
```

`evaluate_http_response` does not currently receive `suite`. Rather than change its signature — `PactInteractionTest` overrides it with the existing two-argument shape — put the suite into the context dict in `__call__`:

```python
            await self.evaluate_http_response(
                resp,
                {
                    **context,
                    "request": request_args,
                    "suite": suite,
                },
            )
```

Add imports: `from pathlib import Path`, `from pytest_resttest.test_types.pact.models import PactRequest, PactResponse`, `from pytest_resttest.test_types.pact.record import record_interaction, select_matchers`, and `from pytest_resttest.models.exceptions import RestAssertionError` if not already present. If importing the pact package from `http/base.py` creates a cycle, import inside `_pact_record` with `# noqa: PLC0415`, matching the existing function-local import style in `suite.py`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `poetry run pytest tests/test_pact_record.py -v`
Expected: PASS (5 tests)

- [ ] **Step 5: Run the gate, then the full suite**

```bash
poetry run ruff format pytest_resttest && poetry run ruff check pytest_resttest \
  && poetry run mypy pytest_resttest && poetry run pylint pytest_resttest; echo "PYLINT=$?"
poetry run pytest 2>&1 | tail -5
```
Expected: gate clean, suite green — `HttpTestBase` is the base class for every HTTP test including the pact ones, so the whole suite is the regression net.

- [ ] **Step 6: Commit**

```bash
git add pytest_resttest/test_types/http/base.py tests/test_pact_record.py
git commit -m "feat(pact): record interactions from annotated HTTP tests"
```

---

### Task 6: Verify dispatch

**Files:**
- Modify: `pytest_resttest/test_types/http/base.py`
- Test: `tests/test_pact_record.py` (append)

**Interfaces:**
- Consumes: `_pact_path` and `_decode_body` from Task 5; `apply_matching_rules` from `matching.py`.
- Produces: verification behaviour relied on by Tasks 7 and 8.

The failure message must name the exact command, so a developer meeting a missing contract does not have to find the flag.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_pact_record.py`:

```python
@app.get("/mutable")
async def mutable() -> JSONResponse:
    return JSONResponse(dict(_MUTABLE))


_MUTABLE: dict[str, Any] = {"id": 1, "display": "badge"}


def _annotated(name: str = "get product", **extra: Any) -> HttpTestJsonBody:
    return HttpTestJsonBody.model_validate(
        {"name": name, "method": "GET", "endpoint": "/mutable", "status": 200,
         "pact": "contracts/mutable.json", **extra}
    )


@pytest.mark.asyncio
async def test_recorded_contract_verifies(tmp_path: Path) -> None:
    """A contract just recorded passes verification on the next run."""
    _MUTABLE.clear()
    _MUTABLE.update({"id": 1, "display": "badge"})

    suite = _suite([_annotated()])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})
    await _run(suite, {"pact_record": False, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_provider_changes_contracted_value_fails(tmp_path: Path) -> None:
    """Changing an equality-matched value fails verification."""
    _MUTABLE.clear()
    _MUTABLE.update({"id": 1, "display": "badge"})

    suite = _suite([_annotated()])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    _MUTABLE["display"] = "enum-label"
    with pytest.raises(AssertionError, match="display"):
        await _run(suite, {"pact_record": False, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_provider_adds_field_passes(tmp_path: Path) -> None:
    """An added response field does not break an existing contract (partial matching)."""
    _MUTABLE.clear()
    _MUTABLE.update({"id": 1, "display": "badge"})

    suite = _suite([_annotated()])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    _MUTABLE["rank"] = "a0z"
    await _run(suite, {"pact_record": False, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_provider_removes_field_fails(tmp_path: Path) -> None:
    """A removed contracted field fails verification."""
    _MUTABLE.clear()
    _MUTABLE.update({"id": 1, "display": "badge"})

    suite = _suite([_annotated()])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    del _MUTABLE["display"]
    with pytest.raises(AssertionError, match="display"):
        await _run(suite, {"pact_record": False, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_missing_contract_fails_with_command(tmp_path: Path) -> None:
    """Verifying with no contract file fails and names the flag to run."""
    suite = _suite([_annotated()])
    with pytest.raises(AssertionError, match="--pact-record"):
        await _run(suite, {"pact_record": False, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_missing_interaction_fails_with_command(tmp_path: Path) -> None:
    """A contract lacking this test's interaction fails and names the flag to run."""
    _MUTABLE.clear()
    _MUTABLE.update({"id": 1, "display": "badge"})

    await _run(_suite([_annotated(name="other")]), {"pact_record": True, "suite_dir": tmp_path})

    with pytest.raises(AssertionError, match="--pact-record"):
        await _run(_suite([_annotated()]), {"pact_record": False, "suite_dir": tmp_path})
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `poetry run pytest tests/test_pact_record.py -v -k "verif or fails or passes"`
Expected: FAIL — nothing verifies yet, so the negative cases do not raise.

- [ ] **Step 3: Implement the verify path**

Add to `HttpTestBase`:

```python
    def _pact_verify(self, resp: Response, context: dict[str, Any]) -> None:
        """
        Verify this test's response against its stored Pact interaction.

        Raises:
            RestAssertionError: If the contract or interaction is missing, or the body does not match.
        """
        path = self._pact_path(context)
        if path is None:
            return

        hint = f"Run with {RECORD_OPTION} to record it, review the diff, and commit."

        if not path.exists():
            raise RestAssertionError(f"Pact contract not found: {path}\n{hint}")

        contract = PactContract.model_validate(orjson.loads(path.read_bytes()))
        interaction = next((i for i in contract.interactions if i.description == self.name), None)

        if interaction is None:
            raise RestAssertionError(
                f"Pact contract {path} has no interaction named {self.name!r}.\n{hint}"
            )

        errors = apply_matching_rules(
            "body",
            interaction.response.body,
            self._decode_body(resp),
            interaction.response.matchingRules,
            partial=self.partial,
        )

        if errors:
            raise RestAssertionError(
                f"Pact verification failed [{path}]: {self.name}\n" + "\n".join(errors)
            )
```

Extend the dispatch at the end of `evaluate_http_response`:

```python
        if self.pact:
            if context.get("pact_record"):
                self._pact_record(context["suite"], resp, context)
            else:
                self._pact_verify(resp, context)
```

Import `RECORD_OPTION` from `pytest_resttest.pytest_hooks`, `PactContract` from the pact models, and `apply_matching_rules` from `pytest_resttest.test_types.pact.matching`. If importing `pytest_hooks` from `http/base.py` cycles, define the literal `"--pact-record"` in `record.py` and import it from there instead — in that case update Task 4's `RECORD_OPTION` to be imported by `pytest_hooks` from `record.py` so the string has exactly one definition.

- [ ] **Step 4: Run tests to verify they pass**

Run: `poetry run pytest tests/test_pact_record.py -v`
Expected: PASS (11 tests)

- [ ] **Step 5: Run the gate, then the full suite**

```bash
poetry run ruff format pytest_resttest && poetry run ruff check pytest_resttest \
  && poetry run mypy pytest_resttest && poetry run pylint pytest_resttest; echo "PYLINT=$?"
poetry run pytest 2>&1 | tail -5
```

- [ ] **Step 6: Commit**

```bash
git add pytest_resttest/test_types/http/base.py tests/test_pact_record.py
git commit -m "feat(pact): verify annotated tests against recorded contracts"
```

---

### Task 7: Stability probe

**Files:**
- Modify: `pytest_resttest/test_types/http/base.py`
- Test: `tests/test_pact_record.py` (append)

**Interfaces:**
- Consumes: `IDEMPOTENT_METHODS` (Task 1); `select_matchers`' `probe_body` parameter (Task 1); record dispatch (Task 5).
- Produces: `context["pact_probe_body"]`, already read by `_pact_record`.

The probe is opt-in, so its absence must not be mysterious — Task 8 supplies the hint that points at it.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_pact_record.py`:

```python
_COUNTER = {"n": 0}


@app.get("/counter")
async def counter() -> JSONResponse:
    _COUNTER["n"] += 1
    return JSONResponse({"id": 1, "seq": _COUNTER["n"], "display": "badge"})


@app.post("/counter")
async def counter_post() -> JSONResponse:
    _COUNTER["n"] += 1
    return JSONResponse({"seq": _COUNTER["n"]})


def _probe_test(**extra: Any) -> HttpTestJsonBody:
    return HttpTestJsonBody.model_validate(
        {"name": "counter", "method": "GET", "endpoint": "/counter", "status": 200,
         "pact": "contracts/counter.json", **extra}
    )


@pytest.mark.asyncio
async def test_probe_marks_changing_leaf_volatile(tmp_path: Path) -> None:
    """With the probe on, a leaf that changes between two calls is type-matched."""
    suite = _suite([_probe_test(pact_probe=True)])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    contract = PactContract.model_validate(json.loads((tmp_path / "contracts" / "counter.json").read_text()))
    rules = (contract.interactions[0].response.matchingRules or {})["body"]
    assert rules["$.seq"] == {"matchers": [{"match": "type"}]}


@pytest.mark.asyncio
async def test_probed_contract_stays_green_across_runs(tmp_path: Path) -> None:
    """A probed contract verifies on a later run despite the value having moved on."""
    suite = _suite([_probe_test(pact_probe=True)])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})
    await _run(suite, {"pact_record": False, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_without_probe_volatile_leaf_breaks_next_run(tmp_path: Path) -> None:
    """Without the probe the changing leaf records as equality and the next run fails."""
    suite = _suite([_probe_test()])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    with pytest.raises(AssertionError, match="seq"):
        await _run(suite, {"pact_record": False, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_probe_skipped_for_non_idempotent_method(tmp_path: Path) -> None:
    """A POST is never issued twice, even with the probe requested."""
    _COUNTER["n"] = 0
    suite = _suite(
        [
            HttpTestJsonBody.model_validate(
                {"name": "post counter", "method": "POST", "endpoint": "/counter", "json": {},
                 "status": 200, "pact": "contracts/post.json", "pact_probe": True}
            )
        ]
    )

    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})
    assert _COUNTER["n"] == 1


@pytest.mark.asyncio
async def test_probe_not_issued_when_verifying(tmp_path: Path) -> None:
    """The probe runs only while recording — verification issues one request."""
    suite = _suite([_probe_test(pact_probe=True)])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    before = _COUNTER["n"]
    await _run(suite, {"pact_record": False, "suite_dir": tmp_path})
    assert _COUNTER["n"] == before + 1
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `poetry run pytest tests/test_pact_record.py -v -k probe`
Expected: FAIL — `test_probe_marks_changing_leaf_volatile` gets no `$.seq` rule (KeyError), `test_probed_contract_stays_green_across_runs` raises on the changed value.

- [ ] **Step 3: Implement the probe**

In `HttpTestBase.__call__`, between issuing the request and evaluating it:

```python
        resp = await session.request(**request_args)

        probe_body: Any = None
        if (
            self.pact
            and self.pact_probe
            and context.get("pact_record")
            and str(request_args.get("method", self.method)).upper() in IDEMPOTENT_METHODS
        ):
            probe_resp = await session.request(**request_args)
            probe_body = self._decode_body(probe_resp)

        try:
            await self.evaluate_http_response(
                resp,
                {
                    **context,
                    "request": request_args,
                    "suite": suite,
                    "pact_probe_body": probe_body,
                },
            )
        finally:
            session.cookies.clear()
```

Import `IDEMPOTENT_METHODS` from `pytest_resttest.test_types.pact.record`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `poetry run pytest tests/test_pact_record.py -v`
Expected: PASS (16 tests)

- [ ] **Step 5: Run the gate, then the full suite**

```bash
poetry run ruff format pytest_resttest && poetry run ruff check pytest_resttest \
  && poetry run mypy pytest_resttest && poetry run pylint pytest_resttest; echo "PYLINT=$?"
poetry run pytest 2>&1 | tail -5
```

- [ ] **Step 6: Commit**

```bash
git add pytest_resttest/test_types/http/base.py tests/test_pact_record.py
git commit -m "feat(pact): opt-in stability probe for discovering volatile leaves"
```

---

### Task 8: Volatile-leaf hint on verification failures

**Files:**
- Modify: `pytest_resttest/test_types/pact/matching.py`
- Test: `tests/test_pact_record.py` (append)

**Interfaces:**
- Consumes: `apply_matching_rules` behaviour from Task 6.
- Produces: no new API — an addition to failure message text only.

Because the probe is opt-in, the default path guesses volatility from field names. A leaf whose recorded and actual values differ but whose **types agree** is the signature of a missed volatile field, and the message should say so rather than leaving a developer to work it out.

**Do not change matching semantics.** Only the emitted string changes.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_pact_record.py`:

```python
@pytest.mark.asyncio
async def test_type_matching_mismatch_suggests_volatile(tmp_path: Path) -> None:
    """A same-type value change names the pact_volatile line that would fix it."""
    suite = _suite([_probe_test()])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    with pytest.raises(AssertionError) as excinfo:
        await _run(suite, {"pact_record": False, "suite_dir": tmp_path})

    message = str(excinfo.value)
    assert "likely volatile" in message
    assert 'pact_volatile: ["$.seq"]' in message
    assert "pact_probe: true" in message


@pytest.mark.asyncio
async def test_type_change_does_not_suggest_volatile(tmp_path: Path) -> None:
    """A genuine type change is a real contract break, not a volatility hint."""
    _MUTABLE.clear()
    _MUTABLE.update({"id": 1, "display": "badge"})

    suite = _suite([_annotated()])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    _MUTABLE["display"] = 42
    with pytest.raises(AssertionError) as excinfo:
        await _run(suite, {"pact_record": False, "suite_dir": tmp_path})

    assert "likely volatile" not in str(excinfo.value)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `poetry run pytest tests/test_pact_record.py -v -k volatile`
Expected: FAIL — `assert "likely volatile" in message`

- [ ] **Step 3: Add the hint**

In `matching.py`, where `_compare` emits an equality mismatch for a leaf, append the hint when both values share a type. Add this helper:

```python
def volatile_hint(path: str, expected: Any, actual: Any) -> str:
    """
    Return a hint when a mismatch looks like an unmarked volatile leaf, else an empty string.

    A value that differs while keeping its type is the signature of a server-assigned id,
    timestamp or generated key that recording captured as equality.
    """
    if type(expected) is not type(actual) or expected == actual:
        return ""

    return (
        "\n      leaf differs in value but not type — likely volatile."
        f'\n      Add `pact_volatile: ["{path}"]`, or set `pact_probe: true` and re-record.'
    )
```

Then extend the equality-mismatch branch. It is the final `elif` of `_compare`, which currently reads:

```python
    elif expected != actual:
        errors.append(f"{path}: expected {expected!r}, got {actual!r}")
```

Change it to:

```python
    elif expected != actual:
        errors.append(
            f"{path}: expected {expected!r}, got {actual!r}{volatile_hint(path, expected, actual)}"
        )
```

That is the only call site. Do not touch the dict/list branches or `_apply_matchers` — a leaf under an
explicit matcher is already handled, and a missing key is a real break rather than a volatility signal.

- [ ] **Step 4: Run tests to verify they pass**

Run: `poetry run pytest tests/test_pact_record.py -v`
Expected: PASS (18 tests)

- [ ] **Step 5: Run the gate, then the full suite**

```bash
poetry run ruff format pytest_resttest && poetry run ruff check pytest_resttest \
  && poetry run mypy pytest_resttest && poetry run pylint pytest_resttest; echo "PYLINT=$?"
poetry run pytest 2>&1 | tail -5
```
Expected: gate clean, suite green — `matching.py` is shared with `PactContractsTest`, so `tests/test_pact_matching.py` and `tests/test_pact_e2e.py` are the regression net. If an existing test asserts an exact message string, update it to match the new text and note the change in the commit body.

- [ ] **Step 6: Commit**

```bash
git add pytest_resttest/test_types/pact/matching.py tests/test_pact_record.py
git commit -m "feat(pact): hint at unmarked volatile leaves on verification failure"
```

---

### Task 9: Documentation and example

**Files:**
- Modify: `README.md`
- Create: `examples/pact_record/README.md`
- Create: `examples/pact_record/test_products.yaml`
- Create: `examples/pact_record/conftest.py`

**Interfaces:**
- Consumes: the complete feature from Tasks 1–8.
- Produces: nothing code depends on.

- [ ] **Step 1: Document the new keys in `README.md`**

In the `tests::http` reference section, after the existing per-test keys, add:

````markdown
### `tests[]:pact` (optional)

Path to a Pact contract file, relative to the suite YAML file's directory. The test runs exactly as
it otherwise would; the annotation adds a second check against the stored interaction.

- Normal run: the response is verified against the interaction whose description matches the test's
  `name`. A missing file or missing interaction fails.
- With `--pact-record`: the interaction is written instead of verified.

Recording requires suite-level `pact_meta`, and is refused when the `CI` environment variable is set.

```yaml
name: Product CRUD
pact_meta:
  consumer: frontend
  provider: warehouse-api

tests:
  - name: get product
    method: GET
    endpoint: /products/1
    status: 200
    pact: contracts/products.json
```

### `tests[]:pact_probe` (optional, default: `false`)

When recording a `GET` or `HEAD`, issue the request twice and type-match every leaf whose value
differed. This discovers server-assigned ids, timestamps and generated keys empirically instead of
guessing them from field names. Ignored for other methods, which are never issued twice.

### `tests[]:pact_volatile` (optional)

JSONPaths to type-match regardless of what the probe or the heuristics conclude. Takes precedence
over both.

```yaml
    pact_volatile: ["$.rank", "$.items[*].updated_at"]
```

### `pact_meta` (suite level)

`consumer` and `provider` names written into recorded contracts. Required when any test in the suite
carries `pact`; a suite that declares one without the other fails to load.
````

- [ ] **Step 2: Create the example**

`examples/pact_record/conftest.py`:

```python
"""A tiny ASGI app for the Pact recording example."""

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse

app = FastAPI()


@app.get("/products/{product_id}")
async def get_product(product_id: int) -> JSONResponse:
    """Return a product with a stable display hint and a server-assigned id."""
    return JSONResponse({"id": product_id, "name": "Widget", "display": "badge"})


@pytest.fixture(scope="module")
def example_app() -> Any:
    """Expose the app to the suite as an ASGI target."""
    return app
```

`examples/pact_record/test_products.yaml`:

```yaml
name: Pact recording example
pact_meta:
  consumer: frontend
  provider: example-api

defaults:
  target:
    fixture: example_app

tests:
  - name: get product
    method: GET
    endpoint: /products/1
    status: 200
    pact: contracts/products.json
```

`examples/pact_record/README.md`:

```markdown
# Pact recording

Record this suite's interaction, then verify against it:

    pytest examples/pact_record --pact-record   # writes contracts/products.json
    pytest examples/pact_record                 # verifies against it

`$.id` records with a `type` matcher (integer id), while `display` records as equality — so
changing the provider's `display` value fails, and changing the id does not.

Recording is refused when `CI` is set: contracts change only through a reviewed diff.
```

- [ ] **Step 3: Verify the example actually runs**

```bash
poetry run pytest examples/pact_record --pact-record -v
cat examples/pact_record/contracts/products.json
poetry run pytest examples/pact_record -v
```
Expected: the first run writes the contract, the second verifies green. Then confirm the guard:

```bash
CI=true poetry run pytest examples/pact_record --pact-record
```
Expected: a `UsageError` mentioning "refusing to record".

- [ ] **Step 4: Decide whether the example contract is committed**

Commit `examples/pact_record/contracts/products.json` — the example must verify green on a fresh
clone without anyone recording first, which is also the behaviour the README describes.

- [ ] **Step 5: Run the gate and the full suite**

```bash
poetry run ruff format pytest_resttest && poetry run ruff check pytest_resttest \
  && poetry run mypy pytest_resttest && poetry run pylint pytest_resttest; echo "PYLINT=$?"
poetry run pytest 2>&1 | tail -5
```

- [ ] **Step 6: Commit**

```bash
git add README.md examples/pact_record
git commit -m "docs(pact): document recording and add a runnable example"
```

---

## Verification checklist

After Task 9, confirm every spec requirement has a home:

- [ ] R1 — volatile leaves stay green across runs: Task 7 `test_probed_contract_stays_green_across_runs`
- [ ] R2 — an added provider field does not fail: Task 6 `test_provider_adds_field_passes`
- [ ] R3 — values that matter stay pinned: Task 1 `test_plain_values_get_no_rules`, Task 5 `test_record_applies_id_matcher`
- [ ] Matcher precedence ladder: Task 1, all four levels
- [ ] Record replaces rather than appends: Task 2 `test_same_description_replaces_in_place`
- [ ] Missing contract fails naming the flag: Task 6 `test_missing_contract_fails_with_command`
- [ ] Never silently creates: Task 6 (verification never writes)
- [ ] CI refuses to record: Task 4 `test_record_under_ci_is_refused`
- [ ] `pact_meta` required at load time: Task 3 `test_pact_annotation_without_meta_fails_at_load`
- [ ] One contract per suite, v3 metadata, stable JSON: Task 2
- [ ] Recorded files readable by `PactContractsTest`: Task 2 (round-trips through `PactContract`)
- [ ] `PactContractsTest` unmodified: confirm with `git diff --stat` — `contract.py` must not appear
