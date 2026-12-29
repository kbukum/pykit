# pykit-hook

Generic typed event hook system — subscribe, emit, and handle events asynchronously.

## Installation

See [Install](../../../README.md#install).

## Quick start

```python
from dataclasses import dataclass

from pykit_hook import HookRegistry, Result, continue_


@dataclass(frozen=True)
class UserCreated:
    email: str
    type: str = "user.created"


async def on_user_created(event: UserCreated) -> Result:
    print(f"New user: {event.email}")
    return continue_()


registry = HookRegistry()
unsubscribe = registry.on("user.created", on_user_created)

await registry.emit_async(UserCreated("alice@example.com"))
unsubscribe()
```

## Features

- Events are any object with a `type` attribute
- Handlers run in registration order; `abort()` short-circuits and `modify()` results are returned to the caller
- `emit` for synchronous handlers, `emit_async` for async handlers
- Explicit registry instances; zero external dependencies
