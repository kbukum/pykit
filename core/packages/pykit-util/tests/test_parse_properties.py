"""Property tests: parsers accept arbitrary input without unexpected exceptions."""

from __future__ import annotations

from hypothesis import example, given
from hypothesis import strategies as st

from pykit_util import parse_bool, parse_size

_HUGE_SIZES = st.builds(
    "{}{}".format,
    st.integers(min_value=0, max_value=10**400),
    st.sampled_from(["", "b", "kb", "mb", "gb", "tb"]),
)


@given(value=st.text() | _HUGE_SIZES)
@example(value="9" * 400)
def test_parse_size_returns_a_size_or_the_default(value: str) -> None:
    assert parse_size(value, default=-1) >= -1


@given(value=st.text())
def test_parse_bool_returns_a_bool_or_raises_value_error(value: str) -> None:
    try:
        result = parse_bool(value)
    except ValueError:
        return
    assert isinstance(result, bool)
