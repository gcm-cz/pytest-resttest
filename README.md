# pytest-resttest

A REST API testing framework for Python, as plugin for pytest. Intended to be used for creating
integration tests for RESTful APIs.

## Main concepts

- Each test suite is defined in a separate YAML file.
- Test suite consists of multiple test cases executed in defined order.
- Test suite can be executed separately of other suites, it should not be dependent on other suite results.
- Individual tests in the suite cannot be executed separately.

## Usage

1. Install the package using your preferred package manager, e.g. `pip install pytest-resttest`.

2. Create a test suite in YAML format.
   ```yaml
   name: My test suite
   defaults:
     target: http://localhost:8000/api
   tests:
     - name: Test case 1
       method: GET
       endpoint: /
       status: 200
       response: "Hello world!"
   ```
   Save it as `test_hello.yaml`.

3. Execute the tests by calling `pytest`. The tests are discovered automatically, the same way as pytest discovers Python tests.

## Test suite file reference

Basic structure:

```yaml
name: Test suite name
defaults: Optional default values common for all tests
fixtures: Optional fixtures applied to the test suite
include: Optional list of other test suites to include in this suite
tests: List of test cases.
```

### `defaults`

Optional section to define default values for the test cases in the suite. It can include:

- `target`: The target application against which the tests are executed. This can of course be overriden for each individual
  test case.
- `headers`: Default headers to be sent with each request.
- `params`: Default query parameters to be sent with each request.

### `defaults:target`

Base URL for the API

Can be either a full URL to the server:

```yaml
defaults:
  target: http://localhost:8080/api
```

Or an import specification for the ASGI application:

```yaml
defaults:
  target:
    app: my_project.server:app
```

Or an fixture that provides the ASGI application:

```yaml
defaults:
  target:
    fixture: my_asgi_app_fixture
```

### `defaults:headers`

Default request headers to be sent with each request. These headers are always sent, each test can then include additional
headers.

Can be specified as mapping:

```yaml
defaults:
  headers:
    X-My-Header: header value
```

or as a list of tuples, which allows to specify multiple headers with the same name:

```yaml
defaults:
  headers:
    - [ "X-My-Header", "header value" ]
    - [ "X-My-Header", "another header value" ]
```

### `defaults:cookies`

Default cookies to be sent with each request. These cookies are always sent, each test can then include additional cookies.
Can be specified as mapping:

```yaml
defaults:
  cookies:
    my_cookie: cookie value
```

or as a list of tuples, which allows to specify multiple cookies with the same name:

```yaml
defaults:
  cookies:
    - [ "my_cookie", "cookie value" ]
    - [ "my_cookie", "another cookie value" ]
```

### `fixtures`

Optional section to define fixtures that are applied to the test suite. Fixtures can be used to set up or tear down the
environment for the test suite.

You can use pytest's fixtures directly by specifying their name:

```python
# content of conftest.py

import pytest


@pytest.fixture
async def my_setup_fixture():
    # Setup code here
    yield
    # Teardown code here
```

```yaml
fixtures:
  - my_setup_fixture
```

Or you can use pytest-resttest specific fixtures, that can accept parameters:

### `fixtures::CleanDB`

Predefined fixture that can be used to cleanup the database before or after the test suite execution.

#### Parameters

- `target` (required)

  The database target, the same as for `test::DatabaseQuery`.

- `queries` (required)

  List of SQL queries to be executed to clean the database. All the queries are executed in a single transaction.

- `mode` (optional, default: 'before')

  Defines when the fixture is executed:
    - `before`: The fixture is executed before the test suite.
    - `after`: The fixture is executed after the test suite.
    - `both`: The fixture is executed both before and after the test suite.

```yaml
fixtures:
  - name: CleanDB
    params:
      target:
        host: localhost
        port: 3306
        database: "my_test_db"
      queries:
        - "DELETE FROM `users` WHERE `id` <> 1"
        - "TRUNCATE TABLE `products`"
      mode: both
```

### `fixtures::Evaluate`

Predefined fixture that can be used to evaluate Jinja2 expressions before the test suite execution. Intended use-case
is to pre-fill some values in the test suite's `storedResult`, that can then be used in the tests.

### Parameters

- `template` (required)

  The Jinja2 template to be evaluated.

```yaml
fixtures:
  - name: Evaluate
    params:
      template: |
        {% set current_time = datetime.now() %}
        {% set future_time = current_time + timedelta(days=1) %}
        {
          "current_time": "{{ current_time | isoformat }}",
          "future_time": "{{ future_time | isoformat }}"
        }
```

#### Custom fixtures

You can programatically define your own pytest-resttest fixtures in Python code and register them with the `pytest-resttest`
framework.

```python
# content of conftest.py

from pytest_resttest import Suite, FixtureType


async def my_fixture():
    # Setup code here
    yield
    # Teardown code here


# Register the fixture with the pytest-resttest
Suite.register_fixture("my_setup", FixtureType.SUITE, my_fixture)
```

or just use pytest fixtures.

```python
# content of conftest.py

import pytest


@pytest.fixture
def my_fixture():
    # Setup code here
    yield
    # Teardown code here
```

The usage is then straightforward:

```yaml
fixtures:
  - my_setup
```

The fixture can also accept parameters, which needs to be specified as Pydantic model in the Python code:

```python
from pytest_resttest import Suite, FixtureType
from pydantic import BaseModel


class MyFixtureParams(BaseModel):
    param1: str
    param2: int


async def my_fixture(params: MyFixtureParams):
    # Setup code here
    yield
    # Teardown code here


Suite.register_fixture("my_setup", FixtureType.SUITE, my_fixture, MyFixtureParams)
```

And the usage in the YAML file is as follows:

```yaml
fixtures:
  - name: my_setup
    params:
      param1: value1
      param2: 42
```

#### Accessing fixture data from tests

The result of the fixture execution is available in the test cases via the `fixtures` variable in Jinja2 templates.

For example, if a fixture named `my_fixture` returns a dictionary like `{"key": "value"}`, you can access it in a test case
like this:

```yaml
- name: Test case using fixture data
  method: GET
  endpoint: /api/resource
  status: 200
  response:
    data: "{{ fixtures.my_fixture.key }}"
```

### `include`

The test suite can include other YAML test suites, which are then merged with the specification of the suite. This allows to have
unified setup for a group of test suites, or to reuse common test cases across multiple suites.

```yaml
# test_my_suite.yaml
name: My test suite

include:
  - setup.yaml
  - cleanup.yaml

tests:
  - name: Test case 1
    method: GET
    endpoint: /endpoint1
    status: 200
    response: "Response for endpoint 1"
```

```yaml
# setup.yaml
name: Default options
defaults:
  target: http://localhost:8000/api
```

```yaml
# cleanup.yaml
name: Cleanup the environment

fixtures:
  - name: CleanDB
    params:
      target:
        host: localhost
        port: 3306
        database: "my_test_db"
      queries:
        - "DELETE FROM `users` WHERE `id` <> 1"
        - "TRUNCATE TABLE `products`"

tests:
  - name: Initialize the application
    method: POST
    endpoint: /initialize
    status: 200
    response: "Application initialized"
```

The resulting test suite (`test_my_suite.yaml`) will look like this:

```yaml
name: My test suite
defaults:
  target: http://localhost:8000/api
fixtures:
  - name: CleanDB
    params:
      target:
        host: localhost
        port: 3306
        database: "my_test_db"
      queries:
        - "DELETE FROM `users` WHERE `id` <> 1"
        - "TRUNCATE TABLE `products`"
tests:
  - name: Initialize the application
    method: POST
    endpoint: /initialize
    status: 200
    response: "Application initialized"
  - name: Test case 1
    method: GET
    endpoint: /endpoint1
    status: 200
    response: "Response for endpoint 1"
```

### `include:file`

A file name to include. The path is relative to the file where the include is defined. Symlinks are resolved.

### `pact_meta` (optional)

Suite-level consumer and provider names, written into contracts recorded by this suite.

Required when **any** test in the suite carries [`pact`](#testshttppact-optional); a suite that
declares one without the other fails to load, rather than failing part-way through a run.

```yaml
name: Product API
pact_meta:
  consumer: frontend        # who depends on this API
  provider: warehouse-api   # who serves it
```

Both names are free text. They identify the two parties in the recorded contract file and are not
otherwise interpreted.

### `tests`

A collection of test cases to be executed in the suite. Each test has some common properties:

### `tests[]:name` (required)

Name of the test case. This is used for reporting and debugging purposes. The test name should be short, as it is used as an
identifier.

### `tests[]:desc` or `tests[]:description` (optional)

Optional description of the test case. Can describe in more detail what the test case does, what side effects
it has and what outcome should be expected.

### `tests[]:skip` (optional, default: `false`)

Set to `true` to skip the test case. This can be used to temporarily disable a test case without removing it from the suite.

### `tests::http`

The test case is executed as an HTTP request. The following properties are available.

```yaml
tests:
  - name: Test case 1```
    method: GET
    endpoint: /api/resource
    status: 200
    response: "Expected response"
```

#### `tests::http:target`

The target application or server where the test case should be executed. This can be either a HTTP(s) URL or an import
specification for the ASGI application or a fixture name providing instance of ASGI application.

```yaml
target: http://localhost:8000/api
```

```yaml
target:
  app: my_project.server:app
```

```yaml
target:
  fixture: pytest_fixture_providing_asgi_app
```

When not specified, suite's `defaults:target` is used.

#### `tests::http:endpoint` (required)

The endpoint URL where to send the request.

#### `tests::http:method` (required)

HTTP method to use for the request.

#### `tests::http:headers` (optional)

Additional headers to be sent with the request. These headers are merged with the default headers defined in the suite.

Can be specified as mapping:

```yaml
headers:
  X-My-Header: header value
  X-Other-Header:
    - header value 1
    - header value 2 
```

When headers are also specified in default suite configuration as mapping,

or as a list of tuples:

```yaml
headers:
  - [ "X-My-Header", "header value" ]
  - [ "X-Other-Header", "header value 1" ]
  - [ "X-Other-Header", "header value 2" ]
```

#### `tests::http:cookies` (optional)

Additional cookies to be sent with the request. These cookies are merged with the default cookies defined in the suite.

Can be specified as mapping:

```yaml
cookies:
  my_cookie: cookie value
```

or as a list of tuples:

```yaml
cookies:
  - [ "my_cookie", "cookie value" ]
```

#### `tests::http:query` (optional)

Additional query parameters to be sent with the request.

Can be specified as mapping:

```yaml
query:
  param1: value1
  param2: value2
  param3:
    - value3
    - value4
```

or as a list of tuples:

```yaml
query:
  - [ "param1", "value1" ]
  - [ "param2", "value2" ]
  - [ "param3", "value3" ]
  - [ "param3", "value4" ]
```

#### `tests::http:body` (optional)

A raw data to send as the request body.

#### `tests::http:json` (optional)

Specifies data of the request body, that will be serialized to JSON.

#### `tests::http:form` (optional)

Specifies data of the request body, that will be serialized as `application/x-www-form-urlencoded`.
Expects mapping of form fields to form values.

The mapping can contain multiple values for the same field as a list of values.

#### `tests::http:status` (optional)

Expected HTTP status code of the response. If specifed, actual returned status code is compared with this value. If the values
does not match, the test will fail.

#### `tests::http:response` (optional)

Expected response body of the request. If specified, actual response body is compared with this value. If the values do not match,
the test will fail.

#### `tests::http:response_headers` (optional)

Expected response headers of the request. If specified, actual response headers are compared with this value.
If the value of any specified header does not match, the test will fail.

Accepts the same format as `tests::http:headers` request parameter, i.e. either a mapping or a list of tuples.

#### `tests::http:response_cookies` (optional)

Expected response cookies of the request. If specified, actual response cookies are compared with this value.
If the value of any specified cookie does not match, the test will fail.

Accepts the same format as `tests::http:cookies` request parameter, i.e. either a mapping or a list of tuples.

#### `tests::http:partial` (optional, default: true)

If set to `true`, the test will assume that only partial response structure is provided in the test case. Any extra fields
(recursively) in the actual response are ignored.

Set to `false` to require that the actual response matches the expected response exactly. Any additional fields
are then reported as a test failure.

#### `tests::http:pact` (optional)

Path to a Pact contract file, **relative to the directory containing the suite YAML file**.

The test runs exactly as it otherwise would — `status`, `response` and every other assertion still
apply. The annotation adds a second, independent check against the interaction stored in that file.

What the annotation does depends on whether recording is enabled:

| Mode | Trigger | Behaviour |
|------|---------|-----------|
| Verify | default | The response is compared against the stored interaction. A missing file, or a file with no interaction for this test, fails. |
| Record | `--pact-record` | The interaction is written to the file. Nothing is compared. |

The interaction is identified by the test's `name`. Re-recording **replaces** the interaction with
that name rather than appending, so running with `--pact-record` repeatedly converges on one entry
instead of growing the file.

Recording requires suite-level [`pact_meta`](#pact_meta-optional), and is refused outright when the
`CI` environment variable is set — see [Recording Pact contracts](#recording-pact-contracts).

A test that fails its own assertions records nothing: a response already judged wrong must never
become the contract.

```yaml
name: Product API
pact_meta:
  consumer: frontend
  provider: warehouse-api

defaults:
  target: http://localhost:8080

tests:
  - name: get product
    method: GET
    endpoint: /products/1
    status: 200
    pact: contracts/products.json
```

Record it, then verify against it:

```bash
pytest tests/test_products.yaml --pact-record   # writes contracts/products.json
pytest tests/test_products.yaml                 # verifies against it
```

Because verification uses the same partial-matching rules as
[`tests::http:partial`](#testshttppartial-optional-default-true), a provider that **adds** a field
does not break an existing contract, while a **removed** or **changed** contracted field does.

#### `tests::http:pact_probe` (optional, default: `false`)

Discover which response values are volatile by observing them, instead of guessing from field names.

When recording a `GET` or `HEAD`, the request is issued **twice** and every leaf whose value differed
between the two responses is recorded with a `type` matcher rather than an exact value. Leaves that
stayed the same are recorded as exact values.

This matters because a contract that pins a server-assigned id, a timestamp or a generated sort key
as an exact value will fail on the very next run. The probe finds those automatically:

```yaml
  - name: get order
    method: GET
    endpoint: /orders/1
    status: 200
    pact: contracts/orders.json
    pact_probe: true
```

Ignored for non-idempotent methods (`POST`, `PUT`, `PATCH`, `DELETE`), which are never issued twice —
so enabling it on a `POST` is harmless but has no effect. Also ignored when verifying; only recording
ever issues a second request.

If you leave the probe off and a volatile value slips through, verification says so explicitly:

```
$.seq: expected 3, got 4
      leaf differs in value but not type — likely volatile.
      Add `pact_volatile: ["$.seq"]`, or set `pact_probe: true` and re-record.
```

#### `tests::http:pact_volatile` (optional)

A list of JSONPaths recorded with a `type` matcher regardless of what the probe or the built-in
heuristics conclude. Use it when you know a value varies but cannot or do not want to run the probe —
for example on a `POST`, or for a value that only changes occasionally (a clock rolling over to the
next minute) and so may look stable across two calls.

Targets the **response** only, and always records the real value alongside the matcher — a
downstream fixture can read it. For a value that must not be committed at all, even redacted-away,
use [`pact_secret`](#testshttppact_secret-optional) instead; an entry here that targets the request
body or query raises rather than silently doing nothing (see `pact_secret`'s last paragraph).

Paths use Pact's JSONPath subset:

| Syntax | Meaning |
|--------|---------|
| `$` | The response body root |
| `$.field` | A named key |
| `$.a.b` | Nested keys |
| `$[0]` | A specific array element, by index |
| `$[*]` | Every element of an array |
| `$.items[*].id` | The `id` of every element of `items` |

```yaml
  - name: list orders
    method: GET
    endpoint: /orders
    status: 200
    pact: contracts/orders.json
    pact_volatile:
      - "$[*].id"
      - "$[*].created_at"
      - "$.meta.generated_at"
```

Recording collapses array paths to `[*]` automatically, so a rule written for one element covers all
of them and the contract keeps working when the list grows.

#### `tests::http:pact_secret` (optional)

Like `pact_volatile`, but for a value that must never be committed at all — a token, a password, an
API key. Where `pact_volatile` keeps the real value and only relaxes how strictly it's compared,
`pact_secret` **replaces** the value with a placeholder (`[REDACTED]`) in what gets written, and (for
a response value) also installs a matcher that accepts any value at all, so the placeholder still
verifies against whatever the real value turns out to be on a later run — confirmed by actually
running verification after recording, not merely by asserting the matcher exists.

| | `pact_volatile` | `pact_secret` |
|---|---|---|
| Real value | recorded | replaced with `[REDACTED]` |
| Verifies against a later, different value | yes, if same type (`type` matcher) | yes, response only, **any** type (a placeholder can't preserve the original's type — an int redacted to a string would fail a `type` matcher); a request/query path is never compared at all |
| Targets | response only | response, request body, or query parameter |
| An unmatched path | silently installs an inert rule — see below | **raises** |

The **path grammar is the same** — `$`, `$.field`, `$[0]`, `$[*]`, nested paths — but the two keys
resolve paths differently, and that difference is exactly where `pact_secret` is stricter:

- `pact_volatile`'s paths are installed as literal matcher keys and never checked against the
  recorded body at all. A path that matches nothing (a typo'd field name, or `[*]` over a *dict*
  rather than a list — verification only ever looks up per-list-index paths collapsed to `[*]`, not
  per-dict-key ones) silently installs a rule nothing will ever consult. This is unchanged, existing
  behaviour, not something this section changes.
- `pact_secret` **resolves every path against the actual recorded body** before writing anything: a
  wildcard expands to every concrete leaf actually present (list index *or* dict key), and a path
  matching zero leaves — including a field path against a body with no navigable structure at all,
  such as a plain-text or urlencoded-looking request body — raises instead of silently doing
  nothing. See the invariant below.

`$` means **the whole response body** — including a scalar or plain-text response. For
`pact_volatile` that installs a single `type` match on the whole value (rarely useful — two
same-shaped-but-different objects both "pass"). For `pact_secret` it replaces the entire response
body with `[REDACTED]`.

**There is no request-side equivalent.** `$request` on its own names no field and raises, exactly
like a bare `$query` — only `$request.field`/`$request[0]`-style paths are valid, and even those
still need something navigable to reach into. This means **a raw urlencoded or plain-text request
body cannot be redacted by `pact_secret` at all — not one field, and not the whole thing** (there is
no whole-request-body fallback to reach for): a field path against it resolves zero leaves and
raises, per the invariant below. If your suite writes an OAuth-style body as a literal `body:`
string, switch that field to [`form:`](#testshttpform-optional) instead — a form body records as a
dict (`HttpTestFormBody` builds `{"grant_type": ..., "refresh_token": ...}`, never a raw string), so
`$request.refresh_token` redacts it correctly:

```yaml
  - name: refresh token via form
    method: POST
    endpoint: /auth/refresh
    form:
      grant_type: refresh_token
      refresh_token: "{{ storedResult.refreshToken }}"
    status: 200
    pact: contracts/auth.json
    pact_secret:
      - "$request.refresh_token"
```

Each entry targets one of three places, by prefix:

| Prefix | Target |
|--------|--------|
| *(none)* — `$.field`, `$[0]`, `$[*]`, `$` | The response body — `$` alone means the whole thing |
| `$request.field`, `$request[0]` | The request body, field-level only — a bare `$request` raises |
| `$query.field` | One query parameter — every one of its values, if the parameter repeats |

A request body value:

```yaml
  - name: refresh token
    method: POST
    endpoint: /auth/refresh
    json:
      refresh_token: "{{ storedResult.refreshToken }}"
    status: 200
    pact: contracts/auth.json
    pact_secret:
      - "$request.refresh_token"
```

The recorded request's `body.refresh_token` is `"[REDACTED]"`; the real value of
`storedResult.refreshToken` at record time does not appear anywhere in the file.

A response value, verified on top of being redacted — this works for **any value type**, not just
strings: an integer, a boolean, `null`, a whole nested object, or a whole array:

```yaml
  - name: get session
    method: GET
    endpoint: /session
    status: 200
    pact: contracts/session.json
    pact_secret:
      - "$.token"
      - "$.expires_in"
```

A query parameter, redacted the same way as a request body value:

```yaml
  - name: refresh via query
    method: GET
    endpoint: "/auth/refresh?access_token={{ storedResult.accessToken }}"
    status: 200
    pact: contracts/auth.json
    pact_secret:
      - "$query.access_token"
```

#### The pact_secret invariant

For every `pact_secret` path, **either its value is absent from the written contract, or recording
fails with an error — there is no third outcome.** In particular:

- A path matching zero leaves raises, naming the path and the **shape** of the body it was matched
  against — the available keys, or a list's length — never the body's actual values, so one
  misspelled path can't itself dump every sibling secret to the terminal or CI logs. This includes a
  genuinely-optional field that just isn't present on this particular response — there is no
  opt-out; if a field is sometimes absent, either always populate it in the fixture data the suite
  records against, or don't declare it secret on the interactions where it's missing.
- An unrecognised target raises rather than silently doing nothing: a misspelled prefix
  (`$requst.refresh_token`), a dangling prefix with nothing after it (`$.`, `$request.`), a bare
  `$request`/`$query` naming no field, or a well-formed `$request`/`$query` entry written under
  `pact_volatile` instead (that redaction belongs to `pact_secret`) all fail loudly, naming the bad
  path — a silently-ignored entry here would look, to the suite's author, exactly like the secret
  had been protected when it had not.
- A key that literally contains a dot (`{"a.b": "..."}`) can't be addressed at all in this path
  grammar — `$.a.b` always means nested keys `a` then `b`, never the single key `"a.b"` — so a
  `pact_secret` path aimed at one always raises (there is no key `a` to find). This is a real
  limitation of the path language, not a silent gap: the same "zero leaves" rule catches it, so the
  value is never quietly left un-redacted.
- This validation runs **per test, at record time** — after that test's own status/response
  assertions pass, before its interaction is written. It does not run once for the whole suite at
  load time: if an earlier test in the same suite already recorded successfully, a later test's bad
  `pact_secret` path does not retroactively undo that earlier write. Only the failing test's own
  interaction is affected.

### `tests::dbQuery`

Execute a database query and check the result.

#### `tests::dbQuery:target` (required)

The target database. Can be either import specification or the database connection configuration.

```yaml
target:
  import: my_project.connectors:db
```

```yaml
target:
  host: localhost              # optional, defaults to 'localhost'
  port: 3306                   # optional, defaults to 3306
  user: root                   # optional, defaults to 'root'
  password: secret-password    # optional, defaults to ''
  database: my_test_db         # optional, defaults to ''
  charset: utf8mb4             # optional, defaults to 'utf8mb4'
```

#### `tests::dbQuery:queries` (required)

A list of SQL queries to be executed. Each query can be a string or a dictionary with the following properties:

- `query` (required)

  The SQL query to be executed. This is a required property. Can contain `%s` placeholders for parameters specified in the
  `args` property.

- `args` (optional)

  Optional arguments to be passed to the query. This is expected to be a list of params, which will be substitued into the query
  in place of `%s` placeholders. The values are automatically escaped to prevent SQL injection.

#### `tests::dbQuery:responses` (optional)

If specified, describes the expected responses for each query in the `queries` list. The responses are compared against the actual
results of the queries. If the actual results do not match the expected responses, the test will fail.

```yaml
target:
  import: my_project.connectors:db
queries:
  - query: "SELECT `id`, `username` FROM `users` WHERE `id` = %s"
    args: [ 1 ]
  - query: "SELECT `id`, `name`, `price` FROM `products` WHERE `price` > %s"
    args: [ 100 ]
responses:
  - - id: 1
      username: "testuser"
  - - id: 5142
      name: "Expensive Product"
      price: 150.0
    - id: 8613
      name: "Another Expensive Product"
      price: 200.0
```

### `tests::sleep`

Waits for a specified amount of seconds. Always succeeds.

#### `tests::sleep:sleep` (required)

The amount of seconds to wait. Can be a floating point number to specify sub-second precision.

### `tests::evaluate`

Evaluates a Jinja2 template and compare it with desired result (which also can be template).

#### `tests::evaluate:template` (required)

The Jinja2 template to be evaluated.

#### `tests::evaluate:result` (required)

The desired result of the template evaluation. If the actual result does not match this value, the test will fail.

```yaml
template: |-
  {% set total = 0 %}
  {% for i in range(1, 6) %}
      {% set total = total + i %}
  {% endfor %}
  {{ total }}
result: 15
```

### `tests::wait_for_success`

Retries executing a specified test case until it succeeds or the maximum number of attempts is reached.

#### `tests::wait_for_success:wait_for` (required)

The test case to be executed repeatedly until it succeeds. It supports the same test types as on suite-level.

#### `tests::wait_for_success:max_attempts` (optional, default: no limit)

The maximum number of attempts to execute the test case. If the test case does not succeed within this number of attempts,
the test will fail.

#### `tests::wait_for_success:delay_seconds` (optional, default: 1)

The amount of seconds to wait between individual attempts.

```yaml
wait_for:
  name: Check if service is up
  method: GET
  endpoint: /health
  status: 200
max_attempts: 5
delay_seconds: 2
```

### Custom test types

You can programatically define your own test type in a Python code and register them within the `pytest-resttest` framework.

```python
from pytest_resttest import Suite, BaseTest
from contextlib import AsyncExitStack
from typing import Any


class MyCustomTest(BaseTest):
    # The test type is actually a Pydantic model, so it can define properties that will be parsed from the YAML test suite.
    # These arguments are validated for correct structure and types and are then available when executing the test.
    argument: str

    async def __call__(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> None:
        # Execute the test. Any exception raised is considered a test failure, no exception raised is considered a success.
        assert self.argument == "test"


# Register the custom test type with the `pytest-resttest` framework. Since now, the test type will be available in the suites.
Suite.register_test_type(MyCustomTest)
```

**Note:** Test type matching is done by trying to validate the test case against all the test type models, in the order they
were defined.

## Recording Pact contracts

Hand-writing Pact contracts for an API of any size is impractical. Recording produces them from a
suite that already exercises the provider: annotate the tests you want under contract with
[`pact`](#testshttppact-optional), run once with `--pact-record`, review the diff, and commit it.

Because the annotation attaches to tests that already exist, the state that produced the response is
the state that verifies it — no provider-state endpoint is required, and responses containing real
ids and real relationships are covered without authoring a single new request.

```bash
pytest --pact-record          # record every annotated test in the run
pytest                        # verify against what was recorded
```

**Recording rewrites the files it would otherwise verify**, so the recording run itself asserts
nothing about the contract. The safety of the whole scheme rests on the resulting diff being
reviewed. Two rules enforce that:

- Recording happens **only** with `--pact-record`. A missing contract is never created silently, so a
  deleted or mistyped path cannot quietly be re-baselined from current behaviour.
- Recording is **refused when the `CI` environment variable is set**, aborting the session before any
  test runs. A pipeline therefore cannot approve its own contract change.

#### How values are recorded

Each leaf of the response body is recorded either as an exact value or with a matcher. The first rule
that applies wins:

1. The path is listed in [`pact_volatile`](#testshttppact_volatile-optional), or is a
   response-targeting entry in [`pact_secret`](#testshttppact_secret-optional) → `type` matcher (a
   `pact_secret` value is also redacted before it's written; see `pact_secret` below).
2. [`pact_probe`](#testshttppact_probe-optional-default-false) is on and the value differed between
   the two probe requests → `type` matcher.
3. The key is `id` or ends in `_id` **and** its value is an integer → `type` matcher.
4. The value is an ISO-8601 date or date-time string → `regex` matcher.
5. Otherwise → recorded as an **exact value**.

Exact values are the default deliberately. For metadata endpoints the values *are* the contract: a
`type` matcher on a field like `"display": "badge"` would assert nothing more than "it is still a
string". Rules 3 and 4 are heuristics and can be wrong in both directions — `pact_volatile` overrides
them, and the probe replaces guessing with observation.

#### What's recorded on the request side

Alongside the response, a recorded interaction captures the request as it was actually sent:

```json
{
  "method": "GET",
  "path": "/products/1",
  "query": { "q": ["widget"], "tag": ["a", "b"] },
  "body": { "item": "widget", "quantity": 2 }
}
```

- `query` groups parameters by name into an array of values, so a repeated parameter
  (`?tag=a&tag=b`) is recorded as `"tag": ["a", "b"]` rather than only the last one.
- `body` is the request body, decoded the same way a JSON response body is: `application/json`
  content is recorded as the decoded object, other bodies (plain text, form fields) as sent.
- A file upload's `files` payload is deliberately **not** recorded — it's a file handle, not
  contract data.

[`pact_volatile`](#testshttppact_volatile-optional) and the matcher heuristics above apply only to
the **response** body — the query and the request body carry no matching rules of their own, and
verification never reads either back; it reissues the request from the suite's own live state. By
default both are recorded verbatim; [`pact_secret`](#testshttppact_secret-optional) redacts a
specific query parameter or request body value that must not be committed.

#### Contract file layout

One file per suite; all of that suite's annotated interactions accumulate in it, keyed by test name.
Files are written with sorted keys and a trailing newline so review diffs stay legible, and are
recorded in Pact specification v3 format — meaning a recorded file can also be verified by the
`pact_contracts` test type, which consumes externally-authored contracts.

```
tests/test_products.yaml
  └── tests/contracts/products.json
```

#### Limitations

- **No redaction unless you ask for it, anywhere.** The response, the request body, and the query
  are all recorded verbatim by default; only a field you name in
  [`pact_secret`](#testshttppact_secret-optional) is replaced with a placeholder. A suite that
  records a login, token refresh, or similar endpoint **will commit that response, request body, or
  query — credentials included — unless every sensitive field is individually declared secret.**
  Record only against synthetic test data regardless; `pact_secret` keeps a named field out of the
  file, it doesn't make recording against real data safe in general.
- **The probe is opt-in**, so volatility is guessed by default. The failure message above makes that
  self-diagnosing, but does not eliminate it.
- **The probe assumes the provider is stable between two calls.** A value that changes on a schedule
  rather than per request can still be recorded as exact; `pact_volatile` is the remedy.
- **Recorded request query and body are illustrative.** They are captured after templating, so they
  contain concrete values from that run. This does not affect verification, which reissues the
  request from the suite's own live state, but a recorded request is not replayable standalone.
- **`pact_secret`'s response matcher (`{"match": "redacted"}`) is this project's own extension, not
  part of the Pact specification.** Verifying it with `pact:` or `pact_contracts` (either way runs
  through the same matching engine) works correctly — an unrecognised `match` value always passes
  unconditionally there, whether it's this or any other not-yet-implemented real Pact matcher kind —
  but a contract containing it is not portable to an external, non-pytest-resttest Pact verifier
  (a real Pact broker, `pact-js`, `pact-jvm`, ...), which would not know what `"redacted"` means.

## Request Tracing (X-Grid)

pytest-resttest automatically injects an `X-Grid` header into every HTTP request. This header contains a unique human-readable identifier for the test, making it easy to correlate requests in server logs with the specific test that sent them.

### Header format

```
X-Grid: {suite_name}/{test_index}/{test_name}
```

For example:

- `test_users/0/create_user` — first test in the `test_users` suite
- `test_orders/3/place_order` — fourth test in the `test_orders` suite

### WaitForSuccess retries

When a test is wrapped in `wait_for_success`, each retry appends the 1-indexed attempt number:

```
X-Grid: {suite_name}/{test_index}/{test_name}/{attempt}
```

For example: `test_users/3/wait_for_health/2` — second attempt of the `wait_for_health` test.

### Pytest output

The X-Grid identifier is included in the pytest test report:

- Always shown for failing tests.
- Shown for passing tests when running with `-v` (verbose).

### Overriding

If you need a custom `X-Grid` value, specify it as a dict header in your test case. Dict headers take precedence over the auto-injected value:

```yaml
headers:
  x-grid: my-custom-identifier
```

## Jinja2 in the test suites

Nearly all test arguments can be templated using [Jinja2](https://pypi.org/project/Jinja2/) syntax. This allows to dynamically
generate values based on the test context, which can be useful for parameterizing tests or generating dynamic data.

The template can render lists, objects, strings, numbers etc. It utilizes Jinja2's
[Native Python Types](https://jinja.palletsprojects.com/en/stable/nativetypes/) support, with slight modifications to work
seamlessly without needing to convert the values from strings.

For example template
```{{ ["Hello", "world", 42, 3.14, True, None, {"key": "value"} ] }}``` will simply render as
```["Hello", "world", 42, 3.14, True, None, {"key": "value"} ]```, which is then compared against the actual response value.

On top of standard Jinja2 [filters](https://jinja.palletsprojects.com/en/stable/templates/#list-of-builtin-filters),
[tests](https://jinja.palletsprojects.com/en/stable/templates/#list-of-builtin-tests) and
[global functions](https://jinja.palletsprojects.com/en/stable/templates/#list-of-global-functions), the following
extensions are available:

### Filters

- `datetime`

  Converts a string to a Python's datetime object. The string is expected to be in ISO 8601 format (e.g. `2023-10-01T12:00:00Z`).

- `date`

  Converts a string to a Python's date object. The string is expected to be in ISO 8601 format (e.g. `2023-10-01`).

- `time`

  Converts a string to a Python's time object. The string is expected to be in ISO 8601 format (e.g. `12:00:00`).

- `timedelta`

  Converts a string to a Python's timedelta object. The string is expected to be in ISO 8601 format (e.g. `P1DT2H3M4S`).

- `isoformat`

  Converts a Python's datetime, date or time object to a string in ISO 8601 format.

- `regex_match`

  Returns `true` if the string matches the regular expression, `false` otherwise.

- `regex_search`

  Returns `true` if the regex pattern is found anywhere in the string, `false` otherwise.

- `store`

  Returns the value as is, but also stores it in the test suite's `storedResult` under the specified key. The stored value can
  then be used in other tests in the same suite. The key is specified as an argument to the filter, e.g.
  `{{ "value" | store("my_key") }}`. That value will then be available in the test suite's `storedResult` as
  `{{ storedResult.my_key }}`.

- `unsorted`

  Converts a list to unsorted list, meaning that when matching it against other list, the order of items
  does not matter. This is useful for comparing lists where the order of items is not important or is not deterministic.

- `partial_list`

  Converts a list to a partial list, meaning that when matching it against other list, the order of items does not matter
  and the actual list can contain additional items not present in the expected list. This is useful for matching only certain
  items in a list, while ignoring the rest.

- `url`

  Converts a string to an URL by utilizing the `urllib.parse.urlsplit` function.

- `qs`

  Parses a query string into a dictionary. The query string is expected to be in the format of `key1=value&key2=value`.
  The result after applying this filter is a dictionary, where each key is a query parameter and the value is the corresponding
  value: `{'key1': 'value1', 'key2': 'value2'}`.

  If the filter input is dictionary, it will serialize the dictionary into a query string.

- `qsl`

  Parses a query string into a list of tuples. The query string is expected to be in the format of `key1=value&key2=value`. The
  result after applying this filter is a list of tuples, where each tuple contains the key and value of the query parameter:
  `[('key1', 'value1'), ('key2', 'value2')]`.

  If the filter input is a list of tuples, it will serialize the list into a query string.

### Globals

- `datetime` - Python's `datetime` class.
- `date` - Python's `date` class.
- `time` - Python's `time` class.
- `timedelta` - Python's `timedelta` class.
- `timezone` - Python's `timezone` class.
- `ZoneInfo` - Python's `ZoneInfo` class.
- `now()` - Returns the current datetime (as Python's datetime) in UTC timezone.
- `store(value: str, key: str)` - Same as `store` filter, but as a global function. It can be used to store values in the test
  suite's `storedResult` dictionary.

  Usage: `{{ store("value", "my_key") }}`. The stored value is returned.
- `string` - Python's `string` module.
- `random(alphabet: str[], length: int=1)` - Returns string consisting of randomly selected items from specified sequence.
  Usage: `{{ random(['a', 'b', 'c'], 5) }}`. This will return a random sequence consisting of 5 characters, each
  randomly selected from the list `['a', 'b', 'c']`. The result is a string of length 5, e.g. `abacb`.
- `assert_that` - `assert_that` function from the `assertpy` library.
- `env` - A mapping of environment variables. You can access any environment variable using `env.VARIABLE_NAME`. Useful when
  calling other targets that are specified in main application configuration.

### Tests

- `datetime` - Returns `true` if the value is a Python's datetime object, `false` otherwise.
- `date` - Returns `true` if the value is a Python's date object, `false` otherwise.
- `time` - Returns `true` if the value is a Python's time object, `false` otherwise.
- `timedelta` - Returns `true` if the value is a Python's timedelta object, `false` otherwise.
- `in_last` - Returns `true` if the value is a Python's datetime object and it is within the last specified amount of time.
  Usage: `{{ value | in_last(seconds=60) }}`. This will return `true` if the value is a datetime object and it is within the last
  60 seconds.
- `tzaware` - Returns `true` if the value is a Python's datetime object and it is timezone aware, `false` otherwise.
- `array` - Returns `true` if the value is a list, tuple or other iterable. `false` otherwise.

  **Note**: This is very similar to the built-in Jinja2 `iterable` test, but it does not consider strings or bytes as iterable.
- `regex_match` - Returns `true` if the value matches the regular expression, `false` otherwise.
  Usage: `{{ value is regex_match("pattern") }}`. The pattern is a string containing the regular expression to match against.

  This is similar to the `regex_match` filter.
- `regex_search` - Returns `true` if the value contains the regular expression, `false` otherwise.
  Usage: `{{ value is regex_search("pattern") }}`. The pattern is a string containing the regular expression to search for.

  This is similar to the `regex_search` filter.

### Jinja2 in responses

You can use Jinja2 templating in the expected response body of the test case, status code, response headers, response cookies and
generally any response-related field.

Based on test type and the specific field, the following variables are available in the template:

- `cookies` - the response cookies of the HTTP test execution. Available only in the `response_cookies` field.
- `fixtures` - contains mapping of fixture name to the results of executing fixtures.
- `headers` - the response headers of the HTTP test execution. Available only in the `response_headers` field.
- `request` - the request arguments of the HTTP request performed by the test. Available only in the response fields.
- `response` - the whole response object of the HTTP test execution.
- `storedResult` - a dictionary containing the values previously stored using `store` function or filter. Shared across all the
  tests in single suite, not shared across different suites.
- `suite` - current test suite being executed
- `test` - current test case being executed
- `value` - actual value of currently examined field. Only for fields that are being evaluated against response of the test
  execution.
- `values` - the response body of the HTTP test execution. Available only in the `response` field.

The semantics of test evaluation is as follows:

- If the template evaluates as a bool, `True` means the test passes, `False` means the test fails.
- If the template evaluates to anything else than bool, that evaluated value is then compared against the actual value of the
  examined field.

### Jinja2 example:

```yaml
name: Test suite demonstrating Jinja2 templating
defaults:
  target: http://localhost:8000/
tests:
  - name: Create an user
    method: POST
    endpoint: /users
    json:
      username: "{{ random(string.letters + string.digits, 5) | store('userName') }}"
    status: 201
    response:
      id: "{{ value is integer | store('userId') }}"
      username: "{{ storedResult.userName }}"
      created: "{{ value | datetime | store('userCreated') is in_last(seconds=5) }}"
  - name: Get the user
    method: GET
    endpoint: "/users/{{ storedResult.userId }}"
    status: 200
    response:
      id: "{{ storedResult.userId }}"
      username: "{{ storedResult.userName }}"
      created: "{{ value | datetime == storedResult.userCreated }}"
```
