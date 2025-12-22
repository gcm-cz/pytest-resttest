import importlib
from collections.abc import Mapping
from contextlib import AsyncExitStack
from typing import Any, ClassVar

from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncBaseTransport, AsyncClient, AsyncHTTPTransport, Response
from pydantic import Field
from termcolor import colored

from pytest_resttest.compare.complex_compare import complex_compare_v2
from pytest_resttest.compare.partial import PartialList, Unsorted
from pytest_resttest.compare.repr import boxed
from pytest_resttest.jinja.evaluate import evaluate_jinja, evaluate_jinja_recursive
from pytest_resttest.lib.format_struct import format_struct
from pytest_resttest.models.exceptions import RestAssertionError, TestConfigError, JinjaEvaluateError, TestMalformed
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

        errors: list[TestConfigError] = []

        if isinstance(headers, str):
            try:
                headers = evaluate_jinja(headers, context) if evaluate_templates else headers
            except Exception as exc:
                errors.append(JinjaEvaluateError(
                    loc=["headers"],
                    msg=str(exc),
                    input=headers,
                ))

        if isinstance(headers, dict):
            for key, value in headers.items():
                if isinstance(value, str):
                    try:
                        out.append(
                            (
                                key.lower(),
                                evaluate_jinja(value, context) if evaluate_templates and isinstance(value, str) else str(value),
                            )
                        )
                    except Exception as exc:
                        errors.append(JinjaEvaluateError(
                            loc=["headers", key],
                            msg=str(exc),
                            input=value,
                        ))
                elif isinstance(value, list):
                    for idx, item in enumerate(value):
                        try:
                            out.append(
                                (
                                    key.lower(),
                                    evaluate_jinja(item, context) if evaluate_templates and isinstance(item, str) else str(item),
                                )
                            )
                        except Exception as exc:
                            errors.append(JinjaEvaluateError(
                                loc=["headers", key, idx],
                                msg=str(exc),
                                input=item
                            ))
                else:
                    out.append((key, str(value)))

        elif isinstance(headers, list):
            for idx, header in enumerate(headers):
                name, value = header
                try:
                    out.append(
                        (
                            name.lower(),
                            evaluate_jinja(value, context) if evaluate_templates and isinstance(value, str) else str(value),
                        )
                    )
                except Exception as exc:
                    errors.append(JinjaEvaluateError(
                        loc=["headers", idx, 1],
                        msg=str(exc),
                        input=value
                    ))

        else:
            errors.append(TestConfigError(
                loc=["headers"],
                type="type_error",
                msg="Headers must be mapping or list.",
                input=headers
            ))

        if errors:
            raise TestMalformed(errors)

        return out

    @staticmethod
    def _process_query(query: Query, context: dict[str, Any], evaluate_templates: bool = True) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []

        errors: list[TestConfigError] = []

        if isinstance(query, str):
            try:
                query = evaluate_jinja(query, context) if evaluate_templates else query
            except Exception as exc:
                errors.append(JinjaEvaluateError(
                    loc=["query"],
                    msg=str(exc),
                    input=query
                ))

        if isinstance(query, dict):
            for key, value in query.items():
                if isinstance(value, str):
                    try:
                        out.append(
                            (
                                key,
                                evaluate_jinja(value, context) if evaluate_templates and isinstance(value, str) else str(value),
                            )
                        )
                    except Exception as exc:
                        errors.append(JinjaEvaluateError(
                            loc=["query", key],
                            msg=str(exc),
                            input=value
                        ))
                elif isinstance(value, list):
                    for idx, item in enumerate(value):
                        try:
                            out.append(
                                (
                                    key,
                                    evaluate_jinja(item, context) if evaluate_templates and isinstance(item, str) else str(item),
                                )
                            )
                        except Exception as exc:
                            errors.append(JinjaEvaluateError(
                                loc=["query", key, idx],
                                msg=str(exc),
                                input=item
                            ))
                else:
                    out.append((key, str(value)))

        elif isinstance(query, list):
            for idx, kv_item in enumerate(query):
                name, value = kv_item
                try:
                    out.append(
                        (
                            name,
                            evaluate_jinja(value, context) if evaluate_templates and isinstance(value, str) else str(value),
                        )
                    )
                except Exception as exc:
                    errors.append(JinjaEvaluateError(
                        loc=["query", idx, 1],
                        msg=str(exc),
                        input=value
                    ))

        else:
            errors.append(TestConfigError(
                loc=["query"],
                type="type_error",
                msg="Query must be mapping or list.",
                input=query
            ))

        if errors:
            raise TestMalformed(errors)

        return out

    @staticmethod
    def _process_cookies(
        cookies: Cookies | Mapping[str, str | list[str]],
        context: dict[str, Any],
        evaluate_templates: bool = True,
    ) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []

        errors: list[TestConfigError] = []

        if isinstance(cookies, str):
            try:
                cookies = evaluate_jinja(cookies, context) if evaluate_templates else cookies
            except Exception as exc:
                errors.append(JinjaEvaluateError(
                    loc=["cookies"],
                    msg=str(exc),
                    input=cookies
                ))

        if isinstance(cookies, Mapping):
            for key, value in cookies.items():
                if isinstance(value, str):
                    try:
                        out.append(
                            (
                                key,
                                evaluate_jinja(value, context) if evaluate_templates and isinstance(value, str) else str(value),
                            )
                        )
                    except Exception as exc:
                        errors.append(JinjaEvaluateError(
                            loc=["cookies", key],
                            msg=str(exc),
                            input=value
                        ))
                elif isinstance(value, list):
                    for idx, item in enumerate(value):
                        try:
                            out.append(
                                (
                                    key,
                                    evaluate_jinja(item, context) if evaluate_templates and isinstance(item, str) else str(item),
                                )
                            )
                        except Exception as exc:
                            errors.append(JinjaEvaluateError(
                                loc=["cookies", key, idx],
                                msg=str(exc),
                                input=item
                            ))
                else:
                    out.append((key, str(value)))

        elif isinstance(cookies, list):
            for idx, cookie in enumerate(cookies):
                name, value = cookie
                try:
                    out.append(
                        (
                            name,
                            evaluate_jinja(value, context) if evaluate_templates and isinstance(value, str) else str(value),
                        )
                    )
                except Exception as exc:
                    errors.append(JinjaEvaluateError(
                        loc=["cookies", idx, 1],
                        msg=str(exc),
                        input=value
                    ))

        else:
            errors.append(TestConfigError(
                loc=["cookies"],
                type="type_error",
                msg="Cookies must be mapping or list.",
                input=cookies
            ))

        return out

    def build_request_args(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> dict[str, Any]:
        """
        Build the HTTP request arguments from the test configuration. Note that this method does not fill request body,
        as there are subclasses for that.
        """
        # pylint: disable=unused-argument

        params: dict[str, Any] = {}

        errors: list[TestConfigError] = []

        try:
            params["method"] = evaluate_jinja(self.method, context) if isinstance(self.method, str) else str(self.method)
        except Exception as exc:
            errors.append(JinjaEvaluateError(
                loc=["method"],
                msg=str(exc),
                input=self.method
            ))

        try:
            params["url"] = evaluate_jinja(self.endpoint, context) if isinstance(self.endpoint, str) else str(self.endpoint)
        except Exception as exc:
            errors.append(JinjaEvaluateError(
                loc=["endpoint"],
                msg=str(exc),
                input=self.endpoint
            ))

        headers: list[tuple[str, str]] = []

        try:
            headers.extend(self._process_headers(suite.defaults.headers, context) if suite.defaults.headers else [])
        except TestMalformed as exc:
            errors.extend(exc.errors)

        try:
            headers.extend(self._process_headers(self.headers, context) if self.headers else [])
        except TestMalformed as exc:
            errors.extend(exc.errors)

        if headers:
            params["headers"] = headers

        try:
            query = self._process_query(self.query, context) if self.query else []
            if query:
                params["params"] = query
        except TestMalformed as exc:
            errors.extend(exc.errors)

        cookies: list[tuple[str, str]] = []

        try:
            cookies.extend(self._process_cookies(suite.defaults.cookies, context) if suite.defaults.cookies else [])
        except TestMalformed as exc:
            errors.extend(exc.errors)

        try:
            cookies.extend(self._process_cookies(self.cookies, context) if self.cookies else [])
        except TestMalformed as exc:
            errors.extend(exc.errors)

        if cookies:
            params["cookies"] = cookies

        if errors:
            raise TestMalformed(errors)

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
            raise TestMalformed([
                TestConfigError(
                    loc=["target"],
                    type="type_error",
                    msg=f"Unsupported target type: {type(target)}",
                    input=target
                )
            ])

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

        status_errors = complex_compare_v2(
            self.status,
            response.status_code,
            False,
            {
                **context,
                "response": response,
            },
        )

        if status_errors:
            if errors:
                errors.append("")

            errors.append(boxed(
                str(status_errors),
                header="Response status code does not match expected:",
                color="red",
                attrs=["bold"]
            ))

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

        body_errors = complex_compare_v2(
            self.response,
            response_data,
            self.partial,
            response_context,
        )

        if body_errors:
            if errors:
                errors.append("")

            errors.append(boxed(
                str(body_errors),
                header="Response body does not match expected:",
                color="red",
                attrs=["bold"],
            ))

            tail.extend(
                [
                    boxed(
                        "\n".join(format_struct(self.response)),
                        header=f"{colored('\u25a0', 'red', force_color=True)} Expected response (status={self.status}):" if self.status else "Expected response:",
                        color="white",
                    ),
                    "",
                    boxed(
                        "\n".join(format_struct(response_data)),
                        header=f"{colored('\u25a0', 'green', force_color=True)} Actual response (status={response.status_code})",
                        color="white",
                    ),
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

        header_errors = complex_compare_v2(
            PartialList(expected_headers),
            response_headers,
            True,
            headers_context,
        )

        if header_errors:
            if errors:
                errors.append("")

            errors.append(boxed(
                str(header_errors),
                header="Response headers do not match expected:",
                color="red",
                attrs=["bold"],
            ))

            tail.extend(
                [
                    boxed(
                        "\n".join(format_struct(expected_headers)),
                        header=f"{colored('\u25a0', 'red', force_color=True)} Expected headers:",
                        color="white"
                    ),
                    "",
                    boxed(
                        "\n".join(format_struct(response_headers)),
                        header=f"{colored('\u25a0', 'green', force_color=True)} Actual headers:",
                        color="white",
                    ),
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

        cookie_errors = complex_compare_v2(
            PartialList(expected_cookies) if self.partial else Unsorted(expected_cookies),
            response_cookies,
            True,
            cookies_context,
        )

        if cookie_errors:
            if errors:
                errors.append("")

            errors.append(boxed(
                str(cookie_errors),
                header="Response cookies do not match expected:",
                color="red",
                attrs=["bold"],
            ))

            tail.extend(
                [
                    boxed(
                        header=f"{colored('\u25a0', 'red', force_color=True)} Expected cookies:",
                        text="\n".join(format_struct(expected_cookies)),
                        color="white"
                    ),
                    "",
                    boxed(
                        header=f"{colored('\u25a0', 'green', force_color=True)} Actual cookies:",
                        text="\n".join(format_struct(response_cookies)),
                        color="white"
                    ),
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

        success: bool = True

        if self.status is not None:
            success &= self.evaluate_http_status(resp, context, errors, tail)

        if "response" in self.model_fields_set:
            success &= self.evaluate_response_data(resp, context, errors, tail)
        elif not success:
            # If we don't check the body, but something else failed, show the body for context
            tail.extend(
                [
                    boxed(
                        "\n".join(format_struct(resp.content)),
                        header=f"{colored('\u25a0', 'green', force_color=True)} Actual response (status={resp.status_code})",
                        color="white",
                    ),
                    "",
                ]
            )

        if self.response_headers:
            success &= self.evaluate_headers(resp, context, errors, tail)

        if self.response_cookies:
            success *= self.evaluate_cookies(resp, context, errors, tail)

        if errors and tail:
            errors.append("")
            errors.extend(tail)

        if not success:
            errors.extend(
                [
                    boxed(
                        "\n".join(format_struct(context["request"])),
                        "Request:",
                        color="white",
                    ),
                    "",
                ]
            )

            raise RestAssertionError("\n".join(["Test failed:", *errors]))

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

        errors: list[TestConfigError] = []

        try:
            params = super().build_request_args(suite, exit_stack, context)
        except TestMalformed as exc:
            errors.extend(exc.errors)
            params = {}

        if "body" in self.model_fields_set:
            try:
                params["content"] = evaluate_jinja(self.body, context) if isinstance(self.body, str) else self.body
            except Exception as exc:
                errors.append(JinjaEvaluateError(
                    loc=["body"],
                    msg=str(exc),
                    input=self.body,
                ))

        if errors:
            raise TestMalformed(errors)

        return params


class HttpTestJsonBody(HttpTestBase):
    """Represents a test, that is executed over HTTP with a JSON body."""

    # This needs to be explicitely assigned Field, to override the default json() serialization method from Pydantic v1.
    json: dict[str, Any] | list[Any] | str | int | float = Field()

    def build_request_args(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> dict[str, Any]:
        """
        Build the HTTP request arguments from the test configuration, including the body as JSON data.
        """

        errors: list[TestConfigError] = []

        try:
            params = super().build_request_args(suite, exit_stack, context)
        except TestMalformed as exc:
            errors.extend(exc.errors)
            params = {}

        try:
            params["json"] = (
                evaluate_jinja_recursive(self.json, context, ["json"])
                if isinstance(self.json, (str, dict, list))
                else self.json
            )
        except TestMalformed as exc:
            errors.extend(exc.errors)

        if errors:
            raise TestMalformed(errors)

        return params


class HttpTestFormBody(HttpTestBase):
    """Represents a test, that is executed over HTTP with a form body."""

    form: dict[str, Any]

    def build_request_args(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> dict[str, Any]:
        """
        Build the HTTP request arguments from the test configuration, including the body as form data.
        """

        errors: list[TestConfigError] = []

        try:
            params = super().build_request_args(suite, exit_stack, context)
        except TestMalformed as exc:
            errors.extend(exc.errors)
            params = {}

        try:
            params["data"] = (
                evaluate_jinja_recursive(self.form, context, ["form"])
                if isinstance(self.form, dict)
                else self.form
            )
        except TestMalformed as exc:
            errors.extend(exc.errors)

        if errors:
            raise TestMalformed(errors)

        return params


Suite.register_test_type(HttpTestPlainBody)
Suite.register_test_type(HttpTestJsonBody)
Suite.register_test_type(HttpTestFormBody)


__all__ = ["HttpTestBase", "HttpTestFormBody", "HttpTestJsonBody", "HttpTestPlainBody"]
