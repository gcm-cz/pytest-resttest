# Pact Contract Testing — Design Spec

**Date**: 2026-05-07
**Status**: Approved

## Goal

Add a `pact_contracts` test type to pytest-resttest that loads Pact contract files (glob pattern), executes each interaction as an HTTP request against the configured target, and verifies the response using Pact matching rules. The test runs within a standard test suite alongside other tests, sharing `storedResult` for runtime overrides such as auth tokens.

---

## YAML Syntax

```yaml
tests:
  # Prior tests can populate storedResult
  - name: Login
    method: POST
    endpoint: /auth/login
    json: {username: testuser, password: secret}
    status: 200
    response:
      access_token: "{{ value | store('token') }}"

  # Pact verification — expands to one pytest item per interaction
  - name: Verify User Service Contracts
    pact_contracts:
      contracts: "pacts/user-service/*.json"  # str or list[str], glob relative to suite YAML file
      target: http://localhost:8080             # optional; falls back to suite defaults.target
      headers:                                  # optional; applied to every interaction request
        Authorization: "Bearer {{ storedResult.token }}"
      cookies: {}                               # optional override
      query: {}                                 # optional override
      partial: true                             # optional, default true — body match mode
      state_setup:                              # optional; see Provider States
        target: http://localhost:8080           # optional HttpTarget; defaults to pact_contracts.target
        endpoint: /_pact/setup                  # required when state_setup is present
```

Each interaction yields a pytest test named: `{consumer} → {provider}: {interaction description}`.

All Pact contract file paths are resolved relative to the YAML suite file directory at collection time.

---

## Architecture

### New files

```
pytest_resttest/test_types/pact/
├── __init__.py        # imports PactContractsTest, PactInteractionTest; registers PactContractsTest
├── contract.py        # PactContractsTest + PactInteractionTest
├── models.py          # Pydantic models for Pact v2/v3 JSON format
└── matching.py        # Pact matching rules engine
```

### New Pydantic model: `PactStateSetup`

```python
class PactStateSetup(BaseModel):
    target: HttpTarget | None = None  # defaults to pact_contracts.target
    endpoint: str                     # e.g. "/_pact/setup"
```

Used in `PactContractsParams.state_setup: PactStateSetup | None`.

### Modified files

| File | Change |
|---|---|
| `pytest_resttest/test_types/base.py` | Add `expand(suite_dir: Path) -> list[BaseTest] \| None` returning `None` by default |
| `pytest_resttest/pytest_hooks.py` | `YamlFile.collect()` calls `spec.expand(path)` when non-None |
| `pytest_resttest/test_types/__init__.py` | Import `pact` subpackage so test types register |

### Class diagram

```
BaseTest
  └── PactContractsTest     (registered test type; user-defined in YAML)
                             .expand(suite_dir) → list[PactInteractionTest]

BaseTest → HttpTestBase
              └── PactInteractionTest   (internal; not user-facing; not registered)
                    overrides:
                      build_request_args()   — merges interaction headers + override headers
                      evaluate_http_response() — uses Pact matching engine
```

`PactInteractionTest` extends `HttpTestBase` to inherit:
- `client()` — creates/caches httpx clients for all target types (URL, ASGI import, ASGI fixture)
- `_process_headers/cookies/query()` — Jinja template evaluation
- `build_request_args()` base — URL parsing, suite defaults merge

### Data flow

**Collection phase** (pytest collection, before any tests run):
1. `YamlFile.collect()` calls `spec.expand(self.path.parent)` on `PactContractsTest`
2. `expand()` resolves glob patterns, loads each contract JSON, creates one `PactInteractionTest` per interaction
3. Each `PactInteractionTest` is yielded as a separate `YamlTest` item

**Execution phase** (test runs):
1. `PactInteractionTest.__call__(suite, exit_stack, context)` is invoked
2. `build_request_args()` evaluates Jinja templates in override headers/cookies with live `storedResult`
3. Interaction request headers merge: suite defaults → interaction.request.headers → override headers
4. Interaction request body is sent (JSON if `Content-Type: application/json`, raw bytes otherwise)
5. `evaluate_http_response()` applies Pact matching rules to the actual response
6. Failures raise `RestAssertionError` (same as existing HTTP tests) with path, expected vs actual, and request details

**Failure mode**: Each interaction is an independent pytest item. Failures do not stop subsequent interactions.

---

## Pact JSON Format Support

### Supported Pact versions

- Pact v2 (`application/vnd.pact.v2+json`)
- Pact v3 (`application/vnd.pact.v3+json`)

### Pact JSON structure (Pydantic models in `models.py`)

```
PactContract
  ├── consumer: PactParty          {name: str}
  ├── provider: PactParty          {name: str}
  ├── metadata.pactSpecification.version: str  (used to detect v2 vs v3)
  └── interactions: list[PactInteraction]

PactInteraction
  ├── description: str
  ├── providerState: str | None                    (v2)
  ├── providerStates: list[{name, params}] | None  (v3)
  ├── request: PactRequest
  └── response: PactResponse

PactRequest
  ├── method: str
  ├── path: str
  ├── headers: dict[str, str] | None
  ├── query: dict[str, list[str]] | str | None
  └── body: Any | None

PactResponse
  ├── status: int
  ├── headers: dict[str, str] | None
  ├── body: Any | None
  └── matchingRules: dict[str, Any] | None   (v2: flat; v3: nested under body/header/query keys)
```

---

## Matching Rules Engine

### Path syntax

Pact paths use JsonPath-like syntax: `$.body.user.name`, `$.body.items[0].id`, `$.body.items[*].id`.

The engine supports:
- Object field access: `$.field.subfield`
- Array index: `[n]`
- Wildcard: `[*]` — applies matcher to every element

### Normalisation (v2 → v3)

v2 rules (`$.body.field → {match: "type"}`) are normalised to v3 form (`body → {$.field → {matchers: [{match: "type"}]}}`) before processing.

### Supported matchers

| Matcher | Behaviour |
|---|---|
| `equality` | `actual == expected` (default) |
| `type` | `type(actual) == type(expected)` |
| `regex` | `re.fullmatch(rule.regex, str(actual))` |
| `include` | `str(expected) in str(actual)` |
| `integer` | `isinstance(actual, int) and not isinstance(actual, bool)` |
| `decimal` | `isinstance(actual, float)` |
| `number` | `isinstance(actual, (int, float)) and not isinstance(actual, bool)` |
| `null` | `actual is None` |
| `boolean` | `isinstance(actual, bool)` |
| `notEmpty` | `actual is not None and actual != "" and actual != [] and actual != {}` |
| `present` | field exists (not missing key) |
| `min` | `len(actual) >= rule.min` |
| `max` | `len(actual) <= rule.max` |
| `minmax` | `rule.min <= len(actual) <= rule.max` |
| `timestamp` | parses `actual` with `rule.format` using `datetime.strptime` |
| `date` | parses `actual` date portion |
| `time` | parses `actual` time portion |
| `semver` | validates `actual` is a valid semver string |
| `contentType` | checks `actual` bytes decode as the given content type |
| `statusCode` | checks response status falls in class (informational/success/redirect/clientError/serverError/nonError) |
| `eachValue` | applies sub-matcher to every value in the array/object |
| `eachKey` | applies sub-matcher to every key in the object |
| `values` | applies sub-matcher to every value in the object (v4 alias for `eachValue` on objects) |
| `arrayContains` | each variant in `rule.variants` must match at least one element in `actual` |

Where a path has no matching rule, the default comparison is `equality`.
Where a path is under a wildcard (`[*]`), the rule applies to every element at that position.

### What `partial: true` means for Pact responses

When `partial: true` (default), fields present in `actual` but absent from `expected` are ignored — consistent with existing HTTP test behavior. For fields present in `expected`, those without a Pact matching rule use equality comparison; those with a matching rule use the specified matcher.

---

## Request Construction

For each interaction, the request is built as follows:

1. **Method**: `interaction.request.method`
2. **URL**: `(target base URL) + interaction.request.path`
3. **Query params**: merged in order — interaction.request.query → override query
4. **Headers**: merged in order — suite.defaults.headers → interaction.request.headers → override headers (test-level overrides win)
5. **Cookies**: merged in order — suite.defaults.cookies → override cookies
6. **Body**: `interaction.request.body` serialized to JSON if interaction headers contain `Content-Type: application/json`, otherwise raw bytes. No override for body (body comes from the contract only).

---

## Response Verification

For each interaction, the response is verified in order:

1. **Status**: `actual.status_code == interaction.response.status` (exact match, no Pact matcher applied to status unless `statusCode` rule is present at `$.status`)
2. **Headers**: fields in `interaction.response.headers` are checked against actual response headers (partial match, Pact `header` matching rules applied)
3. **Body**: `interaction.response.body` compared against actual response body with Pact `body` matching rules applied

Failures are accumulated and raised as a single `RestAssertionError` showing all mismatches, plus the request args.

---

## Error message format

```
Test failed:
┌─ Response body does not match expected: ────────────────────────────
│  $.body.user.id: expected type 'str', got type 'int'
│  $.body.user.name: expected 'regex [a-z]+', got 'John123'
└──────────────────────────────────────────────────────────────────────

┌─ Expected response (status=200): ───────────────────────────────────
│  ...
└──────────────────────────────────────────────────────────────────────

┌─ Actual response (status=200): ─────────────────────────────────────
│  ...
└──────────────────────────────────────────────────────────────────────

┌─ Request: ──────────────────────────────────────────────────────────
│  method: GET
│  url: http://localhost:8080/users/1
│  headers: ...
└──────────────────────────────────────────────────────────────────────

Contract: pacts/user-service/user-service-api.json
Interaction: get existing user
```

---

## Provider States

Pact interactions may declare `providerState` (v2, string) or `providerStates` (v3, list of `{name, params}`).

### Without `state_setup_url`

Provider states are logged as a test note but not acted upon. The caller sets up state via preceding tests or fixtures.

### With `state_setup`

When `state_setup` is configured, `PactInteractionTest.__call__()` POSTs to `state_setup.endpoint` on `state_setup.target` **before** making the interaction request.

`state_setup.target` accepts the same specifiers as `HttpTarget`:
- `http://host:port` — real HTTP URL
- `{app: module:symbol}` — ASGI import
- `{fixture: name}` — ASGI fixture

When `state_setup.target` is omitted, the same target as `pact_contracts.target` is used (falling back to `suite.defaults.target`). The state setup client is retrieved from the same client pool as the interaction client.

Request body:
```
POST <state_setup.endpoint>
Content-Type: application/json

{"state": "user with id 123 exists", "params": {"id": 123, "name": "Alice"}}
```

- For v2 interactions (`providerState: str`): `{"state": "<string>", "params": {}}`
- For v3 interactions (`providerStates: list`): one POST per state entry, in order
- If the POST returns a non-2xx status, the interaction test fails immediately with a `ProviderStateSetupError` before the actual request is made
- Override headers from `pact_contracts.headers` are **not** sent to the setup endpoint — setup uses only suite defaults, keeping auth concerns separate
- If the interaction has no provider states, no setup POST is made

### Teardown

After each interaction (pass or fail), a teardown POST is sent to the same `state_setup` target+path with `{"action": "teardown", "state": "<state>", "params": {...}}`. This follows the standard Pact provider state teardown convention. Non-2xx teardown response is a warning only and does not affect the test result.

---

## Limitations

- Provider state teardown: non-2xx teardown response is a warning only, does not fail the test.
- Pact v4 (`application/vnd.pact.v4+json`) interactions (async messages, sync messages) are not supported — only `Synchronous/HTTP` interaction type. Non-HTTP interactions are skipped during `expand()` (no test item is created) and a warning is emitted to stderr.
- Pact v4 (`application/vnd.pact.v4+json`) interactions (async messages, sync messages) are not supported — only `Synchronous/HTTP` interaction type. Non-HTTP interactions are skipped during `expand()` (no test item is created) and a warning is emitted to stderr.
- The `generators` section of Pact contracts (used for consumer-side mock generation) is not relevant for provider verification and is ignored.

---

## File structure summary

```
pytest_resttest/
  test_types/
    base.py                     ← add expand()
    pact/
      __init__.py               ← register PactContractsTest
      contract.py               ← PactContractsTest, PactInteractionTest
      models.py                 ← PactContract, PactInteraction, PactRequest, PactResponse
      matching.py               ← match(), apply_matching_rules(), path navigation
  pytest_hooks.py               ← update collect() for expand()
  test_types/__init__.py        ← import pact subpackage
docs/
  superpowers/
    specs/
      2026-05-07-pact-contract-testing-design.md   ← this file
```
