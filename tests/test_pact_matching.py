
import math

from pytest_resttest.test_types.pact.matching import (
    apply_matching_rules,
    apply_single_matcher,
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
    # header paths are lowercased to match httpx's normalized header keys
    assert "$.x-token" in normalized["header"]


def test_normalize_rules_v3_passthrough() -> None:
    v3 = {
        "body": {
            "$.id": {"matchers": [{"match": "integer"}]}
        }
    }
    normalized = normalize_rules(v3)
    assert normalized == v3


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
    assert apply_single_matcher({"match": "decimal"}, None, math.pi) is None


def test_matcher_decimal_fail() -> None:
    assert apply_single_matcher({"match": "decimal"}, None, 3) is not None


# --- number ---
def test_matcher_number_pass_int() -> None:
    assert apply_single_matcher({"match": "number"}, None, 42) is None


def test_matcher_number_pass_float() -> None:
    assert apply_single_matcher({"match": "number"}, None, math.pi) is None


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


# --- apply_matching_rules ---
def test_apply_body_rules_no_rules_equality_pass() -> None:
    errors = apply_matching_rules("body", {"id": 1, "name": "Alice"}, {"id": 1, "name": "Alice"}, None)
    assert errors == []


def test_apply_body_rules_no_rules_equality_fail() -> None:
    errors = apply_matching_rules("body", {"id": 1}, {"id": 2}, None)
    assert any("$.id" in e for e in errors)


def test_apply_body_rules_type_matcher_v2() -> None:
    rules = {"$.body.id": {"match": "type"}}
    errors = apply_matching_rules("body", {"id": 1}, {"id": 999}, rules)
    assert errors == []


def test_apply_body_rules_type_matcher_v2_fail() -> None:
    rules = {"$.body.id": {"match": "type"}}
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
