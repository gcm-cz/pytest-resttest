# Pact Recording — Design Spec

**Status:** approved, not yet implemented
**Extends:** [2026-05-07-pact-contract-testing-design.md](2026-05-07-pact-contract-testing-design.md)

---

## Goal

Let an existing HTTP test **record** its request/response as a Pact interaction, and thereafter
**verify** against that recording — so a Pact contract can be produced from a suite that already
exercises the provider, instead of being hand-authored.

The consuming project's problem this solves: a frontend whose test mocks are hand-written fiction.
Both sides of a seam agree with each other rather than with reality, so a feature can be dead while
its suite is green. A recorded-and-verified contract is the provider's *real* output, committed —
the frontend loads it as mock data, and any later provider change to a contracted field fails the
provider's own suite.

### Non-goals

- No consumer-side library, mock server, or contract *generation from the consumer*. Recording is
  provider-side.
- No changes to `PactContractsTest`. Verifying externally-authored contracts is untouched; this is
  an additional, inline path.
- No redaction. See [Limitations](#limitations).
- Pact v4 interaction types remain unsupported, as before.

---

## Why recording rides on existing tests

A pure recorder needs a source of requests, and `PactContractsTest.expand()` derives its test items
*from the contract file* — so with no contract there is nothing to expand, and nothing to record.
Recording therefore attaches to tests that already exist.

This also solves provider state for free. A recorded interaction is only replayable if the provider
is in the same state, which normally means a `state_setup` endpoint the provider must implement. An
annotated test sits inside a suite that already created its own fixtures and rows, so the state that
produced the response is the state that verifies it. Entity responses — the ones with real ids and
real relationships — become coverable without authoring a single new request.

---

## YAML Syntax

```yaml
name: Product CRUD
pact_meta:                        # optional; required only if any test in the suite records
  consumer: frontend
  provider: warehouse-api

tests:
  - name: create product
    method: POST
    endpoint: /api/v1/products/
    json: [{name: Widget}]
    status: 201
    response: "{{ value | store('p') }}"

  - name: get product
    method: GET
    endpoint: /api/v1/products/{{ storedResult.p.0.id }}
    status: 200
    pact: contracts/products-crud.json     # record target / verify source
    pact_probe: true                       # optional, default false — see Matcher selection
    pact_volatile:                         # optional — JSONPaths forced to `type` matchers
      - "$.last_modified_at"
```

`pact` is resolved relative to the suite YAML file's directory, matching `pact_contracts.contracts`.

A test carrying `pact` behaves as it always did — status and `response` assertions still run. The
annotation *adds* a second, independent check against the stored interaction.

---

## Two modes on one annotation

| Mode | Trigger | Behaviour of an annotated test |
|------|---------|-------------------------------|
| Verify | default | Runs normally, then compares its response against the stored interaction via `apply_matching_rules("body", …, partial=self.partial)`. A missing contract file, or a contract with no interaction for this test, **fails**. |
| Record | `--pact-record` | Runs normally, then writes/updates its interaction in the contract file. No comparison is performed. |

Recording is a write, so the run that records asserts nothing about the contract. That is inherent
and is the reason for the gating below: the value comes from the *diff* being reviewed, and from
every subsequent run verifying against it.

### Interaction identity

An interaction is keyed by the test's `name` within its contract file. Re-recording **replaces** the
interaction with that description rather than appending, so repeated `--pact-record` runs converge
instead of growing the file. Test names are already unique within a suite.

---

## Matcher selection

Recording must produce a contract that stays green on re-run despite volatile values (ids,
timestamps, generated ranks), while still pinning values that genuinely matter. For a schema
descriptor, `display: "badge"` must record as **equality** — a `type` matcher there would assert
nothing, which is the failure mode this whole effort exists to prevent.

Precedence, first match wins per leaf:

1. **`pact_volatile` paths** — explicit JSONPaths, always `{"match": "type"}`. Author's word is final.
2. **Stability probe** — when `pact_probe: true` *and* the method is idempotent (`GET`/`HEAD`), the
   recorder issues the request a second time and diffs the two bodies. Every leaf whose value
   differed gets `{"match": "type"}`. This discovers volatility empirically rather than guessing it.
3. **Heuristics** — applied only to leaves not already matched:
   - key named `id` or ending `_id`, with an integer value → `{"match": "type"}`
   - string value parsing as ISO-8601 date or datetime → `{"match": "regex"}` with the corresponding
     ISO pattern
4. **Everything else** — recorded as equality (no rule emitted).

Emitted rules use Pact **v3** `matchingRules` shape (`{"body": {"$.path": {"matchers": [...]}}}`),
which `normalize_rules()` already consumes.

### On the probe being opt-in

The probe defaults to **off**, so the default path is heuristics plus explicit overrides. The
accepted risk: a volatile leaf that neither the heuristics nor an override catches records as
equality, and the *next* run fails.

That failure is made self-diagnosing rather than mysterious. When verification fails on a leaf whose
recorded and actual values differ but whose **types match**, the error appends:

```
  $.rank: expected 'a0z' got 'a1B'
      leaf differs in value but not type — likely volatile.
      Add `pact_volatile: ["$.rank"]`, or set `pact_probe: true` and re-record.
```

So the fix is one line, not a debugging session.

---

## Gating and safety

- Recording happens **only** with `--pact-record`. There is no environment variable and no
  auto-create.
- A missing contract file, or a missing interaction, **fails** without the flag — reporting the exact
  command to run. It is never silently created, so a deleted or mistyped path cannot be re-baselined
  from current behaviour.
- resttest **refuses to record when CI is detected** (`CI` environment variable set to a truthy
  value), exiting with an error. A misconfigured pipeline therefore cannot self-approve a contract
  change; contract changes reach the default branch only as a reviewed diff.

`--pact-record` is registered via `pytest_addoption` in `pytest_hooks.py`, which currently defines no
options.

---

## File layout

One contract file per suite; all of that suite's annotated interactions accumulate in it. This
matches Pact's own consumer/provider file model and keeps interactions together with the suite state
that produced them.

```
tests/test_products/test_crud.yaml
  └── contracts/products-crud.json
      { consumer: {...}, provider: {...}, interactions: [get product, list products, ...] }
```

Serialisation reuses the existing `PactContract` / `PactInteraction` / `PactRequest` / `PactResponse`
models — the recorder builds those objects and dumps them, so recorded files are by construction
readable by `PactContractsTest`. Files are written with sorted keys and a trailing newline so diffs
are stable.

`consumer` and `provider` come from suite-level `pact_meta`. A suite with a recording test and no
`pact_meta` fails validation at load time with a message naming the missing key.

Written `metadata` declares `pactSpecification.version: "3.0.0"`.

---

## Architecture

### Modified files

| File | Change |
|------|--------|
| `test_types/http/base.py` | `HttpTestBase` gains `pact: str \| None`, `pact_probe: bool = False`, `pact_volatile: list[str] = []`. `__call__` performs the probe fetch (the HTTP client is reachable only there) and puts the second body in `context`; `evaluate_http_response` dispatches to record or verify at the end — the same extension point `PactInteractionTest` already overrides. |
| `pytest_hooks.py` | `pytest_addoption` registering `--pact-record`; expose the flag to tests. |
| `models/suite.py` | `Suite` gains `pact_meta: PactMeta \| None`; validator requiring it when any test carries `pact`. |
| `test_types/pact/matching.py` | Extend the failure message with the volatile-leaf hint (above). No change to matching semantics. |

### New files

| File | Purpose |
|------|---------|
| `test_types/pact/record.py` | `record_interaction()` (build + merge + write) and `select_matchers()` (the precedence ladder). |
| `test_types/pact/models.py` | *(modified)* add `PactMeta`. |

### Data flow — record

```
HttpTestBase.__call__
  → build request, issue it
  → if self.pact and record mode and pact_probe and method idempotent:
        issue the request a second time; context["pact_probe_body"] = second body
  → evaluate_http_response(resp, context)
        evaluate status / response as today
        if self.pact and record mode:
            select_matchers(body, context.get("pact_probe_body"), self.pact_volatile)
            record_interaction(path, meta, self.name, request, response, rules)
                load existing contract if present
                replace-or-append interaction by description
                write
```

### Data flow — verify

```
HttpTestBase.__call__ → evaluate_http_response(resp, context)
  → evaluate status / response as today
  → if self.pact and not record mode:
        load contract (missing → fail with record command)
        find interaction by description (missing → fail with record command)
        apply_matching_rules("body", stored.body, actual, stored.matchingRules, partial=self.partial)
        errors → RestAssertionError, with the volatile-leaf hint appended where applicable
```

`partial` keeps its existing default of `True`, so a provider that **adds** a field does not fail an
existing contract, while a **removed** or **changed** contracted field does.

---

## Testing

`tests/test_pact_record.py`, following the `tests/test_pact_e2e.py` pattern — a local FastAPI app
plus `ASGITarget`, `Suite` constructed in Python, contract written under `tmp_path`.

| Test | Asserts |
|------|---------|
| `test_record_creates_contract` | `--pact-record` writes a file readable by `PactContract`, with one interaction per annotated test. |
| `test_recorded_contract_verifies` | A second run without the flag passes against what was just recorded. |
| `test_rerecord_replaces_interaction` | Recording twice yields one interaction, not two. |
| `test_provider_changes_value_fails` | Changing a contracted equality value fails verification. |
| `test_provider_adds_field_passes` | Adding a response field does not fail an existing contract (R2). |
| `test_provider_removes_field_fails` | Removing a contracted field fails. |
| `test_volatile_leaf_with_probe_stays_green` | An endpoint returning a changing timestamp, recorded with `pact_probe: true`, verifies green on a later run (R1). |
| `test_volatile_leaf_without_probe_hints` | The same endpoint without the probe fails, and the message contains the `pact_volatile` hint. |
| `test_pact_volatile_override_wins` | An explicit path is type-matched even when the probe saw it stable. |
| `test_missing_contract_fails_with_command` | No file, no flag → failure naming `--pact-record`. |
| `test_missing_pact_meta_fails_at_load` | A recording test without `pact_meta` fails suite validation. |
| `test_refuses_record_under_ci` | `CI=true` plus `--pact-record` errors instead of writing. |
| `test_probe_skipped_for_non_idempotent` | `pact_probe: true` on a POST does not issue a second request. |

---

## Limitations

- **No redaction.** Recording writes the response verbatim. Contracts are committed artifacts and
  become frontend test fixtures, so a recorder pointed at a non-synthetic dataset will commit
  whatever it saw. Record only against synthetic test data.
- **The probe is opt-in**, so volatility is guessed by default. Mitigated by the hint above, not
  eliminated.
- **The probe assumes a stable provider between two calls.** An endpoint whose value changes on a
  schedule rather than per-request (a clock rolling to the next minute) can still record a leaf as
  equality; `pact_volatile` is the remedy.
- **Recording asserts nothing** about the contract during the recording run. Safety comes from the
  reviewed diff plus every subsequent verifying run.
- Request bodies are recorded as sent, after Jinja rendering — a recorded request therefore contains
  concrete ids from that run. This does not affect provider verification (the request is reissued
  from the suite's own live state, not from the contract) but does mean recorded request bodies are
  illustrative rather than replayable standalone.
- Pact v4 interaction types remain unsupported.

---

## File structure summary

```
pytest_resttest/
  pytest_hooks.py                ← add pytest_addoption(--pact-record)
  models/suite.py                ← Suite.pact_meta + validator
  test_types/
    http/base.py                 ← pact / pact_probe / pact_volatile; record-or-verify dispatch
    pact/
      models.py                  ← add PactMeta
      matching.py                ← volatile-leaf hint in failure message
      record.py                  ← NEW: select_matchers(), record_interaction()
tests/
  test_pact_record.py            ← NEW
docs/superpowers/specs/
  2026-08-26-pact-recording-design.md   ← this file
```
