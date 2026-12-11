"""Coalesce events per (bot, repo, number) and dispatch them in the background."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field

from .events import EventRecord
from .logging_setup import log
from .wake import Wake, build_wake

logger = logging.getLogger("orca_direct_webhook.coalesce")

Key = tuple[str, str, int | None]
MAX_EVENTS_PER_WAKE = 50


@dataclass
class _Batch:
    deadline: float
    events: list[EventRecord] = field(default_factory=list)
    dropped: int = 0


class DeliveryDedup:
    """Thread-safe LRU of seen X-GitHub-Delivery ids."""

    def __init__(self, size: int = 4096) -> None:
        self._size = size
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._lock = threading.Lock()

    def seen(self, delivery_id: str) -> bool:
        """Record delivery_id; return True if it was already recorded."""
        with self._lock:
            if delivery_id in self._seen:
                self._seen.move_to_end(delivery_id)
                return True
            self._seen[delivery_id] = None
            if len(self._seen) > self._size:
                self._seen.popitem(last=False)
            return False


class Coalescer:
    """Groups events for the same key that arrive within a window into one wake.

    The window starts at the first event for a key, so a wake never waits longer
    than ``window`` seconds. Wakes go to a single dispatch thread, so a slow or
    retrying CLI call never blocks HTTP requests or the coalescing timer.
    """

    def __init__(
        self,
        window: float,
        dispatch: Callable[[Wake], object],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.window = window
        self._dispatch = dispatch
        self._clock = clock
        self._pending: dict[Key, _Batch] = {}
        self._cond = threading.Condition()
        self._queue: queue.Queue[Wake | None] = queue.Queue()
        self._stopping = False
        self._timer = threading.Thread(target=self._timer_loop, name="coalesce", daemon=True)
        self._worker = threading.Thread(target=self._dispatch_loop, name="dispatch", daemon=True)

    def start(self) -> None:
        self._timer.start()
        self._worker.start()

    def add(self, bot: str, record: EventRecord) -> None:
        key: Key = (bot, record.repo, record.number)
        with self._cond:
            batch = self._pending.get(key)
            if batch is None:
                batch = _Batch(deadline=self._clock() + self.window)
                self._pending[key] = batch
            if len(batch.events) < MAX_EVENTS_PER_WAKE:
                batch.events.append(record)
            else:
                batch.dropped += 1
            self._cond.notify()

    def pending_keys(self) -> list[Key]:
        with self._cond:
            return list(self._pending)

    def flush_due(self, force: bool = False) -> int:
        """Move due batches (all when force) to the dispatch queue; return how many."""
        with self._cond:
            now = self._clock()
            due = [k for k, b in self._pending.items() if force or b.deadline <= now]
            batches = [(k, self._pending.pop(k)) for k in due]
        for (bot, repo, number), batch in batches:
            wake = build_wake(bot, repo, number, batch.events)
            if batch.dropped:
                wake.body += f"\n({batch.dropped} further events in this window were omitted.)\n"
                wake.event_count += batch.dropped
            log(
                logger,
                logging.INFO,
                "wake queued",
                bot=bot,
                repo=repo,
                number=number,
                events=wake.event_count,
            )
            self._queue.put(wake)
        return len(batches)

    def _timer_loop(self) -> None:
        while True:
            with self._cond:
                if self._stopping:
                    return
                if self._pending:
                    nearest = min(b.deadline for b in self._pending.values())
                    timeout = max(0.0, nearest - self._clock())
                else:
                    timeout = None
                if timeout is None or timeout > 0:
                    self._cond.wait(timeout)
                if self._stopping:
                    return
            try:
                self.flush_due()
            except Exception:  # never let the timer thread die
                logger.exception("coalescer flush failed")

    def _dispatch_loop(self) -> None:
        while True:
            wake = self._queue.get()
            try:
                if wake is None:
                    return
                self._dispatch(wake)
            except Exception:  # never let the dispatch thread die
                logger.exception("dispatch failed")
            finally:
                self._queue.task_done()

    def stop(self, timeout: float = 30.0) -> None:
        """Flush everything pending, then wait (bounded) for dispatch to finish."""
        with self._cond:
            self._stopping = True
            self._cond.notify_all()
        if self._timer.is_alive():
            self._timer.join(timeout=5)
        self.flush_due(force=True)
        self._queue.put(None)
        if self._worker.is_alive():
            self._worker.join(timeout=timeout)
        elif self._worker.ident is None:
            self._dispatch_loop()  # never started: deliver what is queued inline
