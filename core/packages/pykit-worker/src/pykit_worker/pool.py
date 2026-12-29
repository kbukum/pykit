"""Async worker pool with concurrency control and event collection."""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from pykit_worker.event import Event, EventType, complete_event, error_event
from pykit_worker.task import Task, TaskResult, TaskStatus


class OverflowPolicy(StrEnum):
    """How the pool responds when its pending-task limit is reached."""

    BLOCK = "block"
    REJECT = "reject"
    DROP_OLDEST = "drop_oldest"


class DispatchStrategy(StrEnum):
    """How newly submitted tasks are mapped onto worker slots."""

    ROUND_ROBIN = "round_robin"
    LEAST_LOADED = "least_loaded"


class PoolOverflowError(RuntimeError):
    """Raised when the worker pool cannot accept more tasks."""


@dataclass
class PoolConfig:
    """Configuration for :class:`WorkerPool`."""

    max_workers: int = 10
    task_timeout: float | None = None
    graceful_timeout: float = 30.0
    max_pending_tasks: int | None = None
    overflow_policy: OverflowPolicy = OverflowPolicy.BLOCK
    dispatch_strategy: DispatchStrategy = DispatchStrategy.ROUND_ROBIN
    max_finished_tasks: int = 1000

    def __post_init__(self) -> None:
        if self.max_workers < 1:
            raise ValueError("max_workers must be at least 1")
        if self.max_finished_tasks < 0:
            raise ValueError("max_finished_tasks must not be negative")


@dataclass
class _TaskEntry:
    task: Task
    handler: Callable[..., Coroutine[Any, Any, Any]]
    args: tuple[Any, ...]
    slot_index: int
    future: asyncio.Task[None] = field(init=False)
    events: list[Event] = field(default_factory=list)
    start_time: float = 0.0


class WorkerPool:
    """Async task pool with virtual worker slots and bounded pending capacity.

    Finished tasks are kept for ``wait`` up to ``max_finished_tasks``, oldest evicted first.
    """

    def __init__(self, config: PoolConfig | None = None) -> None:
        self._config = config or PoolConfig()
        self._slot_semaphores = [asyncio.Semaphore(1) for _ in range(self._config.max_workers)]
        self._slot_loads = [0 for _ in self._slot_semaphores]
        self._tasks: dict[str, _TaskEntry] = {}
        self._queued: OrderedDict[str, _TaskEntry] = OrderedDict()
        self._finished: deque[str] = deque()
        self._shutdown = False
        self._dispatch_counter = 0
        self._capacity_changed = asyncio.Event()

    @property
    def active_count(self) -> int:
        """Number of tasks currently running."""
        return sum(1 for entry in self._tasks.values() if entry.task.status == TaskStatus.RUNNING)

    @property
    def pending_count(self) -> int:
        """Number of tasks waiting to start."""
        return sum(1 for entry in self._tasks.values() if entry.task.status == TaskStatus.PENDING)

    async def submit(
        self,
        name: str,
        handler: Callable[..., Coroutine[Any, Any, Any]],
        *args: Any,
    ) -> Task:
        """Submit an async *handler* for execution and return a :class:`Task`."""
        await self._wait_for_capacity()
        task = Task(name=name)
        slot_index = self._select_slot()
        entry = _TaskEntry(task=task, handler=handler, args=args, slot_index=slot_index)
        self._tasks[task.id] = entry
        self._queued[task.id] = entry
        self._slot_loads[slot_index] += 1
        entry.future = asyncio.create_task(self._run(entry))
        # A done callback runs even when the task is cancelled before its first step.
        entry.future.add_done_callback(lambda _: self._finalize(entry))
        return task

    async def wait(self, task_id: str, timeout: float | None = None) -> TaskResult:
        """Block until the task identified by *task_id* completes.

        Raises:
            KeyError: If the task is unknown or already evicted.
            TimeoutError: If it does not finish within *timeout*; it keeps running.
        """
        entry = self._lookup(task_id)
        done, _ = await asyncio.wait({entry.future}, timeout=timeout)
        if not done:
            raise TimeoutError(f"task {task_id} did not finish within {timeout}s")
        return self._build_result(entry)

    async def cancel(self, task_id: str) -> None:
        """Cancel a pending or running task and wait for it to stop."""
        entry = self._lookup(task_id)
        entry.future.cancel()
        await asyncio.wait({entry.future})
        self._mark_cancelled(entry)

    async def shutdown(self, graceful: bool = True) -> None:
        """Shut down the pool, optionally waiting for in-flight tasks."""
        self._shutdown = True
        self._capacity_changed.set()

        in_flight = [entry.future for entry in self._tasks.values() if not entry.future.done()]
        if not in_flight:
            return

        try:
            if graceful:
                await asyncio.wait(in_flight, timeout=self._config.graceful_timeout)
        finally:
            for future in in_flight:
                future.cancel()
            await asyncio.wait(in_flight)

    def _lookup(self, task_id: str) -> _TaskEntry:
        entry = self._tasks.get(task_id)
        if entry is None:
            raise KeyError(f"unknown task: {task_id}")
        return entry

    async def _wait_for_capacity(self) -> None:
        while True:
            if self._shutdown:
                raise RuntimeError("pool is shut down")
            if self._config.max_pending_tasks is None:
                return
            capacity = self._config.max_workers + self._config.max_pending_tasks
            if self._live_count() < capacity:
                return
            if self._config.overflow_policy == OverflowPolicy.REJECT:
                raise PoolOverflowError("worker pool is at capacity")
            if self._config.overflow_policy == OverflowPolicy.DROP_OLDEST and self._drop_oldest_pending():
                return
            self._capacity_changed.clear()
            await self._capacity_changed.wait()

    def _live_count(self) -> int:
        return sum(
            1
            for entry in self._tasks.values()
            if entry.task.status in {TaskStatus.PENDING, TaskStatus.RUNNING}
        )

    def _drop_oldest_pending(self) -> bool:
        if not self._queued:
            return False
        task_id, entry = self._queued.popitem(last=False)
        entry.task.status = TaskStatus.CANCELLED
        entry.events.append(error_event(task_id, message="task dropped due to overflow"))
        entry.future.cancel()
        return True

    def _select_slot(self) -> int:
        if self._config.dispatch_strategy == DispatchStrategy.LEAST_LOADED:
            return min(range(len(self._slot_loads)), key=self._slot_loads.__getitem__)
        slot_index = self._dispatch_counter % len(self._slot_loads)
        self._dispatch_counter += 1
        return slot_index

    async def _run(self, entry: _TaskEntry) -> None:
        async with self._slot_semaphores[entry.slot_index]:
            self._queued.pop(entry.task.id, None)
            if entry.task.status == TaskStatus.CANCELLED:
                return
            entry.start_time = time.monotonic()
            entry.task.status = TaskStatus.RUNNING
            try:
                result = await self._execute_handler(entry)
            except Exception as exc:
                entry.task.status = TaskStatus.FAILED
                entry.events.append(error_event(entry.task.id, message=str(exc)))
            else:
                entry.task.status = TaskStatus.COMPLETED
                entry.events.append(complete_event(entry.task.id, data=result))

    def _finalize(self, entry: _TaskEntry) -> None:
        if entry.future.cancelled():
            self._mark_cancelled(entry)
        self._queued.pop(entry.task.id, None)
        self._slot_loads[entry.slot_index] -= 1
        self._finished.append(entry.task.id)
        while len(self._finished) > self._config.max_finished_tasks:
            self._tasks.pop(self._finished.popleft(), None)
        self._capacity_changed.set()

    def _mark_cancelled(self, entry: _TaskEntry) -> None:
        if entry.task.status in {TaskStatus.PENDING, TaskStatus.RUNNING}:
            entry.task.status = TaskStatus.CANCELLED

    async def _execute_handler(self, entry: _TaskEntry) -> Any:
        if self._config.task_timeout is None:
            return await entry.handler(*entry.args)
        try:
            async with asyncio.timeout(self._config.task_timeout) as deadline:
                return await entry.handler(*entry.args)
        except TimeoutError as exc:
            if not deadline.expired():
                raise
            raise RuntimeError("task timed out") from exc

    def _build_result(self, entry: _TaskEntry) -> TaskResult:
        duration = time.monotonic() - entry.start_time if entry.start_time else 0.0
        result_data: Any = None
        error_msg: str | None = None

        for event in entry.events:
            if event.type == EventType.COMPLETE:
                result_data = event.data
            elif event.type == EventType.ERROR:
                error_msg = event.message or str(event.data)

        return TaskResult(
            task_id=entry.task.id,
            status=entry.task.status,
            result=result_data,
            error=error_msg,
            events=list(entry.events),
            duration=duration,
        )
