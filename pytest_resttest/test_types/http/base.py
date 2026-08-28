import importlib
from collections.abc import Collection, Mapping, Set
from contextlib import AsyncExitStack
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any, ClassVar, cast, override
from urllib.parse import parse_qs, urlparse, urlunparse

import orjson
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncBaseTransport, AsyncClient, AsyncHTTPTransport, Response
from pydantic import Field
from termcolor import colored

from pytest_resttest.compare.complex_compare import complex_compare_v2
from pytest_resttest.compare.partial import PartialList, Unsorted
from pytest_resttest.compare.repr import boxed
from pytest_resttest.jinja.evaluate import evaluate_jinja
from pytest_resttest.lib import format_struct
from pytest_resttest.models.exceptions import JinjaEvaluateError, RestAssertionError, TestConfigError, TestMalformed
from pytest_resttest.models.http_types import ASGITarget, Cookies, FixtureTarget, Headers, HttpTarget, Loc, Query, ScalarType
from pytest_resttest.models.suite import Suite
from pytest_resttest.test_types.base import BaseTest


def _recordable_query(request_args: dict[str, Any]) -> dict[str, list[str]] | None:
    """
    The query as recorded: parameter names mapped to their (possibly repeated) values.

    ``request_args["params"]`` is httpx's flat ``list[tuple[str, str]]``, with one entry per value
    for a repeated key. Grouping it back by name recovers the shape Pact's own request format uses.
    """
    params: list[tuple[str, str]] | None = request_args.get("params")
    if not params:
        return None

    query: dict[str, list[str]] = {}
    for key, value in params:
        query.setdefault(key, []).append(value)
    return query


def _recordable_request_body(request_args: dict[str, Any]) -> Any | None:
    """
    The request body as recorded, or None when there is nothing JSON-serialisable to record.

    ``files`` is deliberately skipped: an upload's payload is a file handle, not contract data.
    """
    if (content := request_args.get("content")) is not None:
        if isinstance(content, bytes):
            try:
                return orjson.loads(content)
            except orjson.JSONDecodeError:
                return None
        return content
    return request_args.get("data")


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

    pact: str | None = None
    """Path to a Pact contract file, relative to the suite YAML file's directory."""

    pact_probe: bool = False
    """Issue an idempotent request twice while recording, to discover volatile leaves."""

    pact_volatile: list[str] = Field(default_factory=list)
    """JSONPaths to type-match regardless of what the probe or the heuristics conclude. Targets the
    response only -- pact_volatile always records the real value, so it never redacts."""

    pact_secret: list[str] = Field(default_factory=list)
    """Paths whose value is replaced with a placeholder and type-matched, instead of recorded.

    Targets the response ($.field), request body ($request.field), or query parameter
    ($query.field). Use this, not pact_volatile, for anything that must not be committed."""

    _client_pool: ClassVar[dict[str, AsyncClient]] = {}

    @override
    def required_fixtures(self, suite: Suite) -> Set[str]:
        fixtures = set(super().required_fixtures(suite))

        if self.target and isinstance(self.target, FixtureTarget):
            fixtures.add(self.target.fixture)

        elif suite.defaults.target and isinstance(suite.defaults.target, FixtureTarget):
            fixtures.add(suite.defaults.target.fixture)

        return fixtures

    @staticmethod
    async def _process_dict(
        in_dict: Mapping[str, ScalarType | Collection[ScalarType]],
        context: Mapping[str, Any],
        errors: list[TestConfigError],
        loc: Loc,
        *,
        evaluate_templates: bool = True,
        normalize_keys: bool = True,
    ) -> dict[str, str | list[str]]:
        """
        Processes a dictionary, evaluating Jinja2 templates in the values if specified.

        Args:
            in_dict: The input dictionary to process.
            context: The context for Jinja2 template evaluation.
            errors: A list to append any errors encountered during processing.
            loc: The location in the configuration for error reporting.
            evaluate_templates: Whether to evaluate Jinja2 templates in the values.
            normalize_keys: Whether to normalize keys to lowercase.

        Returns:
            A dictionary with processed key-value pairs.

        """

        out: dict[str, str | list[str] | None] = {}

        for key, value in in_dict.items():
            normalized_key = key.lower() if normalize_keys else key

            if isinstance(value, str):
                try:
                    out[normalized_key] = (
                        await evaluate_jinja(value, context) if evaluate_templates and isinstance(value, str) else str(value)
                    )
                except Exception as exc:  # noqa: BLE001
                    errors.append(
                        JinjaEvaluateError(
                            loc=[*loc, key],
                            msg=str(exc),
                            input=value,
                        )
                    )
            elif isinstance(value, list):
                out_list: list[str] = []

                for idx, item in enumerate(value):
                    try:
                        out_list.append(
                            await evaluate_jinja(item, context) if evaluate_templates and isinstance(item, str) else str(item)
                        )
                    except Exception as exc:  # noqa: BLE001
                        errors.append(JinjaEvaluateError(loc=[*loc, key, idx], msg=str(exc), input=item))

                out[normalized_key] = out_list

            elif value is None:
                out[normalized_key] = value

            else:
                out[normalized_key] = str(value)

        return out

    @staticmethod
    async def _process_list(
        in_list: Collection[tuple[str, ScalarType]],
        context: Mapping[str, Any],
        errors: list[TestConfigError],
        loc: Loc,
        *,
        evaluate_templates: bool = True,
    ) -> list[tuple[str, str]]:
        """
        Processes a list of key-value pairs, evaluating Jinja2 templates in the values if specified.

        Args:
            in_list: A collection of tuples containing key-value pairs.
            context: The context for Jinja2 template evaluation.
            errors: A list to append any errors encountered during processing.
            loc: The location in the configuration for error reporting.
            evaluate_templates: Whether to evaluate Jinja2 templates in the values.

        Returns:
            A list of tuples with processed key-value pairs.

        """

        out: list[tuple[str, str]] = []

        for idx, item in enumerate(in_list):
            name, value = item
            try:
                out.append((
                    name.lower(),
                    await evaluate_jinja(value, context) if evaluate_templates and isinstance(value, str) else str(value),
                ))
            except Exception as exc:  # noqa: BLE001
                errors.append(JinjaEvaluateError(loc=[*loc, idx, 1], msg=str(exc), input=value))

        return out

    async def _process_complex(  # noqa: PLR0912
        self,
        in_object_list: Collection[tuple[Loc, Headers | Cookies | Query]],
        context: Mapping[str, Any],
        *,
        evaluate_templates: bool = True,
        normalize_keys: bool = True,
    ) -> list[tuple[str, str]]:
        """
        Processes complex input objects (headers, cookies, query parameters) from the test configuration.

        Args:
            in_object_list: A collection of tuples containing the location and the input object (headers, cookies, or
                query parameters).
            context: The context for Jinja2 template evaluation.
            evaluate_templates: Whether to evaluate Jinja2 templates in the input object values.
            normalize_keys: Whether to normalize keys to lowercase.

        Returns:
            A list of tuples with processed key-value pairs for the HTTP request.

        Raises:
            TestMalformed: When there is any error in the input objects.

        """

        out_list: list[tuple[str, str]] = []
        out_dict: dict[str, str | list[str]] = {}

        errors: list[TestConfigError] = []

        for loc, in_object in in_object_list:
            if isinstance(in_object, str):
                try:
                    in_object = await evaluate_jinja(in_object, context) if evaluate_templates else in_object  # noqa: PLW2901
                except Exception as exc:  # noqa: BLE001
                    errors.append(
                        JinjaEvaluateError(
                            loc=loc,
                            msg=str(exc),
                            input=in_object,
                        )
                    )

            if isinstance(in_object, Mapping):
                # Merge mapping, overwriting duplicate entries.
                processed_in_object = await self._process_dict(
                    in_object, context, errors, loc, evaluate_templates=evaluate_templates, normalize_keys=normalize_keys
                )
                for key, val in processed_in_object.items():
                    if val is not None:
                        out_dict[key] = val
                    else:
                        out_dict.pop(key, None)

            elif isinstance(in_object, Collection):
                # Append to list, not overwrite duplicate entries.
                out_list.extend(
                    await self._process_list(
                        cast("Collection[tuple[str, ScalarType]]", in_object),
                        context,
                        errors,
                        loc,
                        evaluate_templates=evaluate_templates,
                    )
                )

            else:
                errors.append(TestConfigError(loc=loc, type="type_error", msg="Must be mapping or list.", input=in_object))

        if errors:
            raise TestMalformed(errors)

        for key, val in out_dict.items():
            if isinstance(val, list):
                out_list.extend((key, item) for item in val)

            else:
                out_list.append((key, val))

        return out_list

    async def _process_headers(
        self,
        headers: Collection[tuple[Loc, Headers]],
        context: Mapping[str, Any],
        *,
        evaluate_templates: bool = True,
    ) -> list[tuple[str, str]]:
        """
        Prepares headers from the test configuration for the HTTP request.

        Args:
            headers: A collection of tuples containing the location where the header has been specified and header definitions.
            context: The context for Jinja2 template evaluation.
            evaluate_templates: Whether to evaluate Jinja2 templates in header values.

        Returns:
            A list of tuples with prepared header values for the HTTP request.

        """

        return await self._process_complex(headers, context, evaluate_templates=evaluate_templates)

    async def _process_query(
        self,
        query: Collection[tuple[Loc, Query]],
        context: Mapping[str, Any],
        *,
        evaluate_templates: bool = True,
    ) -> list[tuple[str, str]]:
        """
        Prepares query parameters from the test configuration for the HTTP request.

        Args:
            query: A collection of tuples containing the location where the query parameter has been specified and query
                parameter definitions.
            context: The context for Jinja2 template evaluation.
            evaluate_templates: Whether to evaluate Jinja2 templates in query parameter values.

        Returns:
            A list of tuples with prepared query parameter values for the HTTP request.

        """

        return await self._process_complex(query, context, evaluate_templates=evaluate_templates, normalize_keys=False)

    async def _process_cookies(
        self,
        cookies: Collection[tuple[Loc, Cookies]],
        context: dict[str, Any],
        *,
        evaluate_templates: bool = True,
    ) -> list[tuple[str, str]]:
        """
        Prepares cookies from the test configuration for the HTTP request.

        Args:
            cookies: A collection of tuples containing the location where the cookie has been specified and cookie definitions.
            context: The context for Jinja2 template evaluation.
            evaluate_templates: Whether to evaluate Jinja2 templates in cookie values.

        Returns:
            A list of tuples with prepared cookie values for the HTTP request.

        """

        return await self._process_complex(cookies, context, evaluate_templates=evaluate_templates)

    @staticmethod
    def _build_cookie_header(cookies_list: list[tuple[str, str]]) -> str:
        jar = SimpleCookie()
        for k, v in cookies_list:
            jar[k] = v
        return "; ".join(f"{m.key}={m.coded_value}" for m in jar.values())

    @staticmethod
    def _x_grid_header_sources(context: dict[str, Any]) -> list[tuple[list[str | int], Any]]:
        x_grid_id = context.get("x_grid_id")
        if x_grid_id is None:
            return []
        attempt = context.get("x_grid_attempt")
        x_grid_value = f"{x_grid_id}/{attempt}" if attempt is not None else str(x_grid_id)
        return [(["x_grid"], {"x-grid": x_grid_value})]

    async def build_request_args(
        self,
        suite: Suite,
        exit_stack: AsyncExitStack,  # noqa: ARG002
        context: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Build the HTTP request arguments from the test configuration. Note that this method does not fill request body,
        as there are subclasses for that.

        Args:
            suite: The test suite containing this test.
            exit_stack: An async exit stack for managing context.
            context: The context for Jinja2 template evaluation.

        Returns:
            A dictionary of HTTP request arguments for httpx request.

        Raises:
            TestMalformed: When there is any error in the test configuration.

        """
        params: dict[str, Any] = {}

        errors: list[TestConfigError] = []

        try:
            params["method"] = await evaluate_jinja(self.method, context) if isinstance(self.method, str) else str(self.method)
        except Exception as exc:  # noqa: BLE001
            errors.append(JinjaEvaluateError(loc=["method"], msg=str(exc), input=self.method))

        url_query: dict[str, list[str]] = {}

        try:
            url = urlparse(await evaluate_jinja(self.endpoint, context) if isinstance(self.endpoint, str) else str(self.endpoint))
            url_query = parse_qs(url.query, keep_blank_values=True, strict_parsing=True) if url.query else {}

            params["url"] = urlunparse((url.scheme, url.netloc, url.path, url.params, "", url.fragment))
        except Exception as exc:  # noqa: BLE001
            errors.append(JinjaEvaluateError(loc=["endpoint"], msg=str(exc), input=self.endpoint))

        try:
            params["params"] = await self._process_query(
                [
                    (["endpoint", "query"], url_query),  # type: ignore[list-item]
                    (["query"], self.query or []),
                ],
                context,
            )

            if not params["params"]:
                params.pop("params", None)

        except TestMalformed as exc:
            errors.extend(exc.errors)

        try:
            params["headers"] = await self._process_headers(
                [
                    *self._x_grid_header_sources(context),
                    (["defaults", "headers"], suite.defaults.headers or []),
                    (["headers"], self.headers or []),
                ],
                context,
            )

            if not params["headers"]:
                params.pop("headers", None)

        except TestMalformed as exc:
            errors.extend(exc.errors)

        try:
            cookies_list = await self._process_cookies(
                [
                    (["defaults", "cookies"], suite.defaults.cookies or []),
                    (["cookies"], self.cookies or []),
                ],
                context,
            )
            if cookies_list:
                existing = params.get("headers") or []
                params["headers"] = [*existing, ("cookie", self._build_cookie_header(cookies_list))]
        except TestMalformed as exc:
            errors.extend(exc.errors)

        if errors:
            raise TestMalformed(errors)

        return params

    async def client(self, target: HttpTarget, stack: AsyncExitStack, context: dict[str, Any]) -> AsyncClient:
        """
        Get an HTTP client for the given target.

        Args:
            target: The target to create the client for.
            stack: An async exit stack for managing context.
            context: The context for Jinja2 template evaluation.

        Returns:
            An AsyncClient instance for the target.

        Raises:
            TestMalformed: When there is any error in the test configuration.

        """
        client_pool = self.__class__._client_pool  # noqa: SLF001  # it's my class, wtf?

        if isinstance(target, str):
            transport: AsyncBaseTransport = AsyncHTTPTransport()

            target = await evaluate_jinja(target, context)

            base_url: str = str(target)
            cache_key: str = str(target)

        elif isinstance(target, ASGITarget):
            module, symbol = target.app.rsplit(":", 1)
            imported_module = importlib.import_module(module)
            app = getattr(imported_module, symbol)
            cache_key = target.app

            transport = ASGITransport(app=app, raise_app_exceptions=False)
            base_url = "http://resttest"

            if client_pool.get(cache_key) is None:
                await stack.enter_async_context(LifespanManager(app))

        elif isinstance(target, FixtureTarget):
            app = context.get("fixtures", {}).get(target.fixture)
            cache_key = target.fixture

            if not callable(app):
                raise TestMalformed([
                    TestConfigError(
                        loc=["target"],
                        type="type_error",
                        msg=f"Fixture '{target.fixture}' did not return a callable ASGI app.",
                        input=target,
                    )
                ])

            transport = ASGITransport(app=app, raise_app_exceptions=False)
            base_url = "http://resttest"

            if client_pool.get(cache_key) is None:
                await stack.enter_async_context(LifespanManager(app))

        else:
            raise TestMalformed([
                TestConfigError(loc=["target"], type="type_error", msg=f"Unsupported target type: {type(target)}", input=target)
            ])

        if client_pool.get(cache_key) is None:

            def del_client_on_exit() -> None:
                client_pool.pop(cache_key, None)

            client_pool[cache_key] = await stack.enter_async_context(
                AsyncClient(
                    transport=transport,
                    base_url=base_url,
                )
            )
            stack.callback(del_client_on_exit)

        return client_pool.get(cache_key)

    async def evaluate_http_status(self, response: Response, context: dict[str, Any], errors: list[str]) -> bool:
        """
        Evaluate the HTTP response status code against the expected value defined in the test.

        Args:
            response: The HTTP response to evaluate.
            context: The context for Jinja2 template evaluation.
            errors: A list to append error messages to.

        Returns:
            True if the response status code matches the expected value, False otherwise.

        """
        status_errors = await complex_compare_v2(
            self.status,
            response.status_code,
            partial_content=False,
            context={
                **context,
                "response": response,
            },
        )

        if status_errors:
            if errors:
                errors.append("")

            errors.append(
                boxed(str(status_errors), header="Response status code does not match expected:", color="red", attrs=["bold"])
            )

            return False

        return True

    async def evaluate_response_data(
        self, response: Response, context: dict[str, Any], errors: list[str], tail: list[str]
    ) -> bool:
        """
        Evaluate the HTTP response body against the expected values defined in the test.

        Args:
            response: The HTTP response to evaluate.
            context: The context for Jinja2 template evaluation.
            errors: A list to append error messages to.
            tail: A list to append additional information to.

        Returns:
            True if the response body matches the expected values, False otherwise.

        """
        response_data: Any = response.content

        if response.headers.get("content-type", "").startswith("text/"):
            response_data = response.text

        if response.headers.get("content-type", "").startswith("application/json"):
            response_data = orjson.loads(response_data)

        response_context = {
            **context,
            "response": response,
            "values": response_data,
        }

        body_errors = await complex_compare_v2(
            self.response,
            response_data,
            partial_content=self.partial,
            context=response_context,
        )

        if body_errors:
            if errors:
                errors.append("")

            errors.append(
                boxed(
                    str(body_errors),
                    header="Response body does not match expected:",
                    color="red",
                    attrs=["bold"],
                )
            )

            tail.extend([
                boxed(
                    "\n".join(format_struct(self.response)),
                    header=f"{colored('\u25a0', 'red', force_color=True)} Expected response (status={self.status}):"
                    if self.status
                    else "Expected response:",
                    color="white",
                ),
                "",
                boxed(
                    "\n".join(format_struct(response_data)),
                    header=f"{colored('\u25a0', 'green', force_color=True)} Actual response (status={response.status_code})",
                    color="white",
                ),
                "",
            ])

            return False

        return True

    async def evaluate_headers(self, resp: Response, context: dict[str, Any], errors: list[str], tail: list[str]) -> bool:
        """
        Compare response headers with expected headers.

        Args:
            resp: The HTTP response to evaluate.
            context: The context for Jinja2 template evaluation.
            errors: A list to append error messages to.
            tail: A list to append additional information to.

        Returns:
            True if the headers match the expected values, False otherwise.

        """
        response_headers = await self._process_headers(
            [(["actual", "headers"], dict(resp.headers))],
            context,
            evaluate_templates=False,
        )

        headers_context = {
            **context,
            "response": resp,
            "headers": response_headers,
        }

        expected_headers = await self._process_headers(
            [(["response", "headers"], self.response_headers)],
            context,
            evaluate_templates=False,
        )

        header_errors = await complex_compare_v2(
            PartialList(expected_headers),
            response_headers,
            partial_content=True,
            context=headers_context,
        )

        if header_errors:
            if errors:
                errors.append("")

            errors.append(
                boxed(
                    str(header_errors),
                    header="Response headers do not match expected:",
                    color="red",
                    attrs=["bold"],
                )
            )

            tail.extend([
                boxed(
                    "\n".join(format_struct(expected_headers)),
                    header=f"{colored('\u25a0', 'red', force_color=True)} Expected headers:",
                    color="white",
                ),
                "",
                boxed(
                    "\n".join(format_struct(response_headers)),
                    header=f"{colored('\u25a0', 'green', force_color=True)} Actual headers:",
                    color="white",
                ),
                "",
            ])

            return False

        return True

    async def evaluate_cookies(self, resp: Response, context: dict[str, Any], errors: list[str], tail: list[str]) -> bool:
        """
        Compare response cookies with expected cookies.

        Args:
            resp: The HTTP response to evaluate.
            context: The context for Jinja2 template evaluation.
            errors: A list to append error messages to.
            tail: A list to append additional information to.

        Returns:
            True if the cookies match the expected values, False otherwise.

        """
        response_cookies = await self._process_cookies(
            [(["response", "cookies"], dict(resp.cookies.items()))],
            context,
            evaluate_templates=False,
        )

        cookies_context = {
            **context,
            "response": resp,
            "cookies": response_cookies,
        }

        expected_cookies = await self._process_cookies(
            [(["actual", "cookies"], self.response_cookies)], context, evaluate_templates=False
        )

        cookie_errors = await complex_compare_v2(
            PartialList(expected_cookies) if self.partial else Unsorted(expected_cookies),
            response_cookies,
            partial_content=True,
            context=cookies_context,
        )

        if cookie_errors:
            if errors:
                errors.append("")

            errors.append(
                boxed(
                    str(cookie_errors),
                    header="Response cookies do not match expected:",
                    color="red",
                    attrs=["bold"],
                )
            )

            tail.extend([
                boxed(
                    header=f"{colored('\u25a0', 'red', force_color=True)} Expected cookies:",
                    text="\n".join(format_struct(expected_cookies)),
                    color="white",
                ),
                "",
                boxed(
                    header=f"{colored('\u25a0', 'green', force_color=True)} Actual cookies:",
                    text="\n".join(format_struct(response_cookies)),
                    color="white",
                ),
                "",
            ])

            return False

        return True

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
            RestAssertionError: The suite has no pact_meta (normally caught at load time), or a
                pact_volatile/pact_secret entry is malformed or targets something it cannot (see
                validate_volatile_paths/split_secret_paths).
        """
        # Imported here: test_types/__init__ imports `http` before `pact`, and pact.contract
        # imports HttpTestBase, so a module-level import would be circular. The whole module is
        # bound under one name (rather than each function individually) to keep this method's
        # local-variable count down now that recording spans three targets.
        from pytest_resttest.test_types.pact import record  # noqa: PLC0415
        from pytest_resttest.test_types.pact.models import PactRequest, PactResponse  # noqa: PLC0415

        path = self._pact_path(context)
        if path is None:
            return

        if suite.pact_meta is None:
            raise RestAssertionError(f"Test {self.name!r} declares 'pact' but the suite has no 'pact_meta'.")

        record.validate_volatile_paths(self.pact_volatile)
        response_secrets, request_secrets, query_secrets = record.split_secret_paths(self.pact_secret)

        raw_body = self._decode_body(resp)
        rules = record.select_matchers(raw_body, context.get("pact_probe_body"), self.pact_volatile, response_secrets)
        request_args = context.get("request", {})

        record.record_interaction(
            path,
            suite.pact_meta,
            self.name,
            PactRequest(
                method=str(request_args.get("method", self.method)).upper(),
                path=str(request_args.get("url", self.endpoint)),
                query=record.redact_query(_recordable_query(request_args), query_secrets),
                body=record.redact_body(_recordable_request_body(request_args), request_secrets),
            ),
            PactResponse(
                status=resp.status_code,
                body=record.redact_body(raw_body, response_secrets),
                matchingRules={"body": rules} if rules else None,
            ),
        )

    def _pact_verify(self, resp: Response, context: dict[str, Any]) -> None:
        """
        Verify this test's response against its stored Pact interaction.

        Raises:
            RestAssertionError: If the contract or interaction is missing, or the body mismatches.
        """
        # Imported here for the same circular-import reason as _pact_record.
        from pytest_resttest.test_types.pact.matching import apply_matching_rules  # noqa: PLC0415
        from pytest_resttest.test_types.pact.models import PactContract  # noqa: PLC0415
        from pytest_resttest.test_types.pact.record import RECORD_OPTION  # noqa: PLC0415

        path = self._pact_path(context)
        if path is None:
            return

        hint = f"Run with {RECORD_OPTION} to record it, review the diff, and commit."

        if not path.exists():
            raise RestAssertionError(f"Pact contract not found: {path}\n{hint}")

        contract = PactContract.model_validate(orjson.loads(path.read_bytes()))
        interaction = next((i for i in contract.interactions if i.description == self.name), None)

        if interaction is None:
            raise RestAssertionError(f"Pact contract {path} has no interaction named {self.name!r}.\n{hint}")

        errors = apply_matching_rules(
            "body",
            interaction.response.body,
            self._decode_body(resp),
            interaction.response.matchingRules,
            partial=self.partial,
        )

        if errors:
            raise RestAssertionError(f"Pact verification failed [{path}]: {self.name}\n" + "\n".join(errors))

    async def evaluate_http_response(self, resp: Response, context: dict[str, Any]) -> None:
        """
        Evaluate the HTTP response against the expected values defined in the test.

        Args:
            resp: The HTTP response to evaluate.
            context: The context for Jinja2 template evaluation.

        Raises:
            RestAssertionError: If any of the evaluations fail.

        """
        errors: list[str] = []
        tail: list[str] = []

        success: bool = True

        if self.status is not None:
            success &= await self.evaluate_http_status(resp, context, errors)

        if "response" in self.model_fields_set:
            success &= await self.evaluate_response_data(resp, context, errors, tail)
        elif not success:
            # If we don't check the body, but something else failed, show the body for context
            tail.extend([
                boxed(
                    "\n".join(format_struct(resp.content)),
                    header=f"{colored('\u25a0', 'green', force_color=True)} Actual response (status={resp.status_code})",
                    color="white",
                ),
                "",
            ])

        if self.response_headers:
            success &= await self.evaluate_headers(resp, context, errors, tail)

        if self.response_cookies:
            success &= await self.evaluate_cookies(resp, context, errors, tail)

        if errors and tail:
            errors.append("")
            errors.extend(tail)

        if not success:
            errors.extend([
                boxed(
                    "\n".join(format_struct(context["request"])),
                    "Request:",
                    color="white",
                ),
                "",
            ])

            raise RestAssertionError("\n".join(["Test failed:", *errors]))

        # Last on purpose: the raise above means a test that failed its own status/response
        # assertions records nothing. A response already judged wrong must never become the contract.
        if self.pact:
            if context.get("pact_record"):
                self._pact_record(context["suite"], resp, context)
            else:
                self._pact_verify(resp, context)

    @override
    async def __call__(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> None:
        """
        Execute the HTTP test.

        Args:
            suite: The test suite containing this test.
            exit_stack: An async exit stack for managing context.
            context: The context for Jinja2 template evaluation.

        """
        session = await self.client(self.target or suite.defaults.target, exit_stack, context)
        request_args = await self.build_request_args(suite, exit_stack, context)

        resp = await session.request(**request_args)

        # Stability probe: issue the request a second time while recording, so leaves whose values
        # actually differ are discovered rather than guessed from their names. Restricted to
        # idempotent methods so no test can be made to double-create.
        from pytest_resttest.test_types.pact.record import IDEMPOTENT_METHODS  # noqa: PLC0415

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
            session.cookies.clear()  # Clear cookies after the request to avoid side effects in other tests
