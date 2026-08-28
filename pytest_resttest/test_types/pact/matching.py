from __future__ import annotations

import re
from datetime import datetime
from typing import Any


def parse_path(path: str) -> list[str | int]:
    """
    Parse a Pact JsonPath-like path string into navigation tokens.

    "$" -> []
    "$.id" -> ["id"]
    "$.items[0]" -> ["items", 0]
    "$.items[*]" -> ["items", "*"]
    """
    tokens: list[str | int] = []
    remainder = path[1:]
    for part in re.findall(r"\.([^\.\[]+)|\[(\d+|\*)\]", remainder):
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
    Missing keys/indices produce an empty list.
    """
    return _resolve(data, tokens, "$")


def _resolve(data: Any, tokens: list[str | int], current: str) -> list[tuple[str, Any]]:  # noqa: PLR0911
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

    if not isinstance(data, dict) or head not in data:
        return []
    return _resolve(data[head], rest, f"{current}.{head}")


def normalize_rules(rules: dict[str, Any]) -> dict[str, Any]:
    """
    Normalize Pact v2 flat matching rules to v3 sectioned format.

    v2: {"$.body.id": {"match": "type"}} ->
    v3: {"body": {"$.id": {"matchers": [{"match": "type"}]}}}

    v3 input is returned unchanged.
    """
    v3_sections = {"body", "header", "query", "path", "status"}
    if all(k in v3_sections for k in rules):
        return rules

    out: dict[str, dict[str, Any]] = {}
    for path, rule in rules.items():
        match = re.match(r"^\$\.(body|header|query|path|status)(.*)", path)
        if not match:
            continue
        section = match.group(1)
        remainder = match.group(2)
        relative_path = f"${remainder}" if remainder else "$"

        matchers = rule.get("matchers", None)
        if matchers is None:
            matchers = [rule]

        # Normalize header paths to lowercase so they match httpx's lowercase header keys
        if section == "header":
            relative_path = relative_path.lower()

        out.setdefault(section, {})[relative_path] = {"matchers": matchers}

    return out


_STATUS_CODE_RANGES: dict[str, tuple[int, int]] = {
    "informational": (100, 199),
    "success": (200, 299),
    "redirect": (300, 399),
    "clientError": (400, 499),
    "serverError": (500, 599),
    "nonError": (100, 399),
}

_SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
    r"(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$"
)


def _pact_format_to_strptime(fmt: str) -> str:
    return (
        fmt
        .replace("yyyy", "%Y")
        .replace("MM", "%m")
        .replace("dd", "%d")
        .replace("HH", "%H")
        .replace("mm", "%M")
        .replace("ss", "%S")
        .replace("'T'", "T")
    )


def apply_single_matcher(matcher: dict[str, Any], expected: Any, actual: Any) -> str | None:  # noqa: PLR0911, PLR0912, PLR0915
    """
    Apply a single Pact matcher to (expected, actual).

    Returns None on pass, error string on fail.
    """
    match_type = matcher.get("match", "equality")

    match match_type:
        case "equality":
            if actual != expected:
                return f"expected {expected!r} == {actual!r}"

        case "type":

            def _type(v: Any) -> type:
                return bool if isinstance(v, bool) else type(v)

            if _type(actual) != _type(expected):
                return f"expected type {_type(expected).__name__!r}, got {_type(actual).__name__!r}"

        case "redacted":
            # pytest-resttest's own extension (pact_secret), not part of the Pact spec: the
            # recorded value is a placeholder, so the real value on replay -- whatever it is,
            # whatever its type -- always passes. Deliberately unconditional.
            pass

        case "regex":
            pattern = matcher.get("regex", "")
            if not re.fullmatch(pattern, str(actual)):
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
            if actual is None or actual in ("", [], {}):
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
            if actual < low or actual > high:
                return f"expected status in {status_class!r} range ({low}-{high}), got {actual}"

    return None


def _find_rule_matchers(section_rules: dict[str, Any], path: str) -> list[dict[str, Any]] | None:
    if path in section_rules:
        rule = section_rules[path]
        return rule.get("matchers", [rule])

    wildcard = re.sub(r"\[\d+\]", "[*]", path)
    if wildcard != path and wildcard in section_rules:
        rule = section_rules[wildcard]
        return rule.get("matchers", [rule])

    return None


def _apply_each_value(matcher: dict[str, Any], expected: Any, actual: Any, path: str) -> list[str]:
    """Apply eachValue matcher across list or dict elements."""
    rules = matcher.get("rules", [])
    errors: list[str] = []
    if isinstance(actual, list):
        exp = expected[0] if isinstance(expected, list) else expected
        for i, item in enumerate(actual):
            for sub in rules:
                err = apply_single_matcher(sub, exp, item)
                if err:
                    errors.append(f"{path}[{i}]: {err}")
    elif isinstance(actual, dict):
        exp = next(iter(expected.values())) if isinstance(expected, dict) else expected
        for key, val in actual.items():
            for sub in rules:
                err = apply_single_matcher(sub, exp, val)
                if err:
                    errors.append(f"{path}.{key}: {err}")
    return errors


def _apply_values(matcher: dict[str, Any], expected: Any, actual: Any, path: str) -> list[str]:
    """Apply values matcher across dict values."""
    rules = matcher.get("rules", [])
    exp = next(iter(expected.values())) if isinstance(expected, dict) else expected
    errors: list[str] = []
    if isinstance(actual, dict):
        for key, val in actual.items():
            for sub in rules:
                err = apply_single_matcher(sub, exp, val)
                if err:
                    errors.append(f"{path}.{key}: {err}")
    return errors


def _apply_each_key(matcher: dict[str, Any], actual: Any, path: str) -> list[str]:
    """Apply eachKey matcher across dict keys."""
    rules = matcher.get("rules", [])
    errors: list[str] = []
    if isinstance(actual, dict):
        for key in actual:
            for sub in rules:
                err = apply_single_matcher(sub, key, key)
                if err:
                    errors.append(f"{path} key {key!r}: {err}")
    return errors


def _apply_array_contains(matcher: dict[str, Any], expected: Any, actual: Any, path: str) -> list[str]:
    """Apply arrayContains matcher: each variant must match at least one element."""
    errors: list[str] = []
    if not isinstance(actual, list):
        return errors
    exp = expected[0] if isinstance(expected, list) else expected
    errors.extend(
        f"{path}: no element in array matches required variant"
        for variant in matcher.get("variants", [])
        if not any(not _compare(exp, item, variant.get("rules", {}), "$", partial=True) for item in actual)
    )
    return errors


def _apply_collection_matcher(
    match_type: str,
    matcher: dict[str, Any],
    expected: Any,
    actual: Any,
    path: str,
) -> list[str] | None:
    """Handle collection-level matchers (eachValue, values, eachKey, arrayContains).

    Returns a list of errors if the matcher was handled, or None if it's a leaf matcher.
    """
    if match_type == "eachValue":
        return _apply_each_value(matcher, expected, actual, path)
    if match_type == "values":
        return _apply_values(matcher, expected, actual, path)
    if match_type == "eachKey":
        return _apply_each_key(matcher, actual, path)
    if match_type == "arrayContains":
        return _apply_array_contains(matcher, expected, actual, path)
    return None  # leaf matcher — caller handles


def _apply_matchers(
    matchers: list[dict[str, Any]],
    expected: Any,
    actual: Any,
    path: str,
) -> list[str]:
    """Apply a list of Pact matchers at a given path."""
    errors: list[str] = []
    for matcher in matchers:
        match_type = matcher.get("match", "equality")
        collection_errors = _apply_collection_matcher(match_type, matcher, expected, actual, path)
        if collection_errors is not None:
            errors.extend(collection_errors)
        else:
            err = apply_single_matcher(matcher, expected, actual)
            if err:
                errors.append(f"{path}: {err}")
    return errors


def volatile_hint(path: str, expected: Any, actual: Any) -> str:
    """
    Return a hint when a mismatch looks like an unmarked volatile leaf, else an empty string.

    A value that differs while keeping its type is the signature of a server-assigned id,
    timestamp or generated key that recording captured as equality. Recording's stability probe
    is opt-in, so this is what makes that default self-diagnosing rather than mysterious.
    """
    if type(expected) is not type(actual) or expected == actual:
        return ""

    return (
        "\n      leaf differs in value but not type — likely volatile."
        f'\n      Add `pact_volatile: ["{path}"]`, or set `pact_probe: true` and re-record.'
    )


def _compare(
    expected: Any,
    actual: Any,
    section_rules: dict[str, Any],
    path: str,
    *,
    partial: bool,
) -> list[str]:
    matchers = _find_rule_matchers(section_rules, path)

    if matchers is not None:
        return _apply_matchers(matchers, expected, actual, path)

    errors: list[str] = []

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
            errors.extend(f"{path}.{key}: unexpected key in actual response" for key in actual if key not in expected)

    elif isinstance(expected, list):
        if not isinstance(actual, list):
            errors.append(f"{path}: expected array, got {type(actual).__name__}")
            return errors
        for i, (exp_item, act_item) in enumerate(zip(expected, actual, strict=False)):
            errors.extend(_compare(exp_item, act_item, section_rules, f"{path}[{i}]", partial=partial))
        if not partial and len(actual) != len(expected):
            errors.append(f"{path}: expected {len(expected)} items, got {len(actual)}")

    elif expected != actual:
        errors.append(f"{path}: expected {expected!r}, got {actual!r}{volatile_hint(path, expected, actual)}")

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
        rules: raw matchingRules dict (v2 or v3), or None
        partial: if True, extra fields in actual not in expected are ignored

    Returns:
        List of error strings. Empty list means the comparison passed.
    """
    normalized = normalize_rules(rules) if rules else {}
    section_rules = normalized.get(section, {})
    return _compare(expected, actual, section_rules, "$", partial=partial)
