"""Property tests for untrusted query-string parsing."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from pykit_database.query import QueryConfig, parse_query_params

_KEYS = st.sampled_from(["page", "page_size", "per_page", "sort_by", "sort_order", "q"]) | st.text()


@given(query=st.dictionaries(_KEYS, st.text() | st.integers().map(str)))
def test_parse_query_params_stays_within_bounds(query: dict[str, str]) -> None:
    config = QueryConfig()
    params = parse_query_params(query, config)
    assert params.page >= 1
    assert 1 <= params.page_size <= config.max_page_size
    assert params.sort_order in ("asc", "desc")
