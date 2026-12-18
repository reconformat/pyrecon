"""
Minimal stand-ins for the two nose.tools helpers these tests use, so they
run under pytest.  nose does not work on modern Python 3.  Converting the
tests to idiomatic pytest is a separate step (P3).
"""
import functools

import pytest


def raises(*exceptions):
    def decorate(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            with pytest.raises(exceptions):
                func(*args, **kwargs)
        return wrapper
    return decorate


def assert_equals(first, second):
    assert first == second
