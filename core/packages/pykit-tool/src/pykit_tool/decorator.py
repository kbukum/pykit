"""@tool() decorator — auto-wire functions into Tool instances."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import functools
import inspect
from collections.abc import Callable
from typing import Any, cast

from pydantic import BaseModel, TypeAdapter

from pykit_schema import from_function
from pykit_tool.context import Context
from pykit_tool.definition import Annotations, Definition, Envelope
from pykit_tool.tool import Tool


def tool(
    name: str | None = None,
    description: str | None = None,
    annotations: Annotations | None = None,
    envelope: Envelope | None = None,
) -> Callable[..., Tool[Any, Any]]:
    """Decorator that converts a typed function into a Tool.

    The function can be sync or async. Sync functions are wrapped in
    an async shim automatically. The first parameter named ``ctx`` is
    treated as the execution Context and excluded from schema generation.

    Args:
        name: Tool name (defaults to function name).
        description: Tool description (defaults to docstring first line).
        annotations: Optional non-executable metadata.
        envelope: Executable permission envelope.

    Returns:
        A decorator that wraps the function as a ``Tool``.

    Example::

        @tool(description="Search the web")
        async def search(ctx: Context, query: str, max_results: int = 10) -> list[str]:
            return [f"Result for {query}"]

        assert search.definition.name == "search"
    """

    def decorator(fn: Callable[..., Any]) -> Tool[Any, Any]:
        tool_name = name or fn.__name__
        tool_desc = description
        if tool_desc is None:
            tool_desc = ""
            if fn.__doc__:
                tool_desc = fn.__doc__.strip().split("\n")[0].strip()

        # Determine input type from first non-skip parameter.
        skip = {"self", "cls", "ctx", "context"}
        sig = inspect.signature(fn)
        hints = {}
        with contextlib.suppress(Exception):
            hints = dict(inspect.get_annotations(fn, eval_str=True).items())

        input_type = None
        params = [p for p in sig.parameters if p not in skip]
        if len(params) == 1:
            input_type = hints.get(params[0])

        # A single model or dataclass parameter is called with that type's fields,
        # so its schema is the input schema.
        structured = isinstance(input_type, type) and (
            issubclass(input_type, BaseModel) or dataclasses.is_dataclass(input_type)
        )
        input_schema = TypeAdapter(input_type).json_schema() if structured else from_function(fn)

        defn = Definition(
            name=tool_name,
            description=tool_desc,
            input_schema=input_schema,
            annotations=annotations or Annotations(),
            envelope=envelope or Envelope(),
        )

        # Check if the function accepts a ctx parameter.
        has_ctx = any(p in sig.parameters for p in ("ctx", "context"))

        # Sync functions run in a worker thread so they cannot block the event loop.
        if inspect.iscoroutinefunction(fn):
            handler = fn
        else:

            @functools.wraps(fn)
            async def handler(*args: Any, **kwargs: Any) -> Any:
                result = await asyncio.to_thread(fn, *args, **kwargs)
                return await result if inspect.isawaitable(result) else result

        # Build the handler that accepts (ctx, input_data).
        @functools.wraps(fn)
        async def _handler(ctx: Context, input_data: Any) -> Any:
            if isinstance(input_data, dict):
                if has_ctx:
                    return await handler(ctx=ctx, **input_data)
                return await handler(**input_data)
            # Multi-parameter functions accept a model and receive its fields as kwargs.
            if isinstance(input_data, BaseModel) and not structured:
                kwargs = input_data.model_dump()
                if has_ctx:
                    return await handler(ctx=ctx, **kwargs)
                return await handler(**kwargs)
            if has_ctx:
                return await handler(ctx, input_data)
            return await handler(input_data)

        result: Tool[Any, Any] = Tool(
            _definition=defn,
            _handler=_handler,
            _input_type=input_type,
        )

        # Preserve original function metadata for introspection.
        functools.update_wrapper(cast("Any", result), fn)

        return result

    return decorator
