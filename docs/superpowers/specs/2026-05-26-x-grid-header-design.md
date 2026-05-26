# X-Grid Request Identifier Header

**Date:** 2026-05-26  
**Status:** Approved

## Summary

Every HTTP request sent by pytest-resttest automatically carries an `X-Grid` header containing a human-readable, unique-per-test identifier. This makes it easy to correlate server-side logs with specific test items. The identifier is also surfaced in pytest output — always on failure, and in verbose mode for passing tests.

## Identifier Format

```
{suite_safe_name}/{test_index}/{test_safe_name}
```

Examples:
- `test_users/3/create_user` — 4th test in `test_users.yaml`, test named `create_user`
- `test_health/0/wait_for_service/2` — 1st test in suite, 2nd WaitForSuccess attempt

**`test_index`** is a flat, 0-based sequential counter over all collected items (including expanded tests) within a `YamlFile`. Assigned in `YamlFile.collect()`, passed to `YamlTest.__init__`.

**WaitForSuccess suffix:** When a test is retried via `WaitForSuccess`, a 1-based attempt number is appended: `{base_id}/{attempt}`. Non-retried tests have no suffix.

Safe names use the existing `safe_name` property (alphanumeric + underscore).

## Data Flow

```
YamlFile.collect()
  └── idx counter (flat, sequential, 0-based)
  └── YamlTest(test_index=idx, ...)

YamlTest._run_test()
  ├── x_grid_id = f"{suite.safe_name}/{test_index}/{spec.safe_name}"
  ├── self.xgrid_id = x_grid_id          # stored for pytest hooks
  └── context["x_grid_id"] = x_grid_id  # flows into test execution

Suite.run_test() → test(suite, stack, test_context)

WaitForSuccess.__call__()                # only when wrapping an HTTP test
  └── context["x_grid_attempt"] = attempt + 1   # set before each inner call
  └── await self.wait_for(suite, exit_stack, context)

HttpTestBase.build_request_args()
  ├── reads context.get("x_grid_id")
  ├── reads context.get("x_grid_attempt")       # None for non-retry tests
  ├── composes header value:
  │     attempt is None → "{x_grid_id}"
  │     attempt present → "{x_grid_id}/{attempt}"
  └── prepends ("x-grid", value) as first headers source entry
      (user's suite/test headers processed after → user can override)

pytest_runtest_logreport hookimpl
  └── when == "call", hasattr(item, "xgrid_id")
  └── report.sections.append(("X-Grid", item.xgrid_id))
      → always visible in failure output
      → visible with -v for passing tests
```

## Components Changed

| File | Change |
|---|---|
| `pytest_resttest/pytest_hooks.py` | `YamlFile.collect()` tracks `idx`, passes to `YamlTest`; `YamlTest.__init__` stores `test_index`; `_run_test()` generates and stores `xgrid_id` + sets context; new module-level `pytest_runtest_logreport` hookimpl |
| `pytest_resttest/test_types/http/base.py` | `build_request_args()` reads `x_grid_id`/`x_grid_attempt` from context, prepends `x-grid` header |
| `pytest_resttest/test_types/wait_for_success.py` | Sets `context["x_grid_attempt"]` (1-indexed) before each `wait_for` call |

No new files. No new models. No public API changes. No new dependencies.

## Header Injection Detail

`build_request_args()` currently builds headers by calling `_process_headers` with:
```python
[
    (["defaults", "headers"], suite.defaults.headers or []),
    (["headers"], self.headers or []),
]
```

X-Grid is injected as a new first source:
```python
[
    (["x_grid"], {"x-grid": x_grid_value}),   # NEW — injected first
    (["defaults", "headers"], suite.defaults.headers or []),
    (["headers"], self.headers or []),
]
```

Because `_process_complex` uses dict-merge semantics (later keys overwrite earlier), user headers naturally override X-Grid if desired.

X-Grid injection is skipped entirely if `context.get("x_grid_id")` is None (non-HTTP context, or future test types that don't go through `build_request_args`).

## Pytest Output Behavior

| Scenario | X-Grid visible? |
|---|---|
| Test fails | Yes — in failure block, always |
| Test passes, no `-v` | No (sections not shown for passing tests without verbose) |
| Test passes, `-v` | Yes — after status line |
| Non-HTTP test (Evaluate, Sleep) | xgrid_id set on node, shown in pytest output per above; no HTTP header sent (correct) |

## Testing

- Unit test: `YamlTest` has correct `test_index` and `xgrid_id` format after `collect()`
- Unit test: `HttpTestBase.build_request_args()` includes `x-grid` header when context has `x_grid_id`
- Unit test: `x-grid` header omitted when `x_grid_id` absent from context
- Unit test: user-defined header with key `x-grid` overrides auto-injected value
- Unit test: `WaitForSuccess` sets `x_grid_attempt` 1-indexed per attempt
- Unit test: header value includes attempt suffix when `x_grid_attempt` present
- E2E: server receives expected `X-Grid` header value

## Out of Scope

- Configurable header name (always `X-Grid`)
- Opt-out per suite/test (always injected for HTTP tests)
- Propagating X-Grid to response validation
