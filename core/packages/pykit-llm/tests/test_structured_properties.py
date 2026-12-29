"""Property tests for structured output parsing of model text."""

from __future__ import annotations

from hypothesis import example, given
from hypothesis import strategies as st

from pykit_llm.structured import ParseError, StructuredOutput


@given(text=st.text() | st.text().map("```json\n{}\n```".format))
@example(text="[" * 100_000)
def test_parse_returns_the_type_or_raises_parse_error(text: str) -> None:
    try:
        result = StructuredOutput(dict[str, int]).parse(text)
    except ParseError:
        return
    assert isinstance(result, dict)
