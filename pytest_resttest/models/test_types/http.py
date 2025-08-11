import importlib
from collections.abc import Mapping
from contextlib import AsyncExitStack
from typing import Any, ClassVar

from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncBaseTransport, AsyncClient, AsyncHTTPTransport, Response
from pydantic import Field

from pytest_resttest.compare.complex_compare import complex_compare
from pytest_resttest.compare.partial import PartialList, Unsorted
from pytest_resttest.jinja.evaluate import evaluate_jinja, evaluate_jinja_recursive
from pytest_resttest.lib.format_struct import format_struct
from pytest_resttest.lib.indent import indent
from pytest_resttest.models.exceptions import RestAssertionError
from pytest_resttest.models.http_types import ASGITarget, Cookies, Headers, HttpTarget, Query
from pytest_resttest.models.suite import Suite
from pytest_resttest.models.test_types.base import BaseTest


class HttpTestBase(BaseTest):
    """Represents a test, that is executed over HTTP."""

    target: HttpTarget | None = None
    endpoint: str
    method: str
    headers: Headers | None = None
    cookies: Cookies | None = None
    query: Query | None = None

    status: int | str | None = None
    response: Any | None = None
    response_headers: Headers | None = None
    response_cookies: Cookies | None = None
    partial: bool = True

    _client_pool: ClassVar[dict[str, AsyncClient]] = {}

    @staticmethod
    def _process_headers(headers: Headers, context: dict[str, Any], evaluate_templates: bool = True) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []

        if isinstance(headers, str):
            headers = evaluate_jinja(headers, context) if evaluate_templates else headers

        if isinstance(headers, dict):
            for key, value in headers.items():
                if isinstance(value, str):
                    out.append(
                        (
                            key,
                            evaluate_jinja(value, context) if evaluate_templates and isinstance(value, str) else str(value),
                        )
                    )
                elif isinstance(value, list):
                    for item in value:
                        out.append(
                            (
                                key,
                                evaluate_jinja(item, context) if evaluate_templates and isinstance(item, str) else str(item),
                            )
                        )
                else:
                    out.append((key, str(value)))

        elif isinstance(headers, list):
            for header in headers:
                if isinstance(header, tuple) and len(header) == 2:
                    name, value = header
                    out.append(
                        (
                            name,
                            evaluate_jinja(value, context) if evaluate_templates and isinstance(value, str) else str(value),
                        )
                    )
                else:
                    raise ValueError(f"Invalid header format: {header}")

        return out

    @staticmethod
    def _process_query(query: Query, context: dict[str, Any], evaluate_templates: bool = True) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []

        if isinstance(query, str):
            query = evaluate_jinja(query, context) if evaluate_templates else query

        if isinstance(query, dict):
            for key, value in query.items():
                if isinstance(value, str):
                    out.append(
                        (
                            key,
                            evaluate_jinja(value, context) if evaluate_templates and isinstance(value, str) else str(value),
                        )
                    )
                elif isinstance(value, list):
                    for item in value:
                        out.append(
                            (
                                key,
                                evaluate_jinja(item, context) if evaluate_templates and isinstance(item, str) else str(item),
                            )
                        )
                else:
                    out.append((key, str(value)))

        elif isinstance(query, list):
            for kv_item in query:
                if isinstance(kv_item, tuple) and len(kv_item) == 2:
                    name, value = kv_item
                    out.append(
                        (
                            name,
                            evaluate_jinja(value, context) if evaluate_templates and isinstance(value, str) else str(value),
                        )
                    )
                else:
                    raise ValueError(f"Invalid query format: {kv_item}")

        return out

    @staticmethod
    def _process_cookies(
        cookies: Cookies | Mapping[str, str | list[str]],
        context: dict[str, Any],
        evaluate_templates: bool = True,
    ) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []

        if isinstance(cookies, str):
            cookies = evaluate_jinja(cookies, context) if evaluate_templates else cookies

        if isinstance(cookies, Mapping):
            for key, value in cookies.items():
                if isinstance(value, str):
                    out.append(
                        (
                            key,
                            evaluate_jinja(value, context) if evaluate_templates and isinstance(value, str) else str(value),
                        )
                    )
                elif isinstance(value, list):
                    for item in value:
                        out.append(
                            (
                                key,
                                evaluate_jinja(item, context) if evaluate_templates and isinstance(item, str) else str(item),
                            )
                        )
                else:
                    out.append((key, str(value)))

        elif isinstance(cookies, list):
            for cookie in cookies:
                if isinstance(cookie, tuple) and len(cookie) == 2:
                    name, value = cookie
                    out.append(
                        (
                            name,
                            evaluate_jinja(value, context) if evaluate_templates and isinstance(value, str) else str(value),
                        )
                    )
                else:
                    raise ValueError(f"Invalid cookie format: {cookie}")

        return out

    def build_request_args(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> dict[str, Any]:
        """
        Build the HTTP request arguments from the test configuration. Note that this method does not fill request body,
        as there are subclasses for that.
        """
        # pylint: disable=unused-argument

        params: dict[str, Any] = {
            "method": evaluate_jinja(self.method, context) if isinstance(self.method, str) else str(self.method),
            "url": evaluate_jinja(self.endpoint, context) if isinstance(self.endpoint, str) else str(self.endpoint),
        }

        headers: list[tuple[str, str]] = [
            *(self._process_headers(suite.defaults.headers, context) if suite.defaults.headers else []),
            *(self._process_headers(self.headers, context) if self.headers else []),
        ]

        if headers:
            params["headers"] = headers

        query = self._process_query(self.query, context) if self.query else []
        if query:
            params["params"] = query

        cookies = [
            *(self._process_cookies(suite.defaults.cookies, context) if suite.defaults.cookies else []),
            *(self._process_cookies(self.cookies, context) if self.cookies else []),
        ]

        if cookies:
            params["cookies"] = cookies

        return params

    async def client(self, target: HttpTarget, stack: AsyncExitStack) -> AsyncClient:
        # pylint: disable=protected-access  # it's my class, wtf?

        """
        Get an HTTP client for the given target.
        """

        if isinstance(target, str):
            transport: AsyncBaseTransport = AsyncHTTPTransport()
            base_url: str = target
            cache_key: str = target

        elif isinstance(target, ASGITarget):
            module, symbol = target.app.rsplit(":", 1)
            imported_module = importlib.import_module(module)
            app = getattr(imported_module, symbol)
            cache_key = target.app

            transport = ASGITransport(app=app, raise_app_exceptions=False)
            base_url = "http://resttest"

            if self.__class__._client_pool.get(cache_key) is None:
                await stack.enter_async_context(LifespanManager(app))

        else:
            raise AttributeError(f"Unsupported target type: {type(target)}")

        if self.__class__._client_pool.get(cache_key) is None:

            def del_client_on_exit() -> None:
                self.__class__._client_pool.pop(cache_key, None)

            self.__class__._client_pool[cache_key] = await stack.enter_async_context(
                AsyncClient(
                    transport=transport,
                    base_url=base_url,
                )
            )
            stack.callback(del_client_on_exit)

        return self.__class__._client_pool.get(cache_key)

    def evaluate_http_status(self, response: Response, context: dict[str, Any], errors: list[str], tail: list[str]) -> bool:
        """
        Evaluate the HTTP response status code against the expected value defined in the test.
        """

        status_errors = complex_compare(
            self.status,
            response.status_code,
            False,
            {
                **context,
                "response": response,
            },
            "Response status code",
        )

        if status_errors:
            if errors:
                errors.append("")

            errors.extend(status_errors)

            if "response" not in self.model_fields_set:
                tail.extend(
                    [
                        f"Expected response status code: {self.status}",
                        f"Actual response status code: {response.status_code}",
                    ]
                )

            return False

        return True

    def evaluate_response_data(self, response: Response, context: dict[str, Any], errors: list[str], tail: list[str]) -> bool:
        """
        Evaluate the HTTP response body against the expected values defined in the test.
        """

        response_data: Any = response.content

        if response.headers.get("content-type", "").startswith("text/"):
            response_data = response.text

        if response.headers.get("content-type", "").startswith("application/json"):
            response_data = response.json()

        response_context = {
            **context,
            "response": response,
            "values": response_data,
        }

        body_errors = complex_compare(
            self.response,
            response_data,
            self.partial,
            response_context,
        )

        if body_errors:
            if errors:
                errors.append("")

            errors.append("Response body does not match expected:")
            errors.extend(indent(body_errors))

            tail.extend(
                [
                    f"Expected response (status={self.status}):" if self.status else "Expected response:",
                    "",
                    *format_struct(self.response),
                    "",
                    f"Actual response (status={response.status_code}):",
                    "",
                    *format_struct(response_data),
                    "",
                ]
            )

            return False

        return True

    def evaluate_headers(self, resp: Response, context: dict[str, Any], errors: list[str], tail: list[str]) -> bool:
        """Compare response headers with expected headers."""

        response_headers = self._process_headers(dict(resp.headers), context, evaluate_templates=False)

        headers_context = {
            **context,
            "response": resp,
            "headers": response_headers,
        }

        expected_headers = self._process_headers(self.response_headers, context, evaluate_templates=False)

        header_errors = complex_compare(
            PartialList(expected_headers) if self.partial else Unsorted(expected_headers),
            response_headers,
            True,
            headers_context,
        )

        if header_errors:
            if errors:
                errors.append("")

            errors.append("Response headers do not match expected:")
            errors.extend(indent(header_errors))

            tail.extend(
                [
                    "Expected headers:",
                    *format_struct(expected_headers),
                    "",
                    "Actual headers:",
                    *format_struct(response_headers),
                    "",
                ]
            )

            return False

        return True

    def evaluate_cookies(self, resp: Response, context: dict[str, Any], errors: list[str], tail: list[str]) -> bool:
        """Compare response cookies with expected cookies."""

        response_cookies = self._process_cookies(resp.cookies, context, evaluate_templates=False)

        cookies_context = {
            **context,
            "response": resp,
            "cookies": response_cookies,
        }

        expected_cookies = self._process_cookies(self.response_cookies, context, evaluate_templates=False)

        cookie_errors = complex_compare(
            PartialList(expected_cookies) if self.partial else Unsorted(expected_cookies),
            response_cookies,
            True,
            cookies_context,
        )

        if cookie_errors:
            if errors:
                errors.append("")

            errors.append("Response cookies do not match expected:")
            errors.extend(indent(cookie_errors))

            tail.extend(
                [
                    "Expected cookies:",
                    *format_struct(expected_cookies),
                    "Actual cookies:",
                    *format_struct(response_cookies),
                    "",
                ]
            )

            return False

        return True

    def evaluate_http_response(self, resp: Response, context: dict[str, Any]) -> None:
        """
        Evaluate the HTTP response against the expected values defined in the test.
        """

        errors: list[str] = []
        tail: list[str] = []

        if self.status is not None:
            self.evaluate_http_status(resp, context, errors, tail)

        if "response" in self.model_fields_set:
            self.evaluate_response_data(resp, context, errors, tail)

        if self.response_headers:
            self.evaluate_headers(resp, context, errors, tail)

        if self.response_cookies:
            self.evaluate_cookies(resp, context, errors, tail)

        if errors and tail:
            errors.append("")
            errors.extend(tail)

            errors.extend(
                [
                    "",
                    "Request:",
                    "",
                    *format_struct(context["request"]),
                    "",
                ]
            )

            raise RestAssertionError("\n".join(errors))

    async def __call__(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> None:
        """
        Execute the HTTP test.
        """

        session = await self.client(self.target if self.target else suite.defaults.target, exit_stack)
        request_args = self.build_request_args(suite, exit_stack, context)

        resp = await session.request(**request_args)
        try:
            self.evaluate_http_response(
                resp,
                {
                    **context,
                    "request": request_args,
                },
            )
        finally:
            session.cookies.clear()  # Clear cookies after the request to avoid side effects in other tests


class HttpTestPlainBody(HttpTestBase):
    """Represents a test, that is executed over HTTP with a plain body."""

    body: str | bytes | None = None

    def build_request_args(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> dict[str, Any]:
        """
        Build the HTTP request arguments from the test configuration, including the body as plaintext.
        """

        params = super().build_request_args(suite, exit_stack, context)

        if "body" in self.model_fields_set:
            params["content"] = evaluate_jinja(self.body, context) if isinstance(self.body, str) else self.body

        return params


class HttpTestJsonBody(HttpTestBase):
    """Represents a test, that is executed over HTTP with a JSON body."""

    # This needs to be explicitely assigned Field, to override the default json() serialization method from Pydantic v1.
    json: dict[str, Any] | list[Any] | str | int | float = Field()  # type: ignore[assignment]

    def build_request_args(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> dict[str, Any]:
        """
        Build the HTTP request arguments from the test configuration, including the body as JSON data.
        """

        params = super().build_request_args(suite, exit_stack, context)
        params["json"] = evaluate_jinja_recursive(self.json, context) if isinstance(self.json, (str, dict, list)) else self.json
        return params


class HttpTestFormBody(HttpTestBase):
    """Represents a test, that is executed over HTTP with a form body."""

    form: dict[str, Any]

    def build_request_args(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> dict[str, Any]:
        """
        Build the HTTP request arguments from the test configuration, including the body as form data.
        """

        params = super().build_request_args(suite, exit_stack, context)
        params["data"] = evaluate_jinja_recursive(self.form, context) if isinstance(self.form, dict) else self.form
        return params


Suite.register_test_type(HttpTestPlainBody)
Suite.register_test_type(HttpTestJsonBody)
Suite.register_test_type(HttpTestFormBody)


__all__ = ["HttpTestBase", "HttpTestFormBody", "HttpTestJsonBody", "HttpTestPlainBody"]
