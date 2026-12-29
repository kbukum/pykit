# pykit-process

Subprocess execution with timeout, signal handling, and graceful two-phase termination.

## Installation

See [Install](../../../README.md#install).

## Quick Start

```python
from pykit_process import Command, ProcessConfig, run_command

# Commands are argv lists; no shell is involved
result = await run_command(Command(program="ls", args=["-la"]))
print(result.stdout)
print(f"exit={result.exit_code}, duration={result.duration:.2f}s")

# Timeout triggers SIGTERM → grace period → SIGKILL
config = ProcessConfig(timeout=5.0, grace_period=2.0, scrub_env=True)
result = await run_command(Command(program="sleep", args=["1"]), config)
assert result.success
```

## Key Components

- **Command** — Frozen dataclass describing a subprocess invocation (program, args, env, cwd, stdin_data)
- **ProcessConfig** — Configuration for timeout (default 30s), grace period (default 5s), and output capture
- **ProcessResult** — Execution result with exit_code, stdout, stderr, duration, and `success` property
- **run_command()** — Execute a structured command with timeout and signal handling

## Dependencies

- `pykit-errors`

## See Also

- [Main pykit README](../../../README.md)
- [tests/](tests/) — additional usage examples
