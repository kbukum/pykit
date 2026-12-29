"""Property tests for resource quantity parsers."""

from __future__ import annotations

from hypothesis import example, given
from hypothesis import strategies as st

from pykit_workload.resources import parse_cpu, parse_memory

_QUANTITIES = st.text() | st.builds(
    "{}{}".format,
    st.floats() | st.integers(),
    st.sampled_from(["", "m", "k", "ki", "g", "gi", "t", "ti"]),
)


@given(value=_QUANTITIES)
def test_parse_memory_returns_non_negative_or_raises_value_error(value: str) -> None:
    try:
        result = parse_memory(value)
    except ValueError:
        return
    assert result >= 0


@given(value=_QUANTITIES)
@example(value="inf")
@example(value="-1")
@example(value="1e400m")
def test_parse_cpu_returns_non_negative_or_raises_value_error(value: str) -> None:
    try:
        result = parse_cpu(value)
    except ValueError:
        return
    assert result >= 0
