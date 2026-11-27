from collections.abc import Awaitable, Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Progress:
    """Advancement in bytes for transfers and in items for pagination."""

    operation: str
    completed: int
    total: int | None
    attempt: int = 1


ProgressCallback = Callable[[Progress], Awaitable[None]]


async def notify(callback, operation, completed, total=None, *, attempt=1):
    if callback is not None:
        await callback(Progress(operation, completed, total, attempt))
