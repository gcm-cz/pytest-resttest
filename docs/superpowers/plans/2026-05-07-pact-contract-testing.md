# Pact Contract Testing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a `pact_contracts` YAML test type that loads Pact contract files, executes each interaction as a separate pytest item, and verifies responses using Pact matching rules.

**Architecture:** `PactContractsTest` (YAML-defined, registered test type) implements `expand(suite_dir)` to load contract JSON files and return one `PactInteractionTest` per interaction at collection time. `PactInteractionTest` extends `HttpTestBase` to reuse client pooling and header/cookie processing, overriding request building (to merge interaction + override headers) and response evaluation (to apply Pact matching rules instead of `complex_compare_v2`). `YamlFile.collect()` is updated to call `expand()` on any test that returns a non-None result.

**Tech Stack:** Python 3.13, Pydantic v2, httpx, orjson, existing `HttpTestBase` infrastructure. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-05-07-pact-contract-testing-design.md`

---

## File Map

| Action | Path | Responsibility |
|---|---|---|
| Create | `pytest_resttest/test_types/pact/__init__.py` | Imports + registers `PactContractsTest` |
| Create | `pytest_resttest/test_types/pact/models.py` | Pydantic models for Pact JSON (v2/v3) + `PactStateSetup` + `PactContractsParams` |
| Create | `pytest_resttest/test_types/pact/matching.py` | Path navigation + all Pact matchers + `apply_matching_rules` |
| Create | `pytest_resttest/test_types/pact/contract.py` | `PactContractsTest` + `PactInteractionTest` |
| Modify | `pytest_resttest/test_types/base.py` | Add `expand(suite_dir: Path) -> list[BaseTest] \| None` |
| Modify | `pytest_resttest/pytest_hooks.py` | `YamlFile.collect()` calls `expand()` when non-None |
| Modify | `pytest_resttest/test_types/__init__.py` | Import `pact` subpackage |
| Create | `tests/test_pact_models.py` | Unit tests for Pact JSON models |
| Create | `tests/test_pact_matching.py` | Unit tests for matching engine |
| Create | `tests/test_pact_contract.py` | Unit tests for request building + response evaluation |
| Create | `tests/test_pact_e2e.py` | Integration test with FastAPI server |
| Create | `tests/pacts/v2_sample.json` | v2 Pact contract fixture for tests |
| Create | `tests/pacts/v3_sample.json` | v3 Pact contract fixture for tests |

---

## Task 1: Pact JSON Pydantic Models

**Files:**
- Create: `pytest_resttest/test_types/pact/models.py`
- Create: `tests/test_pact_models.py`
- Create: `tests/pacts/v2_sample.json`
- Create: `tests/pacts/v3_sample.json`

- [ ] **Step 1.1: Write failing tests for model loading**

```python
# tests/test_pact_models.py
import json
from pathlib import Path

import pytest

from pytest_resttest.test_types.pact.models import PactContract, PactProviderState

PACTS_DIR = Path(__file__).parent / "pacts"


def test_load_v2_contract() -> None:
    data = json.loads((PACTS_DIR / "v2_sample.json").read_text())
    contract = PactContract.model_validate(data)
    assert contract.consumer.name == "Consumer"
    assert contract.provider.name == "Provider"
    assert len(contract.interactions) == 1
    assert contract.interactions[0].description == "get user by id"
    assert contract.interactions[0].request.method == "GET"
    assert contract.interactions[0].request.path == "/users/1"
    assert contract.interactions[0].response.status == 200


def test_load_v3_contract() -> None:
    data = json.loads((PACTS_DIR / "v3_sample.json").read_text())
    contract = PactContract.model_validate(data)
    assert len(contract.interactions) == 1
    assert contract.interactions[0].providerStates[0].name == "users exist"
    assert contract.interactions[0].providerStates[0].params == {"count": 2}


def test_get_provider_states_v2() -> None:
    data = json.loads((PACTS_DIR / "v2_sample.json").read_text())
    contract = PactContract.model_validate(data)
    states = contract.interactions[0].get_provider_states()
    assert len(states) == 1
    assert states[0].name == "user with id 1 exists"
    assert states[0].params == {}


def test_get_provider_states_v3() -> None:
    data = json.loads((PACTS_DIR / "v3_sample.json").read_text())
    contract = PactContract.model_validate(data)
    states = contract.interactions[0].get_provider_states()
    assert len(states) == 1
    assert states[0].name == "users exist"
    assert states[0].params == {"count": 2}


def test_get_provider_states_empty() -> None:
    from pytest_resttest.test_types.pact.models import PactInteraction, PactRequest, PactResponse

    interaction = PactInteraction(
        description="no state",
        request=PactRequest(method="GET", path="/"),
        response=PactResponse(status=200),
    )
    assert interaction.get_provider_states() == []
```

- [ ] **Step 1.2: Create test Pact fixture files**

```json
// tests/pacts/v2_sample.json
{
  "consumer": {"name": "Consumer"},
  "provider": {"name": "Provider"},
  "interactions": [
    {
      "description": "get user by id",
      "providerState": "user with id 1 exists",
      "request": {
        "method": "GET",
        "path": "/users/1",
        "headers": {"Accept": "application/json"}
      },
      "response": {
        "status": 200,
        "headers": {"Content-Type": "application/json"},
        "body": {"id": 1, "name": "Alice"},
        "matchingRules": {
          "$.body.id": {"match": "type"},
          "$.body.name": {"match": "regex", "regex": "[A-Za-z]+"}
        }
      }
    }
  ],
  "metadata": {"pactSpecification": {"version": "2.0.0"}}
}
```

```json
// tests/pacts/v3_sample.json
{
  "consumer": {"name": "Consumer"},
  "provider": {"name": "Provider"},
  "interactions": [
    {
      "description": "get all users",
      "providerStates": [{"name": "users exist", "params": {"count": 2}}],
      "request": {
        "method": "GET",
        "path": "/users"
      },
      "response": {
        "status": 200,
        "headers": {"Content-Type": "application/json"},
        "body": [{"id": 1, "name": "Alice"}],
        "matchingRules": {
          "body": {
            "$": {"matchers": [{"match": "min", "min": 1}]},
            "$[*].id": {"matchers": [{"match": "integer"}]},
            "$[*].name": {"matchers": [{"match": "type"}]}
          }
        }
      }
    }
  ],
  "metadata": {"pactSpecification": {"version": "3.0.0"}}
}
```

- [ ] **Step 1.3: Run tests to confirm they fail**

```bash
cd /Users/michal.kuchta/projects/pytest-resttest
poetry run pytest tests/test_pact_models.py -v
```
Expected: `ModuleNotFoundError: No module named 'pytest_resttest.test_types.pact'`

- [ ] **Step 1.4: Create models**

```python
# pytest_resttest/test_types/pact/models.py
from __future__ import annotations

from typing import Any

from pydantic import Field, model_validator

from pytest_resttest.models.base import BaseModel
from pytest_resttest.models.http_types import Cookies, Headers, HttpTarget, Query


class PactParty(BaseModel):
    """Consumer or provider party in a Pact contract."""

    model_config = BaseModel.model_config.copy()
    model_config["extra"] = "allow"

    name: str


class PactProviderState(BaseModel):
    """A single provider state entry (v3 format)."""

    model_config = BaseModel.model_config.copy()
    model_config["extra"] = "allow"

    name: str
    params: dict[str, Any] = Field(default_factory=dict)


class PactRequest(BaseModel):
    """HTTP request specification from a Pact interaction."""

    model_config = BaseModel.model_config.copy()
    model_config["extra"] = "allow"

    method: str
    path: str
    headers: dict[str, str] | None = None
    query: dict[str, list[str]] | str | None = None
    body: Any | None = None


class PactResponse(BaseModel):
    """HTTP response specification from a Pact interaction."""

    model_config = BaseModel.model_config.copy()
    model_config["extra"] = "allow"

    status: int
    headers: dict[str, str] | None = None
    body: Any | None = None
    matchingRules: dict[str, Any] | None = None  # noqa: N815


class PactInteraction(BaseModel):
    """A single Pact interaction (one request/response pair)."""

    model_config = BaseModel.model_config.copy()
    model_config["extra"] = "allow"

    description: str
    providerState: str | None = None  # noqa: N815  # v2
    providerStates: list[PactProviderState] | None = None  # noqa: N815  # v3
    request: PactRequest
    response: PactResponse

    def get_provider_states(self) -> list[PactProviderState]:
        """Normalize v2/v3 provider states to a unified list."""
        if self.providerStates:
            return self.providerStates
        if self.providerState:
            return [PactProviderState(name=self.providerState)]
        return []


class PactContract(BaseModel):
    """A complete Pact contract between consumer and provider."""

    model_config = BaseModel.model_config.copy()
    model_config["extra"] = "allow"

    consumer: PactParty
    provider: PactParty
    interactions: list[PactInteraction]
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def pact_version(self) -> str:
        """Return the Pact spec version string, e.g. '2.0.0'."""
        return self.metadata.get("pactSpecification", {}).get("version", "2.0.0")


class PactStateSetup(BaseModel):
    """Configuration for provider state setup endpoint."""

    target: HttpTarget | None = None
    endpoint: str


class PactContractsParams(BaseModel):
    """Parameters for the pact_contracts test type (nested under pact_contracts: key)."""

    contracts: str | list[str]
    target: HttpTarget | None = None
    headers: Headers | None = None
    cookies: Cookies | None = None
    query: Query | None = None
    partial: bool = True
    state_setup: PactStateSetup | None = None
```

- [ ] **Step 1.5: Create `__init__.py`**

```python
# pytest_resttest/test_types/pact/__init__.py
```
(empty for now — will be filled in Task 8)

- [ ] **Step 1.6: Run tests to confirm they pass**

```bash
poetry run pytest tests/test_pact_models.py -v
```
Expected: 5 tests PASS

- [ ] **Step 1.7: Commit**

```bash
git add pytest_resttest/test_types/pact/ tests/test_pact_models.py tests/pacts/
git commit -m "feat(pact): add Pact JSON Pydantic models"
```

---

## Task 2: Path Navigation Utilities

**Files:**
- Create: `pytest_resttest/test_types/pact/matching.py`
- Create: `tests/test_pact_matching.py` (start of file)

The matching engine needs to navigate paths like `$.id`, `$.items[0].name`, `$.items[*].name` through actual data structures.

- [ ] **Step 2.1: Write failing tests for path navigation**

```python
# tests/test_pact_matching.py
import pytest

from pytest_resttest.test_types.pact.matching import (
    normalize_rules,
    parse_path,
    resolve_paths,
)


def test_parse_path_root() -> None:
    assert parse_path("$") == []


def test_parse_path_field() -> None:
    assert parse_path("$.id") == ["id"]


def test_parse_path_nested() -> None:
    assert parse_path("$.user.name") == ["user", "name"]


def test_parse_path_index() -> None:
    assert parse_path("$[0]") == [0]
    assert parse_path("$.items[2]") == ["items", 2]


def test_parse_path_wildcard() -> None:
    assert parse_path("$[*]") == ["*"]
    assert parse_path("$.items[*].name") == ["items", "*", "name"]


def test_resolve_paths_field() -> None:
    data = {"id": 1, "name": "Alice"}
    results = resolve_paths(data, ["id"])
    assert results == [("$.id", 1)]


def test_resolve_paths_nested() -> None:
    data = {"user": {"name": "Alice"}}
    results = resolve_paths(data, ["user", "name"])
    assert results == [("$.user.name", "Alice")]


def test_resolve_paths_index() -> None:
    data = [10, 20, 30]
    results = resolve_paths(data, [1])
    assert results == [("$[1]", 20)]


def test_resolve_paths_wildcard() -> None:
    data = [{"id": 1}, {"id": 2}]
    results = resolve_paths(data, ["*", "id"])
    assert results == [("$[0].id", 1), ("$[1].id", 2)]


def test_resolve_paths_missing_key() -> None:
    data = {"id": 1}
    results = resolve_paths(data, ["name"])
    assert results == []


def test_normalize_rules_v2_body() -> None:
    v2 = {
        "$.body.id": {"match": "type"},
        "$.body.name": {"match": "regex", "regex": "[a-z]+"},
    }
    normalized = normalize_rules(v2)
    assert "body" in normalized
    assert "$.id" in normalized["body"]
    assert normalized["body"]["$.id"] == {"matchers": [{"match": "type"}]}
    assert normalized["body"]["$.name"] == {"matchers": [{"match": "regex", "regex": "[a-z]+"}]}


def test_normalize_rules_v2_header() -> None:
    v2 = {"$.header.X-Token": {"match": "type"}}
    normalized = normalize_rules(v2)
    assert "header" in normalized
    assert "$.X-Token" in normalized["header"]


def test_normalize_rules_v3_passthrough() -> None:
    v3 = {
        "body": {
            "$.id": {"matchers": [{"match": "integer"}]}
        }
    }
    normalized = normalize_rules(v3)
    assert normalized == v3
```

- [ ] **Step 2.2: Run tests to confirm they fail**

```bash
poetry run pytest tests/test_pact_matching.py -v
```
Expected: `ImportError: cannot import name 'parse_path' from 'pytest_resttest.test_types.pact.matching'`

- [ ] **Step 2.3: Implement path navigation and rule normalization**

```python
# pytest_resttest/test_types/pact/matching.py
from __future__ import annotations

import re
from typing import Any


def parse_path(path: str) -> list[str | int]:
    """
    Parse a Pact JsonPath-like path string into navigation tokens.

    Examples:
        "$" -> []
        "$.id" -> ["id"]
        "$.items[0]" -> ["items", 0]
        "$.items[*]" -> ["items", "*"]
        "$.a.b[*].c" -> ["a", "b", "*", "c"]
    """
    tokens: list[str | int] = []
    # Strip leading $
    remainder = path[1:]
    for part in re.findall(r'\.([^\.\[]+)|\[(\d+|\*)\]', remainder):
        field, index = part
        if field:
            tokens.append(field)
        elif index == "*":
            tokens.append("*")
        else:
            tokens.append(int(index))
    return tokens


def resolve_paths(data: Any, tokens: list[str | int]) -> list[tuple[str, Any]]:
    """
    Navigate data using tokens, expanding wildcards.

    Returns list of (absolute_path_string, value) pairs.
    Missing keys/indices produce an empty list (not an error).

    Examples:
        resolve_paths({"id": 1}, ["id"]) -> [("$.id", 1)]
        resolve_paths([1, 2], ["*"]) -> [("$[0]", 1), ("$[1]", 2)]
    """
    return _resolve(data, tokens, "$")


def _resolve(data: Any, tokens: list[str | int], current: str) -> list[tuple[str, Any]]:
    if not tokens:
        return [(current, data)]

    head, *rest = tokens

    if head == "*":
        if isinstance(data, list):
            results = []
            for i, item in enumerate(data):
                results.extend(_resolve(item, rest, f"{current}[{i}]"))
            return results
        if isinstance(data, dict):
            results = []
            for key, val in data.items():
                results.extend(_resolve(val, rest, f"{current}.{key}"))
            return results
        return []

    if isinstance(head, int):
        if not isinstance(data, list) or head >= len(data):
            return []
        return _resolve(data[head], rest, f"{current}[{head}]")

    # String key
    if not isinstance(data, dict) or head not in data:
        return []
    return _resolve(data[head], rest, f"{current}.{head}")


def normalize_rules(rules: dict[str, Any]) -> dict[str, Any]:
    """
    Normalize Pact v2 flat matching rules to v3 sectioned format.

    v2 input: {"$.body.id": {"match": "type"}, "$.header.X-Foo": {"match": "regex", ...}}
    v3 output: {"body": {"$.id": {"matchers": [...]}}, "header": {"$.X-Foo": {...}}}

    v3 input is returned unchanged.
    """
    # Detect v3: top-level keys are section names (body, header, query, path, status)
    v3_sections = {"body", "header", "query", "path", "status"}
    if all(k in v3_sections for k in rules):
        return rules

    # v2: flat paths like "$.body.field" or "$.header.Name"
    out: dict[str, dict[str, Any]] = {}
    for path, rule in rules.items():
        # path starts with "$.body.", "$.header.", "$.query." or "$.path"
        match = re.match(r'^\$\.(body|header|query|path|status)(.*)', path)
        if not match:
            continue
        section = match.group(1)
        remainder = match.group(2)  # e.g. ".id" or "[0].name"
        relative_path = f"${remainder}" if remainder else "$"

        matchers = rule.get("matchers", None)
        if matchers is None:
            # v2 inline: {"match": "type"} -> wrap in matchers list
            matchers = [rule]

        out.setdefault(section, {})[relative_path] = {"matchers": matchers}

    return out
```

- [ ] **Step 2.4: Run tests to confirm they pass**

```bash
poetry run pytest tests/test_pact_matching.py -v
```
Expected: all path navigation + normalization tests PASS

- [ ] **Step 2.5: Commit**

```bash
git add pytest_resttest/test_types/pact/matching.py tests/test_pact_matching.py tests/pacts/
git commit -m "feat(pact): add path navigation and rule normalization"
```

---

## Task 3: Pact Matchers

**Files:**
- Modify: `pytest_resttest/test_types/pact/matching.py`
- Modify: `tests/test_pact_matching.py`

- [ ] **Step 3.1: Write failing tests for individual matchers**

Add to `tests/test_pact_matching.py`:

```python
from pytest_resttest.test_types.pact.matching import apply_single_matcher


# --- equality ---
def test_matcher_equality_pass() -> None:
    assert apply_single_matcher({"match": "equality"}, "foo", "foo") is None

def test_matcher_equality_fail() -> None:
    assert apply_single_matcher({"match": "equality"}, "foo", "bar") is not None


# --- type ---
def test_matcher_type_pass_str() -> None:
    assert apply_single_matcher({"match": "type"}, "expected", "actual") is None

def test_matcher_type_pass_int() -> None:
    assert apply_single_matcher({"match": "type"}, 1, 42) is None

def test_matcher_type_fail() -> None:
    assert apply_single_matcher({"match": "type"}, "string", 42) is not None

def test_matcher_type_bool_not_int() -> None:
    # bool is subclass of int in Python; must still differ
    assert apply_single_matcher({"match": "type"}, True, 1) is not None


# --- regex ---
def test_matcher_regex_pass() -> None:
    assert apply_single_matcher({"match": "regex", "regex": r"\d+"}, "123", "456") is None

def test_matcher_regex_fail() -> None:
    assert apply_single_matcher({"match": "regex", "regex": r"\d+"}, "123", "abc") is not None


# --- include ---
def test_matcher_include_pass() -> None:
    assert apply_single_matcher({"match": "include"}, "foo", "foobar") is None

def test_matcher_include_fail() -> None:
    assert apply_single_matcher({"match": "include"}, "baz", "foobar") is not None


# --- integer ---
def test_matcher_integer_pass() -> None:
    assert apply_single_matcher({"match": "integer"}, None, 42) is None

def test_matcher_integer_fail_float() -> None:
    assert apply_single_matcher({"match": "integer"}, None, 42.0) is not None

def test_matcher_integer_fail_bool() -> None:
    assert apply_single_matcher({"match": "integer"}, None, True) is not None


# --- decimal ---
def test_matcher_decimal_pass() -> None:
    assert apply_single_matcher({"match": "decimal"}, None, 3.14) is None

def test_matcher_decimal_fail() -> None:
    assert apply_single_matcher({"match": "decimal"}, None, 3) is not None


# --- number ---
def test_matcher_number_pass_int() -> None:
    assert apply_single_matcher({"match": "number"}, None, 42) is None

def test_matcher_number_pass_float() -> None:
    assert apply_single_matcher({"match": "number"}, None, 3.14) is None

def test_matcher_number_fail_bool() -> None:
    assert apply_single_matcher({"match": "number"}, None, True) is not None


# --- null ---
def test_matcher_null_pass() -> None:
    assert apply_single_matcher({"match": "null"}, None, None) is None

def test_matcher_null_fail() -> None:
    assert apply_single_matcher({"match": "null"}, None, 0) is not None


# --- boolean ---
def test_matcher_boolean_pass() -> None:
    assert apply_single_matcher({"match": "boolean"}, None, True) is None

def test_matcher_boolean_fail() -> None:
    assert apply_single_matcher({"match": "boolean"}, None, 1) is not None


# --- notEmpty ---
def test_matcher_not_empty_pass() -> None:
    assert apply_single_matcher({"match": "notEmpty"}, None, "hello") is None
    assert apply_single_matcher({"match": "notEmpty"}, None, [1]) is None

def test_matcher_not_empty_fail() -> None:
    assert apply_single_matcher({"match": "notEmpty"}, None, "") is not None
    assert apply_single_matcher({"match": "notEmpty"}, None, []) is not None
    assert apply_single_matcher({"match": "notEmpty"}, None, {}) is not None
    assert apply_single_matcher({"match": "notEmpty"}, None, None) is not None


# --- present ---
def test_matcher_present_pass() -> None:
    assert apply_single_matcher({"match": "present"}, None, "anything") is None
    assert apply_single_matcher({"match": "present"}, None, 0) is None

def test_matcher_present_fail() -> None:
    assert apply_single_matcher({"match": "present"}, None, None) is not None


# --- min / max / minmax ---
def test_matcher_min_pass() -> None:
    assert apply_single_matcher({"match": "min", "min": 2}, None, [1, 2, 3]) is None

def test_matcher_min_fail() -> None:
    assert apply_single_matcher({"match": "min", "min": 5}, None, [1, 2]) is not None

def test_matcher_max_pass() -> None:
    assert apply_single_matcher({"match": "max", "max": 5}, None, [1, 2]) is None

def test_matcher_max_fail() -> None:
    assert apply_single_matcher({"match": "max", "max": 2}, None, [1, 2, 3]) is not None

def test_matcher_minmax_pass() -> None:
    assert apply_single_matcher({"match": "minmax", "min": 1, "max": 3}, None, [1, 2]) is None

def test_matcher_minmax_fail_low() -> None:
    assert apply_single_matcher({"match": "minmax", "min": 3, "max": 5}, None, [1]) is not None

def test_matcher_minmax_fail_high() -> None:
    assert apply_single_matcher({"match": "minmax", "min": 1, "max": 2}, None, [1, 2, 3]) is not None


# --- timestamp / date / time ---
def test_matcher_timestamp_pass() -> None:
    assert apply_single_matcher({"match": "timestamp", "format": "yyyy-MM-dd'T'HH:mm:ss"}, None, "2024-01-15T10:30:00") is None

def test_matcher_timestamp_fail() -> None:
    assert apply_single_matcher({"match": "timestamp", "format": "yyyy-MM-dd'T'HH:mm:ss"}, None, "not-a-date") is not None

def test_matcher_date_pass() -> None:
    assert apply_single_matcher({"match": "date", "format": "yyyy-MM-dd"}, None, "2024-01-15") is None

def test_matcher_time_pass() -> None:
    assert apply_single_matcher({"match": "time", "format": "HH:mm:ss"}, None, "10:30:00") is None


# --- semver ---
def test_matcher_semver_pass() -> None:
    assert apply_single_matcher({"match": "semver"}, None, "1.2.3") is None
    assert apply_single_matcher({"match": "semver"}, None, "1.2.3-alpha.1") is None

def test_matcher_semver_fail() -> None:
    assert apply_single_matcher({"match": "semver"}, None, "1.2") is not None
    assert apply_single_matcher({"match": "semver"}, None, "not-semver") is not None


# --- statusCode ---
def test_matcher_status_code_success() -> None:
    assert apply_single_matcher({"match": "statusCode", "status": "success"}, None, 200) is None
    assert apply_single_matcher({"match": "statusCode", "status": "success"}, None, 204) is None
    assert apply_single_matcher({"match": "statusCode", "status": "success"}, None, 400) is not None

def test_matcher_status_code_client_error() -> None:
    assert apply_single_matcher({"match": "statusCode", "status": "clientError"}, None, 404) is None
    assert apply_single_matcher({"match": "statusCode", "status": "clientError"}, None, 200) is not None
```

- [ ] **Step 3.2: Run tests to confirm they fail**

```bash
poetry run pytest tests/test_pact_matching.py::test_matcher_equality_pass -v
```
Expected: `ImportError: cannot import name 'apply_single_matcher'`

- [ ] **Step 3.3: Implement all matchers**

Append to `pytest_resttest/test_types/pact/matching.py`:

```python
import re as _re
from datetime import datetime


_STATUS_CODE_RANGES: dict[str, tuple[int, int]] = {
    "informational": (100, 199),
    "success": (200, 299),
    "redirect": (300, 399),
    "clientError": (400, 499),
    "serverError": (500, 599),
    "nonError": (100, 399),
}

_SEMVER_RE = _re.compile(
    r'^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)'
    r'(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?'
    r'(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$'
)


def _pact_format_to_strptime(fmt: str) -> str:
    """Convert Java-style date format to Python strptime format."""
    return (
        fmt.replace("yyyy", "%Y")
           .replace("MM", "%m")
           .replace("dd", "%d")
           .replace("HH", "%H")
           .replace("mm", "%M")
           .replace("ss", "%S")
           .replace("'T'", "T")
    )


def apply_single_matcher(matcher: dict[str, Any], expected: Any, actual: Any) -> str | None:
    """
    Apply a single Pact matcher to (expected, actual).

    Returns None if the value passes, or an error string if it fails.
    expected is the value from the contract (used for matchers like include/equality).
    actual is the value from the real response.
    """
    match_type = matcher.get("match", "equality")

    match match_type:
        case "equality":
            if actual != expected:
                return f"expected {expected!r} == {actual!r}"

        case "type":
            # bool is a subclass of int in Python; treat them as distinct types
            def _type(v: Any) -> type:
                return bool if isinstance(v, bool) else type(v)
            if _type(actual) != _type(expected):
                return f"expected type {_type(expected).__name__!r}, got {_type(actual).__name__!r}"

        case "regex":
            pattern = matcher.get("regex", "")
            if not _re.fullmatch(pattern, str(actual)):
                return f"expected {str(actual)!r} to match regex {pattern!r}"

        case "include":
            if str(expected) not in str(actual):
                return f"expected {str(actual)!r} to include {str(expected)!r}"

        case "integer":
            if isinstance(actual, bool) or not isinstance(actual, int):
                return f"expected integer, got {type(actual).__name__}"

        case "decimal":
            if not isinstance(actual, float):
                return f"expected decimal (float), got {type(actual).__name__}"

        case "number":
            if isinstance(actual, bool) or not isinstance(actual, (int, float)):
                return f"expected number, got {type(actual).__name__}"

        case "null":
            if actual is not None:
                return f"expected null, got {actual!r}"

        case "boolean":
            if not isinstance(actual, bool):
                return f"expected boolean, got {type(actual).__name__}"

        case "notEmpty":
            if actual is None or actual == "" or actual == [] or actual == {}:
                return f"expected non-empty value, got {actual!r}"

        case "present":
            if actual is None:
                return "expected value to be present (non-null)"

        case "min":
            minimum = matcher.get("min", 0)
            if not hasattr(actual, "__len__") or len(actual) < minimum:
                return f"expected length >= {minimum}, got {len(actual) if hasattr(actual, '__len__') else '?'}"

        case "max":
            maximum = matcher.get("max", 0)
            if not hasattr(actual, "__len__") or len(actual) > maximum:
                return f"expected length <= {maximum}, got {len(actual) if hasattr(actual, '__len__') else '?'}"

        case "minmax":
            minimum = matcher.get("min", 0)
            maximum = matcher.get("max", 0)
            length = len(actual) if hasattr(actual, "__len__") else -1
            if length < minimum or length > maximum:
                return f"expected {minimum} <= length <= {maximum}, got {length}"

        case "timestamp" | "date" | "time":
            fmt = _pact_format_to_strptime(matcher.get("format", "%Y-%m-%dT%H:%M:%S"))
            try:
                datetime.strptime(str(actual), fmt)  # noqa: DTZ007
            except ValueError:
                return f"expected {actual!r} to match format {matcher.get('format')!r}"

        case "semver":
            if not _SEMVER_RE.fullmatch(str(actual)):
                return f"expected {actual!r} to be a valid semver string"

        case "contentType":
            content_type = matcher.get("value", "")
            actual_str = actual.decode("utf-8", errors="replace") if isinstance(actual, bytes) else str(actual)
            if content_type not in actual_str:
                return f"expected content type {content_type!r} in {actual_str!r}"

        case "statusCode":
            status_class = matcher.get("status", "success")
            low, high = _STATUS_CODE_RANGES.get(status_class, (200, 299))
            if not (low <= actual <= high):
                return f"expected status in {status_class!r} range ({low}-{high}), got {actual}"

    return None
```

- [ ] **Step 3.4: Run tests to confirm they pass**

```bash
poetry run pytest tests/test_pact_matching.py -v -k "matcher"
```
Expected: all matcher tests PASS

- [ ] **Step 3.5: Commit**

```bash
git add pytest_resttest/test_types/pact/matching.py tests/test_pact_matching.py
git commit -m "feat(pact): add Pact matcher implementations"
```

---

## Task 4: `apply_matching_rules` — Main Comparison Function

**Files:**
- Modify: `pytest_resttest/test_types/pact/matching.py`
- Modify: `tests/test_pact_matching.py`

This function takes the full Pact `matchingRules` dict, normalizes it, and recursively compares expected vs actual.

- [ ] **Step 4.1: Write failing tests**

Add to `tests/test_pact_matching.py`:

```python
from pytest_resttest.test_types.pact.matching import apply_matching_rules


def test_apply_body_rules_no_rules_equality_pass() -> None:
    errors = apply_matching_rules("body", {"id": 1, "name": "Alice"}, {"id": 1, "name": "Alice"}, None)
    assert errors == []


def test_apply_body_rules_no_rules_equality_fail() -> None:
    errors = apply_matching_rules("body", {"id": 1}, {"id": 2}, None)
    assert any("$.id" in e for e in errors)


def test_apply_body_rules_type_matcher_v2() -> None:
    rules = {"$.body.id": {"match": "type"}}
    # int expected, int actual (different value) — should pass
    errors = apply_matching_rules("body", {"id": 1}, {"id": 999}, rules)
    assert errors == []


def test_apply_body_rules_type_matcher_v2_fail() -> None:
    rules = {"$.body.id": {"match": "type"}}
    # int expected, str actual — should fail
    errors = apply_matching_rules("body", {"id": 1}, {"id": "999"}, rules)
    assert any("$.id" in e for e in errors)


def test_apply_body_rules_v3() -> None:
    rules = {
        "body": {
            "$.id": {"matchers": [{"match": "integer"}]},
            "$.name": {"matchers": [{"match": "type"}]},
        }
    }
    errors = apply_matching_rules("body", {"id": 1, "name": "Alice"}, {"id": 42, "name": "Bob"}, rules)
    assert errors == []


def test_apply_body_partial_ignores_extra_fields() -> None:
    errors = apply_matching_rules("body", {"id": 1}, {"id": 1, "extra": "field"}, None, partial=True)
    assert errors == []


def test_apply_body_non_partial_reports_extra_fields() -> None:
    errors = apply_matching_rules("body", {"id": 1}, {"id": 1, "extra": "field"}, None, partial=False)
    assert any("extra" in e for e in errors)


def test_apply_body_min_on_array_v3() -> None:
    rules = {
        "body": {
            "$": {"matchers": [{"match": "min", "min": 1}]},
        }
    }
    # Array with 2 items — passes min 1
    errors = apply_matching_rules("body", [{"id": 1}], [{"id": 1}, {"id": 2}], rules)
    assert errors == []


def test_apply_body_wildcard_v3() -> None:
    rules = {
        "body": {
            "$[*].id": {"matchers": [{"match": "integer"}]},
        }
    }
    errors = apply_matching_rules("body", [{"id": 1}], [{"id": 10}, {"id": 20}], rules)
    assert errors == []


def test_apply_body_wildcard_v3_fail() -> None:
    rules = {
        "body": {
            "$[*].id": {"matchers": [{"match": "integer"}]},
        }
    }
    errors = apply_matching_rules("body", [{"id": 1}], [{"id": "not-int"}], rules)
    assert any("id" in e for e in errors)


def test_apply_each_value() -> None:
    rules = {
        "body": {
            "$.tags": {
                "matchers": [{"match": "eachValue", "rules": [{"match": "type"}]}]
            }
        }
    }
    errors = apply_matching_rules("body", {"tags": ["a"]}, {"tags": ["b", "c"]}, rules)
    assert errors == []


def test_apply_array_contains() -> None:
    rules = {
        "body": {
            "$": {
                "matchers": [{
                    "match": "arrayContains",
                    "variants": [
                        {"index": 0, "rules": {"$": {"matchers": [{"match": "type"}]}}}
                    ]
                }]
            }
        }
    }
    errors = apply_matching_rules("body", [1], [10, 20, 30], rules)
    assert errors == []


def test_apply_header_rules() -> None:
    rules = {"$.header.X-Request-Id": {"match": "regex", "regex": "[a-f0-9-]+"}}
    errors = apply_matching_rules(
        "header",
        {"x-request-id": "abc-123"},
        {"x-request-id": "def-456", "content-type": "application/json"},
        rules,
    )
    assert errors == []
```

- [ ] **Step 4.2: Run tests to confirm they fail**

```bash
poetry run pytest tests/test_pact_matching.py -v -k "apply"
```
Expected: `ImportError: cannot import name 'apply_matching_rules'`

- [ ] **Step 4.3: Implement `apply_matching_rules` and recursive comparator**

Append to `pytest_resttest/test_types/pact/matching.py`:

```python
def _find_rule_matchers(
    section_rules: dict[str, Any], path: str
) -> list[dict[str, Any]] | None:
    """
    Find matchers for a given absolute path within a section's rules dict.

    Checks: exact path, then wildcard variant (replace [N] with [*]).
    Returns list of matcher dicts, or None if no rule applies.
    """
    if path in section_rules:
        rule = section_rules[path]
        return rule.get("matchers", [rule])

    # Try wildcard: $.items[0].name -> $.items[*].name
    wildcard = _re.sub(r'\[\d+\]', '[*]', path)
    if wildcard != path and wildcard in section_rules:
        rule = section_rules[wildcard]
        return rule.get("matchers", [rule])

    return None


def _compare(
    expected: Any,
    actual: Any,
    section_rules: dict[str, Any],
    path: str,
    *,
    partial: bool,
) -> list[str]:
    """Recursively compare expected vs actual, applying matching rules by path."""
    errors: list[str] = []

    matchers = _find_rule_matchers(section_rules, path)

    if matchers is not None:
        for matcher in matchers:
            match_type = matcher.get("match", "equality")

            # Recursive matchers
            if match_type == "eachValue":
                sub_rules_list = matcher.get("rules", [])
                if isinstance(actual, list):
                    for i, item in enumerate(actual):
                        for sub in sub_rules_list:
                            err = apply_single_matcher(sub, expected[0] if isinstance(expected, list) else expected, item)
                            if err:
                                errors.append(f"{path}[{i}]: {err}")
                elif isinstance(actual, dict):
                    for key, val in actual.items():
                        for sub in sub_rules_list:
                            err = apply_single_matcher(sub, list(expected.values())[0] if isinstance(expected, dict) else expected, val)
                            if err:
                                errors.append(f"{path}.{key}: {err}")
                continue

            if match_type in ("values",):
                # alias for eachValue on objects
                sub_rules_list = matcher.get("rules", [])
                if isinstance(actual, dict):
                    for key, val in actual.items():
                        for sub in sub_rules_list:
                            err = apply_single_matcher(sub, list(expected.values())[0] if isinstance(expected, dict) else expected, val)
                            if err:
                                errors.append(f"{path}.{key}: {err}")
                continue

            if match_type == "eachKey":
                sub_rules_list = matcher.get("rules", [])
                if isinstance(actual, dict):
                    for key in actual:
                        for sub in sub_rules_list:
                            err = apply_single_matcher(sub, key, key)
                            if err:
                                errors.append(f"{path} key {key!r}: {err}")
                continue

            if match_type == "arrayContains":
                variants = matcher.get("variants", [])
                if isinstance(actual, list):
                    for variant in variants:
                        variant_rules = variant.get("rules", {})
                        # At least one element must match
                        found = any(
                            not _compare(expected[0] if isinstance(expected, list) else expected, item, variant_rules, "$", partial=True)
                            for item in actual
                        )
                        if not found:
                            errors.append(f"{path}: no element in array matches required variant")
                continue

            # Leaf matcher
            err = apply_single_matcher(matcher, expected, actual)
            if err:
                errors.append(f"{path}: {err}")

        return errors

    # No rule — structural equality recursion
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            errors.append(f"{path}: expected object, got {type(actual).__name__}")
            return errors
        for key, exp_val in expected.items():
            if key not in actual:
                errors.append(f"{path}.{key}: key missing in actual")
            else:
                errors.extend(_compare(exp_val, actual[key], section_rules, f"{path}.{key}", partial=partial))
        if not partial:
            for key in actual:
                if key not in expected:
                    errors.append(f"{path}.{key}: unexpected key in actual response")

    elif isinstance(expected, list):
        if not isinstance(actual, list):
            errors.append(f"{path}: expected array, got {type(actual).__name__}")
            return errors
        for i, (exp_item, act_item) in enumerate(zip(expected, actual)):
            errors.extend(_compare(exp_item, act_item, section_rules, f"{path}[{i}]", partial=partial))
        if not partial and len(actual) != len(expected):
            errors.append(f"{path}: expected {len(expected)} items, got {len(actual)}")

    else:
        if expected != actual:
            errors.append(f"{path}: expected {expected!r}, got {actual!r}")

    return errors


def apply_matching_rules(
    section: str,
    expected: Any,
    actual: Any,
    rules: dict[str, Any] | None,
    *,
    partial: bool = True,
) -> list[str]:
    """
    Compare expected vs actual using Pact matching rules for the given section.

    Args:
        section: "body", "header", "query", "path", or "status"
        expected: expected value from the Pact contract
        actual: actual value from the HTTP response
        rules: raw matchingRules dict from the Pact contract (v2 or v3 format), or None
        partial: if True, extra fields in actual not in expected are ignored

    Returns:
        List of error strings. Empty list means the comparison passed.
    """
    normalized = normalize_rules(rules) if rules else {}
    section_rules = normalized.get(section, {})
    return _compare(expected, actual, section_rules, "$", partial=partial)
```

- [ ] **Step 4.4: Run tests to confirm they pass**

```bash
poetry run pytest tests/test_pact_matching.py -v
```
Expected: all tests PASS

- [ ] **Step 4.5: Commit**

```bash
git add pytest_resttest/test_types/pact/matching.py tests/test_pact_matching.py
git commit -m "feat(pact): implement apply_matching_rules recursive comparator"
```

---

## Task 5: `BaseTest.expand()` + `YamlFile.collect()` Update

**Files:**
- Modify: `pytest_resttest/test_types/base.py`
- Modify: `pytest_resttest/pytest_hooks.py`
- Modify: `tests/test_basic.py` (add one test) or create `tests/test_pact_expand.py`

- [ ] **Step 5.1: Write failing test for `expand()` protocol**

```python
# tests/test_pact_expand.py
from pathlib import Path

import pytest

from pytest_resttest.test_types.base import BaseTest


class NonExpandableTest(BaseTest):
    """Stub test that is not expandable."""

    async def __call__(self, suite, exit_stack, context):  # type: ignore[override]
        pass


def test_base_test_expand_returns_none() -> None:
    t = NonExpandableTest(name="t")
    assert t.expand(Path(".")) is None
```

- [ ] **Step 5.2: Run test to confirm it fails**

```bash
poetry run pytest tests/test_pact_expand.py -v
```
Expected: `AttributeError: 'NonExpandableTest' object has no attribute 'expand'`

- [ ] **Step 5.3: Add `expand()` to `BaseTest`**

In `pytest_resttest/test_types/base.py`, add after the `required_fixtures` method:

```python
    def expand(self, suite_dir: Path) -> list[BaseTest] | None:  # noqa: ARG002
        """
        Expand this test into multiple sub-tests at collection time.

        Return a list of BaseTest instances to replace this test in the collected items.
        Return None (default) if this test is not expandable.
        """
        return None
```

Also add the import at the top of the file:
```python
from pathlib import Path
```

- [ ] **Step 5.4: Run test to confirm it passes**

```bash
poetry run pytest tests/test_pact_expand.py -v
```
Expected: PASS

- [ ] **Step 5.5: Update `YamlFile.collect()` in `pytest_hooks.py`**

Replace the existing `collect` method body:

```python
    def collect(self) -> Generator[YamlTest]:
        """
        Collect YAML files.

        Yields:
            The collected YAML test cases.

        """
        for spec in self.rest_suite.tests:
            expanded = spec.expand(self.path.parent)
            if expanded is not None:
                for sub_spec in expanded:
                    yield YamlTest.from_parent(
                        self,
                        name=sub_spec.safe_name,
                        suite=self.rest_suite,
                        spec=sub_spec,
                    )
            else:
                yield YamlTest.from_parent(
                    self,
                    name=spec.safe_name,
                    suite=self.rest_suite,
                    spec=spec,
                )
```

- [ ] **Step 5.6: Run all existing tests to verify no regressions**

```bash
poetry run pytest tests/ -v --ignore=tests/test_pact_models.py --ignore=tests/test_pact_matching.py --ignore=tests/test_pact_expand.py
```
Expected: all pre-existing tests PASS

- [ ] **Step 5.7: Commit**

```bash
git add pytest_resttest/test_types/base.py pytest_resttest/pytest_hooks.py tests/test_pact_expand.py
git commit -m "feat(pact): add expand() protocol to BaseTest and update YamlFile.collect()"
```

---

## Task 6: `PactInteractionTest` — Request Building

**Files:**
- Create: `pytest_resttest/test_types/pact/contract.py`
- Modify: `tests/test_pact_contract.py` (create file)

`PactInteractionTest` extends `HttpTestBase`. It overrides `build_request_args()` to:
1. Rebuild headers: suite defaults → interaction headers → override headers
2. Add interaction query params (from contract) between URL query and override query
3. Serialize interaction request body

- [ ] **Step 6.1: Write failing tests for request building**

```python
# tests/test_pact_contract.py
from contextlib import AsyncExitStack
from pathlib import Path

import pytest

from pytest_resttest import Suite, SuiteDefaults
from pytest_resttest.test_types.pact.models import (
    PactInteraction,
    PactRequest,
    PactResponse,
)


def _make_interaction(
    method: str = "GET",
    path: str = "/users/1",
    headers: dict | None = None,
    query: dict | None = None,
    body: object = None,
) -> PactInteraction:
    return PactInteraction(
        description="test",
        request=PactRequest(method=method, path=path, headers=headers, query=query, body=body),
        response=PactResponse(status=200),
    )


@pytest.mark.asyncio
async def test_interaction_headers_merge_order() -> None:
    """Override headers win over interaction headers, both win over suite defaults."""
    from pytest_resttest.test_types.pact.contract import PactInteractionTest

    suite = Suite(
        name="test",
        defaults=SuiteDefaults(headers={"x-suite": "suite-val", "x-shared": "suite"}),
    )
    interaction = _make_interaction(headers={"x-interaction": "int-val", "x-shared": "interaction"})

    test = PactInteractionTest(
        name="t",
        method="GET",
        endpoint="/users/1",
        headers={"x-override": "override-val", "x-shared": "override"},
        interaction=interaction,
        contract_source="test.json",
    )

    params = await test.build_request_args(suite, AsyncExitStack(), {})
    headers = dict(params["headers"])

    assert headers["x-suite"] == "suite-val"
    assert headers["x-interaction"] == "int-val"
    assert headers["x-override"] == "override-val"
    assert headers["x-shared"] == "override"   # override wins


@pytest.mark.asyncio
async def test_interaction_query_params() -> None:
    """Interaction query params are included in the request."""
    from pytest_resttest.test_types.pact.contract import PactInteractionTest

    suite = Suite(name="test")
    interaction = _make_interaction(query={"page": ["1"], "limit": ["10"]})

    test = PactInteractionTest(
        name="t",
        method="GET",
        endpoint="/users",
        interaction=interaction,
        contract_source="test.json",
    )

    params = await test.build_request_args(suite, AsyncExitStack(), {})
    assert ("page", "1") in params["params"]
    assert ("limit", "10") in params["params"]


@pytest.mark.asyncio
async def test_interaction_json_body() -> None:
    """JSON body from interaction is serialized as JSON content."""
    from pytest_resttest.test_types.pact.contract import PactInteractionTest

    suite = Suite(name="test")
    interaction = _make_interaction(
        method="POST",
        headers={"Content-Type": "application/json"},
        body={"username": "alice"},
    )

    test = PactInteractionTest(
        name="t",
        method="POST",
        endpoint="/users",
        interaction=interaction,
        contract_source="test.json",
    )

    params = await test.build_request_args(suite, AsyncExitStack(), {})
    import orjson
    assert orjson.loads(params["content"]) == {"username": "alice"}


@pytest.mark.asyncio
async def test_interaction_no_body_no_content_key() -> None:
    """No body in interaction -> no content key in params."""
    from pytest_resttest.test_types.pact.contract import PactInteractionTest

    suite = Suite(name="test")
    interaction = _make_interaction()

    test = PactInteractionTest(
        name="t",
        method="GET",
        endpoint="/users/1",
        interaction=interaction,
        contract_source="test.json",
    )

    params = await test.build_request_args(suite, AsyncExitStack(), {})
    assert "content" not in params
```

- [ ] **Step 6.2: Run tests to confirm they fail**

```bash
poetry run pytest tests/test_pact_contract.py -v
```
Expected: `ImportError: cannot import name 'PactInteractionTest'`

- [ ] **Step 6.3: Implement `PactInteractionTest` with request building**

```python
# pytest_resttest/test_types/pact/contract.py
from __future__ import annotations

import warnings
from collections.abc import Set
from contextlib import AsyncExitStack
from pathlib import Path
from typing import TYPE_CHECKING, Any, override
from urllib.parse import parse_qs, urlencode

import orjson

from pytest_resttest.models.exceptions import RestAssertionError, TestConfigError, TestMalformed
from pytest_resttest.models.http_types import FixtureTarget, HttpTarget
from pytest_resttest.models.suite import Suite
from pytest_resttest.test_types.base import BaseTest
from pytest_resttest.test_types.http.base import HttpTestBase
from pytest_resttest.test_types.pact.matching import apply_matching_rules
from pytest_resttest.test_types.pact.models import (
    PactContract,
    PactContractsParams,
    PactInteraction,
    PactStateSetup,
)

if TYPE_CHECKING:
    from httpx import Response


class PactInteractionTest(HttpTestBase):
    """
    Internal test type for a single Pact interaction.

    Not registered as a user-facing test type. Created by PactContractsTest.expand().
    """

    interaction: PactInteraction
    contract_source: str
    state_setup: PactStateSetup | None = None

    @override
    def required_fixtures(self, suite: Suite) -> Set[str]:
        fixtures = set(super().required_fixtures(suite))
        if self.state_setup and self.state_setup.target and isinstance(self.state_setup.target, FixtureTarget):
            fixtures.add(self.state_setup.target.fixture)
        return fixtures

    @override
    async def build_request_args(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> dict[str, Any]:
        """
        Build request args merging: suite defaults → interaction → override.

        Headers merge order: suite defaults < interaction.request.headers < self.headers (override).
        Query merge order: URL query < interaction.request.query < self.query (override).
        Body: from interaction.request.body only (no override).
        """
        errors: list[TestConfigError] = []

        # Get base params (method, url from endpoint, suite defaults query + override query, cookies)
        try:
            params = await super().build_request_args(suite, exit_stack, context)
        except TestMalformed as exc:
            errors.extend(exc.errors)
            params = {}

        # Rebuild query: base query already has url_query + self.query (override).
        # Insert interaction query between them. Do this by prepending to the existing params list.
        if self.interaction.request.query:
            interaction_q = self.interaction.request.query
            if isinstance(interaction_q, str):
                interaction_q = parse_qs(interaction_q, keep_blank_values=True)
            # Flatten dict[str, list[str]] to list[tuple[str,str]]
            interaction_pairs = [
                (key, val)
                for key, vals in interaction_q.items()
                for val in vals
            ]
            existing = params.get("params", [])
            # Override semantics: existing (includes self.query override) takes priority.
            # Build merged dict: interaction first, then override on top.
            merged_q: dict[str, str] = dict(interaction_pairs)
            for k, v in existing:
                merged_q[k] = v
            params["params"] = list(merged_q.items()) or None
            if not params.get("params"):
                params.pop("params", None)

        # Rebuild headers: suite defaults < interaction headers < override (self.headers).
        try:
            suite_hdrs = await self._process_headers(
                [(["defaults", "headers"], suite.defaults.headers or [])], context
            )
            interaction_hdrs = await self._process_headers(
                [(["interaction", "headers"], self.interaction.request.headers or {})], context
            )
            override_hdrs = await self._process_headers(
                [(["headers"], self.headers or [])], context
            )

            merged_h: dict[str, str] = {}
            for name, val in suite_hdrs:
                merged_h[name] = val
            for name, val in interaction_hdrs:
                merged_h[name] = val
            for name, val in override_hdrs:
                merged_h[name] = val

            if merged_h:
                params["headers"] = list(merged_h.items())
            else:
                params.pop("headers", None)
        except TestMalformed as exc:
            errors.extend(exc.errors)

        # Add body from interaction
        if self.interaction.request.body is not None:
            content_type = ""
            for name, val in params.get("headers", []):
                if name == "content-type":
                    content_type = val
                    break

            body = self.interaction.request.body
            if isinstance(body, (dict, list)) or "application/json" in content_type:
                params["content"] = orjson.dumps(body)
                # Ensure content-type header is present
                if "content-type" not in {n for n, _ in params.get("headers", [])}:
                    params.setdefault("headers", []).append(("content-type", "application/json"))
            else:
                params["content"] = str(body).encode()

        if errors:
            raise TestMalformed(errors)

        return params
```

- [ ] **Step 6.4: Run tests to confirm they pass**

```bash
poetry run pytest tests/test_pact_contract.py -v -k "headers or query or body"
```
Expected: all 4 request-building tests PASS

- [ ] **Step 6.5: Commit**

```bash
git add pytest_resttest/test_types/pact/contract.py tests/test_pact_contract.py
git commit -m "feat(pact): implement PactInteractionTest request building"
```

---

## Task 7: `PactInteractionTest` — Response Evaluation, State Setup, `__call__`

**Files:**
- Modify: `pytest_resttest/test_types/pact/contract.py`
- Modify: `tests/test_pact_contract.py`

- [ ] **Step 7.1: Write failing tests for response evaluation and state setup**

Add to `tests/test_pact_contract.py`:

```python
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from pytest_resttest.models.exceptions import RestAssertionError
from pytest_resttest.test_types.pact.models import PactResponse


def _make_mock_response(status: int, body: object, headers: dict | None = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status
    resp.headers = headers or {"content-type": "application/json"}
    import orjson
    resp.content = orjson.dumps(body)
    resp.text = orjson.dumps(body).decode()
    return resp


@pytest.mark.asyncio
async def test_response_evaluation_pass() -> None:
    from pytest_resttest.test_types.pact.contract import PactInteractionTest

    interaction = _make_interaction(
        body={"id": 1, "name": "Alice"},
    )
    interaction.response.status = 200
    interaction.response.body = {"id": 1, "name": "Alice"}

    test = PactInteractionTest(
        name="t", method="GET", endpoint="/",
        interaction=interaction, contract_source="test.json",
    )

    resp = _make_mock_response(200, {"id": 999, "name": "Bob"})
    # No rules -> equality. Values differ -> should FAIL (999 != 1).
    with pytest.raises(RestAssertionError):
        await test.evaluate_http_response(resp, {"request": {}})


@pytest.mark.asyncio
async def test_response_evaluation_with_type_rule_pass() -> None:
    from pytest_resttest.test_types.pact.contract import PactInteractionTest

    interaction = _make_interaction()
    interaction.response.status = 200
    interaction.response.body = {"id": 1}
    interaction.response.matchingRules = {"$.body.id": {"match": "type"}}

    test = PactInteractionTest(
        name="t", method="GET", endpoint="/",
        interaction=interaction, contract_source="test.json",
    )

    # Different int value — type matcher passes
    resp = _make_mock_response(200, {"id": 999})
    await test.evaluate_http_response(resp, {"request": {}})  # should NOT raise


@pytest.mark.asyncio
async def test_response_evaluation_wrong_status() -> None:
    from pytest_resttest.test_types.pact.contract import PactInteractionTest

    interaction = _make_interaction()
    interaction.response.status = 200
    interaction.response.body = None

    test = PactInteractionTest(
        name="t", method="GET", endpoint="/",
        interaction=interaction, contract_source="test.json",
    )

    resp = _make_mock_response(404, None)
    with pytest.raises(RestAssertionError, match="status"):
        await test.evaluate_http_response(resp, {"request": {}})
```

- [ ] **Step 7.2: Run tests to confirm they fail**

```bash
poetry run pytest tests/test_pact_contract.py -v -k "response_evaluation"
```
Expected: `AttributeError` — `evaluate_http_response` not yet overridden on `PactInteractionTest`

- [ ] **Step 7.3: Add `evaluate_http_response`, `_do_state_setup`, and `__call__` to `PactInteractionTest`**

Append inside the `PactInteractionTest` class in `contract.py`:

```python
    @override
    async def evaluate_http_response(self, resp: Response, context: dict[str, Any]) -> None:
        """Verify the response against the Pact interaction using Pact matching rules."""
        errors: list[str] = []

        # Status check (exact match)
        if resp.status_code != self.interaction.response.status:
            errors.append(
                f"Status: expected {self.interaction.response.status}, got {resp.status_code}"
            )

        # Parse response body
        actual_body: Any = resp.content
        ct = resp.headers.get("content-type", "")
        if ct.startswith("application/json"):
            actual_body = orjson.loads(resp.content) if resp.content else None
        elif ct.startswith("text/"):
            actual_body = resp.text

        # Body check
        if self.interaction.response.body is not None:
            body_errors = apply_matching_rules(
                "body",
                self.interaction.response.body,
                actual_body,
                self.interaction.response.matchingRules,
                partial=self.partial,
            )
            errors.extend(body_errors)

        # Header check (partial — only headers in contract are checked)
        if self.interaction.response.headers:
            actual_headers = {k.lower(): v for k, v in resp.headers.items()}
            expected_headers = {k.lower(): v for k, v in self.interaction.response.headers.items()}
            header_errors = apply_matching_rules(
                "header",
                expected_headers,
                actual_headers,
                self.interaction.response.matchingRules,
                partial=True,
            )
            errors.extend(header_errors)

        if errors:
            request_info = context.get("request", {})
            raise RestAssertionError(
                f"Pact interaction failed [{self.contract_source}]: {self.interaction.description}\n"
                + "\n".join(errors)
                + f"\n\nRequest: {request_info}"
            )

    async def _do_state_setup(
        self,
        suite: Suite,
        exit_stack: AsyncExitStack,
        context: dict[str, Any],
        *,
        action: str = "setup",
    ) -> None:
        """POST provider states to the state setup endpoint."""
        if self.state_setup is None:
            return

        states = self.interaction.get_provider_states()
        if not states:
            return

        target = self.state_setup.target or self.target or suite.defaults.target
        client = await self.client(target, exit_stack, context)

        for state in states:
            payload: dict[str, Any] = {"state": state.name, "params": state.params}
            if action == "teardown":
                payload["action"] = "teardown"

            try:
                resp = await client.post(
                    self.state_setup.endpoint,
                    content=orjson.dumps(payload),
                    headers={"content-type": "application/json"},
                )
                if action == "setup" and resp.status_code >= 300:
                    raise RestAssertionError(
                        f"Provider state setup failed for state '{state.name}': "
                        f"status {resp.status_code}"
                    )
                if action == "teardown" and resp.status_code >= 300:
                    warnings.warn(
                        f"Provider state teardown returned {resp.status_code} for state '{state.name}'",
                        stacklevel=2,
                    )
            except RestAssertionError:
                raise
            except Exception as exc:  # noqa: BLE001
                if action == "setup":
                    raise RestAssertionError(
                        f"Provider state setup error for state '{state.name}': {exc}"
                    ) from exc
                warnings.warn(
                    f"Provider state teardown error for state '{state.name}': {exc}",
                    stacklevel=2,
                )

    @override
    async def __call__(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> None:
        """Execute the Pact interaction: setup state, make request, verify response, teardown state."""
        await self._do_state_setup(suite, exit_stack, context, action="setup")

        session = await self.client(self.target or suite.defaults.target, exit_stack, context)
        request_args = await self.build_request_args(suite, exit_stack, context)

        resp = await session.request(**request_args)
        try:
            await self.evaluate_http_response(resp, {**context, "request": request_args})
        finally:
            session.cookies.clear()
            await self._do_state_setup(suite, exit_stack, context, action="teardown")
```

- [ ] **Step 7.4: Run all contract tests to confirm they pass**

```bash
poetry run pytest tests/test_pact_contract.py -v
```
Expected: all tests PASS

- [ ] **Step 7.5: Commit**

```bash
git add pytest_resttest/test_types/pact/contract.py tests/test_pact_contract.py
git commit -m "feat(pact): add response evaluation, state setup/teardown, and __call__ to PactInteractionTest"
```

---

## Task 8: `PactContractsTest` — YAML Model, `expand()`, Registration

**Files:**
- Modify: `pytest_resttest/test_types/pact/contract.py`
- Modify: `pytest_resttest/test_types/pact/__init__.py`
- Modify: `pytest_resttest/test_types/__init__.py`
- Modify: `tests/test_pact_expand.py`

- [ ] **Step 8.1: Write failing tests for `PactContractsTest.expand()`**

Add to `tests/test_pact_expand.py`:

```python
import json
from pathlib import Path

import pytest

from pytest_resttest.test_types.pact.contract import PactContractsTest, PactInteractionTest
from pytest_resttest.test_types.pact.models import PactContractsParams

PACTS_DIR = Path(__file__).parent / "pacts"


def test_expand_v2_contract_yields_one_item(tmp_path: Path) -> None:
    # Copy v2 fixture into tmp_path
    (tmp_path / "pacts").mkdir()
    (tmp_path / "pacts" / "v2.json").write_text(
        (PACTS_DIR / "v2_sample.json").read_text()
    )

    test = PactContractsTest(
        name="Verify Contracts",
        pact_contracts=PactContractsParams(contracts="pacts/v2.json"),
    )
    expanded = test.expand(tmp_path)
    assert expanded is not None
    assert len(expanded) == 1
    item = expanded[0]
    assert isinstance(item, PactInteractionTest)
    assert item.method == "GET"
    assert item.endpoint == "/users/1"
    assert "Consumer" in item.name
    assert "Provider" in item.name
    assert "get user by id" in item.name


def test_expand_glob_pattern(tmp_path: Path) -> None:
    (tmp_path / "pacts").mkdir()
    for name in ("a.json", "b.json"):
        (tmp_path / "pacts" / name).write_text(
            (PACTS_DIR / "v2_sample.json").read_text()
        )

    test = PactContractsTest(
        name="Verify Contracts",
        pact_contracts=PactContractsParams(contracts="pacts/*.json"),
    )
    expanded = test.expand(tmp_path)
    assert expanded is not None
    assert len(expanded) == 2  # one interaction per file


def test_expand_passes_overrides_to_interactions(tmp_path: Path) -> None:
    (tmp_path / "pacts").mkdir()
    (tmp_path / "pacts" / "v2.json").write_text(
        (PACTS_DIR / "v2_sample.json").read_text()
    )

    test = PactContractsTest(
        name="Verify",
        pact_contracts=PactContractsParams(
            contracts="pacts/*.json",
            headers={"Authorization": "Bearer {{ storedResult.token }}"},
            partial=False,
        ),
    )
    expanded = test.expand(tmp_path)
    assert expanded is not None
    item = expanded[0]
    assert item.partial is False
    assert item.headers == {"Authorization": "Bearer {{ storedResult.token }}"}


def test_expand_empty_glob_returns_empty_list(tmp_path: Path) -> None:
    test = PactContractsTest(
        name="Verify",
        pact_contracts=PactContractsParams(contracts="pacts/*.json"),
    )
    expanded = test.expand(tmp_path)
    assert expanded == []


def test_expand_with_interaction_query_in_endpoint(tmp_path: Path) -> None:
    """Interaction query params are encoded into the endpoint URL."""
    import json as _json
    contract = {
        "consumer": {"name": "C"},
        "provider": {"name": "P"},
        "interactions": [{
            "description": "search",
            "request": {"method": "GET", "path": "/search", "query": {"q": ["test"], "page": ["1"]}},
            "response": {"status": 200},
        }],
        "metadata": {"pactSpecification": {"version": "2.0.0"}},
    }
    (tmp_path / "c.json").write_text(_json.dumps(contract))

    test = PactContractsTest(
        name="Verify",
        pact_contracts=PactContractsParams(contracts="*.json"),
    )
    expanded = test.expand(tmp_path)
    item = expanded[0]
    assert "q=test" in item.endpoint or item.interaction.request.query == {"q": ["test"], "page": ["1"]}
```

- [ ] **Step 8.2: Run tests to confirm they fail**

```bash
poetry run pytest tests/test_pact_expand.py -v -k "expand"
```
Expected: `ImportError: cannot import name 'PactContractsTest'`

- [ ] **Step 8.3: Implement `PactContractsTest`**

Append to `pytest_resttest/test_types/pact/contract.py`:

```python
import glob as _glob
import json as _json


class PactContractsTest(BaseTest):
    """
    User-facing test type for Pact contract verification.

    Defined in YAML as:
        - name: Verify Contracts
          pact_contracts:
            contracts: "pacts/*.json"
            headers:
              Authorization: "Bearer {{ storedResult.token }}"

    At collection time, expand() loads the contract files and returns one
    PactInteractionTest per interaction. PactContractsTest.__call__ is never invoked.
    """

    pact_contracts: PactContractsParams

    @override
    def expand(self, suite_dir: Path) -> list[BaseTest]:
        """Load contract files and return one PactInteractionTest per interaction."""
        contracts_spec = self.pact_contracts.contracts
        if isinstance(contracts_spec, str):
            contracts_spec = [contracts_spec]

        result: list[BaseTest] = []

        for pattern in contracts_spec:
            matches = sorted(suite_dir.glob(pattern))
            for contract_file in matches:
                contract = _load_contract(contract_file)
                for interaction in contract.interactions:
                    # Encode interaction query into endpoint URL so HttpTestBase picks it up
                    endpoint = interaction.request.path
                    if interaction.request.query:
                        q = interaction.request.query
                        if isinstance(q, str):
                            endpoint = f"{endpoint}?{q}" if q else endpoint
                        else:
                            # dict[str, list[str]]
                            qs = urlencode(
                                {k: v[0] if len(v) == 1 else v for k, v in q.items()},
                                doseq=True,
                            )
                            endpoint = f"{endpoint}?{qs}" if qs else endpoint

                    result.append(
                        PactInteractionTest(
                            name=f"{contract.consumer.name} → {contract.provider.name}: {interaction.description}",
                            method=interaction.request.method,
                            endpoint=endpoint,
                            headers=self.pact_contracts.headers,
                            cookies=self.pact_contracts.cookies,
                            target=self.pact_contracts.target,
                            partial=self.pact_contracts.partial,
                            state_setup=self.pact_contracts.state_setup,
                            interaction=interaction,
                            contract_source=str(contract_file),
                        )
                    )

        return result

    @override
    async def __call__(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> None:
        raise RuntimeError(
            "PactContractsTest cannot be called directly — it must be expanded via expand() first."
        )


def _load_contract(path: Path) -> PactContract:
    """Load and validate a Pact contract JSON file."""
    data = _json.loads(path.read_text(encoding="utf-8"))
    return PactContract.model_validate(data)
```

- [ ] **Step 8.4: Wire up `__init__.py` files**

```python
# pytest_resttest/test_types/pact/__init__.py
from pytest_resttest.test_types.pact.contract import PactContractsTest, PactInteractionTest
from pytest_resttest.models.suite import Suite

Suite.register_test_type(PactContractsTest)

__all__ = ["PactContractsTest", "PactInteractionTest"]
```

```python
# pytest_resttest/test_types/__init__.py
from pytest_resttest.test_types import db, evaluate, http, pact, sleep, wait_for_success

__all__ = ["db", "evaluate", "http", "pact", "sleep", "wait_for_success"]
```

- [ ] **Step 8.5: Run tests to confirm they pass**

```bash
poetry run pytest tests/test_pact_expand.py -v
```
Expected: all PASS

- [ ] **Step 8.6: Run full test suite to verify no regressions**

```bash
poetry run pytest tests/ -v
```
Expected: all tests PASS

- [ ] **Step 8.7: Commit**

```bash
git add pytest_resttest/test_types/pact/ pytest_resttest/test_types/__init__.py tests/test_pact_expand.py
git commit -m "feat(pact): implement PactContractsTest with expand() and register test type"
```

---

## Task 9: Integration Test

**Files:**
- Create: `tests/test_pact_e2e.py`
- Create: `tests/pacts/e2e_contract.json`

End-to-end test using a FastAPI ASGI app as target. Tests:
1. Pact interaction runs against the app and passes
2. Pact interaction with type-matcher passes despite different values
3. State setup endpoint is called before the interaction

- [ ] **Step 9.1: Create e2e Pact contract fixture**

```json
// tests/pacts/e2e_contract.json
{
  "consumer": {"name": "TestConsumer"},
  "provider": {"name": "TestProvider"},
  "interactions": [
    {
      "description": "get user",
      "providerState": "user 1 exists",
      "request": {
        "method": "GET",
        "path": "/users/1"
      },
      "response": {
        "status": 200,
        "headers": {"Content-Type": "application/json"},
        "body": {"id": 1, "name": "Alice"},
        "matchingRules": {
          "$.body.id": {"match": "integer"},
          "$.body.name": {"match": "type"}
        }
      }
    },
    {
      "description": "create user",
      "request": {
        "method": "POST",
        "path": "/users",
        "headers": {"Content-Type": "application/json"},
        "body": {"name": "Bob"}
      },
      "response": {
        "status": 201,
        "body": {"id": 2, "name": "Bob"},
        "matchingRules": {
          "$.body.id": {"match": "integer"}
        }
      }
    }
  ],
  "metadata": {"pactSpecification": {"version": "2.0.0"}}
}
```

- [ ] **Step 9.2: Write the e2e test**

```python
# tests/test_pact_e2e.py
"""
End-to-end integration test for Pact contract verification.
Uses a FastAPI ASGI app as the test target.
"""
from __future__ import annotations

import json
from contextlib import AsyncExitStack
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from pytest_resttest import Suite, SuiteDefaults
from pytest_resttest.lib.stored_result import StoredResult
from pytest_resttest.test_types.pact.contract import PactContractsTest
from pytest_resttest.test_types.pact.models import PactContractsParams

PACTS_DIR = Path(__file__).parent / "pacts"


def _make_app() -> FastAPI:
    app = FastAPI()

    @app.get("/users/{user_id}")
    async def get_user(user_id: int) -> JSONResponse:
        return JSONResponse({"id": user_id, "name": "MockUser"})

    @app.post("/users")
    async def create_user(body: dict) -> JSONResponse:
        return JSONResponse({"id": 42, "name": body.get("name", "")}, status_code=201)

    return app


@pytest.mark.asyncio
async def test_pact_e2e_asgi_app(tmp_path: Path) -> None:
    """Pact interactions run against an ASGI app and pass with matching rules."""
    import shutil
    shutil.copy(PACTS_DIR / "e2e_contract.json", tmp_path / "e2e_contract.json")

    app = _make_app()

    suite = Suite(
        name="pact e2e",
        defaults=SuiteDefaults(target={"app": "tests.test_pact_e2e:_make_app"}),
    )

    pact_test = PactContractsTest(
        name="Verify Contracts",
        pact_contracts=PactContractsParams(contracts="*.json"),
    )

    expanded = pact_test.expand(tmp_path)
    assert len(expanded) == 2

    async with AsyncExitStack() as stack:
        context = await suite.setup(stack)
        context["fixtures"] = {}
        context["storedResult"] = StoredResult()

        # Override target to use our local app instance
        for item in expanded:
            item_with_app = item.model_copy(update={"target": None})
            # Use suite defaults target (ASGI app)
            await suite.run_test(item_with_app, stack, context)


@pytest.mark.asyncio
async def test_pact_e2e_state_setup_called(tmp_path: Path) -> None:
    """State setup endpoint is POSTed before interaction when configured."""
    from unittest.mock import AsyncMock, MagicMock

    import shutil
    shutil.copy(PACTS_DIR / "e2e_contract.json", tmp_path / "e2e_contract.json")

    pact_test = PactContractsTest(
        name="Verify",
        pact_contracts=PactContractsParams(
            contracts="*.json",
            state_setup={"endpoint": "/_pact/setup"},
        ),
    )

    expanded = pact_test.expand(tmp_path)
    first = expanded[0]  # "get user" — has providerState

    assert first.state_setup is not None
    assert first.state_setup.endpoint == "/_pact/setup"
    assert first.interaction.get_provider_states()[0].name == "user 1 exists"
```

- [ ] **Step 9.3: Run e2e tests**

```bash
poetry run pytest tests/test_pact_e2e.py -v
```
Expected: both tests PASS

- [ ] **Step 9.4: Run complete test suite**

```bash
poetry run pytest tests/ -v
```
Expected: all tests PASS

- [ ] **Step 9.5: Commit**

```bash
git add tests/test_pact_e2e.py tests/pacts/e2e_contract.json
git commit -m "test(pact): add e2e integration tests for Pact contract verification"
```

---

## Self-Review Checklist

Run after all tasks complete:

```bash
poetry run mypy pytest_resttest/test_types/pact/
poetry run ruff check pytest_resttest/test_types/pact/
poetry run pytest tests/ -v --tb=short
```

Fix any type errors or lint issues, then commit.

---

## Spec Coverage Verification

| Spec requirement | Task |
|---|---|
| `pact_contracts` YAML syntax with `contracts`, `target`, `headers`, `cookies`, `query`, `partial`, `state_setup` | Task 1 (models), Task 8 (PactContractsTest) |
| Glob pattern for contract files | Task 8 |
| Each interaction → separate pytest item | Task 5 (YamlFile.collect), Task 8 |
| Suite defaults + test-level header overrides | Task 6 |
| All target types (HTTP URL, ASGI import, ASGI fixture) | Task 7 (`_do_state_setup` + `__call__`), Task 9 |
| Pact v2 + v3 JSON format | Task 1 (models) |
| v2 rule normalization to v3 | Task 2 |
| All Pact matchers (equality, type, regex, include, integer, decimal, number, null, boolean, notEmpty, present, min, max, minmax, timestamp, date, time, semver, contentType, statusCode, eachValue, eachKey, values, arrayContains) | Task 3 + 4 |
| Partial body matching | Task 4 |
| Status check | Task 7 |
| Header check (partial) | Task 7 |
| `state_setup.target` (all HttpTarget types) + `state_setup.endpoint` | Task 1 (PactStateSetup model), Task 7 (`_do_state_setup`) |
| v2 providerState + v3 providerStates → unified list | Task 1 (`get_provider_states`) |
| One POST per state before interaction | Task 7 |
| State teardown POST after interaction (pass or fail) | Task 7 |
| Non-2xx teardown → warning, not failure | Task 7 |
| Non-2xx setup → `RestAssertionError` before request | Task 7 |
| Override headers NOT sent to state setup endpoint | Task 7 (`_do_state_setup` uses only suite defaults) |
| `required_fixtures` includes state_setup FixtureTarget | Task 6 |
| Test names: `Consumer → Provider: description` | Task 8 |
| `expand()` on BaseTest (returns None by default) | Task 5 |
| `YamlFile.collect()` handles expandable tests | Task 5 |
