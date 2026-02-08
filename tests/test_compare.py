import pytest

from pytest_resttest.compare.complex_compare import CompareResultSimple
from pytest_resttest.compare.complex_compare import complex_compare
from pytest_resttest.compare.complex_compare import complex_compare_v2
from pytest_resttest.compare.partial import PartialList, Unsorted


def test_compare_partial_list() -> None:
    # Test PartialList
    partial_list = PartialList([1, 2, 3])
    assert partial_list == [1, 2, 3, 4]  # Should pass as it allows additional items
    assert partial_list != [1, 2]  # Should fail as it does not contain all items

    # Test Unsorted
    unsorted_list = Unsorted([1, 2, 3])
    assert unsorted_list == [3, 2, 1]  # Should pass as order does not matter
    assert unsorted_list != [4, 5]  # Should fail as it does not contain all items


@pytest.mark.asyncio
async def test_complex_compare_partial_list() -> None:
    expected = PartialList([1, 2, 3])
    actual = [1, 2, 3, 4]

    errors = await complex_compare(expected, actual, partial_content=False, context={}, path="")
    assert not errors, f"Expected no errors, got: {errors}"

    actual = [1, 2]
    errors = await complex_compare(expected, actual, partial_content=False, context={}, path="")
    assert errors, "Expected errors when actual does not match expected PartialList"


@pytest.mark.asyncio
async def test_v2_list_to_str() -> None:
    result = await complex_compare_v2([1, 2, 3], "hello", partial_content=False, context={})
    assert result.total_errors > 0
    assert isinstance(result, CompareResultSimple)
