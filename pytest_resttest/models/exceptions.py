class RestAssertionError(AssertionError):
    """
    Exception raised when a REST request does not match expected values.
    """


class SuiteLoadError(Exception):
    """
    Exception raised when a test suite cannot be loaded.
    """
