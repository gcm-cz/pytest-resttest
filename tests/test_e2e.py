

import pytest
from fastapi import FastAPI, Query
from ruamel.yaml import YAML
from starlette.requests import Request
from starlette.responses import Response

from pytest_resttest.models import Suite
from pytest_resttest.models.test_types.base import BaseTest
from pytest_resttest.reporter.base import ReporterInterface

app = FastAPI()


@app.get("/status")
async def get_with_status(status: int = Query(default=200)) -> Response:
    return Response(status_code=status, content="Status code")


@app.post("/echo")
async def post_echo(request: Request) -> Response:
    return Response(
        status_code=200,
        content=await request.body(),
        headers={"Content-Type": request.headers.get("Content-Type", "text/plain")},
    )


@app.post("/echo-cookies")
async def post_echo_cookies(request: Request) -> Response:
    response = Response(
        status_code=200,
        content="Cookies received",
        headers={"Content-Type": "text/plain"},
    )

    for key, val in request.cookies.items():
        response.set_cookie(key, val)

    return response


class TestReporter(ReporterInterface):
    def report_start(self) -> None:
        pass

    def report_end(self) -> None:
        pass

    def report_suite_start(self, suite: Suite) -> None:
        pass

    def report_suite_end(self, suite: Suite) -> None:
        pass

    def report_test_start(self, suite: Suite, test: BaseTest) -> None:
        pass

    def report_test_skip(self, suite: Suite, test: BaseTest) -> None:
        pass

    def report_test_fail(self, suite: Suite, test: BaseTest, exc: Exception) -> None:
        raise exc

    def report_test_pass(self, suite: Suite, test: BaseTest) -> None:
        print(f"Test {test.name} passed.")

    def report_test_end(self, suite: Suite, test: BaseTest) -> None:
        pass


@pytest.mark.parametrize(
    "suite_yaml",
    [
        """
name: e2e test without templating
defaults:
  target:
    app: tests.test_e2e:app
tests:
- name: status 200
  endpoint: /status
  method: GET
  status: 200
- name: status with query argument
  endpoint: /status
  method: GET
  query:
    status: 404
  status: 404
- name: plain text body
  endpoint: /echo
  method: POST
  body: "Hello, World!"
  status: 200
  response: "Hello, World!"
- name: json body
  endpoint: /echo
  method: POST
  json:
    hello: world!
    id: 1234
  status: 200
  response:
    hello: world!
    id: 1234
""",
        """
name: e2e test with templating
defaults:
  target:
    app: tests.test_e2e:app
tests:
  - name: status 200
    endpoint: /status
    method: GET
    status: "{{ 200 }}"
  - name: status with query argument
    endpoint: /status
    method: GET
    query:
      status: '{{ 404 | store("statusCode") }}'
    status: "{{ storedResult.statusCode }}"
  - name: plain text body
    endpoint: /echo
    method: POST
    body: "{{ 'Hello, World!' | store('greeting') }}"
    status: 200
    response: "{{ storedResult.greeting }}"
  - name: json body
    endpoint: /echo
    method: POST
    json:
      hello: "{{ 'world!' | store('hello') }}"
      id: "{{ 1234 | store('id') }}"
    status: 200
    response:
      hello: "{{ storedResult.hello }}"
      id: "{{ storedResult.id }}"
  - name: cookies
    endpoint: /echo-cookies
    method: POST
    cookies:
      session: "{{ random(string.ascii_letters + string.digits, 10) | store('session') }}"
    status: 200
    response_cookies:
      session: "{{ storedResult.session }}"
  - name: sleep
    sleep: 0.1
""",
    ],
)
@pytest.mark.asyncio
async def test_e2e(suite_yaml: str):
    parsed_yaml = YAML(typ="safe").load(suite_yaml)
    suite = Suite.model_validate(parsed_yaml)
    await suite(TestReporter())
