from __future__ import annotations

import logging
import queue
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable
from dataclasses import dataclass, field

from .events import EventRecord
from .logging_setup import log
from .wake import Wake, build_wake

logger = logging.getLogger("orca_direct_webhook.coalesce")

Key = tuple[str, str, str, int | None]  # kind, target, repo, number
MAX_EVENTS_PER_WAKE = 50


@dataclass
class _Batch:
    first: float
    deadline: float
    events: list[EventRecord] = field(default_factory=list)
    dropped: int = 0


class DeliveryDedup:
    def __init__(self, size: int = 4096) -> None:
        self._size = size
        self._seen: OrderedDict[Hashable, None] = OrderedDict()
        self._lock = threading.Lock()

    def seen(self, key: Hashable) -> bool:
        """Return True if key (e.g. a target and delivery id) was seen before."""
        with self._lock:
            if key in self._seen:
                self._seen.move_to_end(key)
                return True
            self._seen[key] = None
            if len(self._seen) > self._size:
                self._seen.popitem(last=False)
            return False


class Coalescer:
    """Debounces events per key (target, repo, PR or issue).

    A wake goes out once ``debounce`` seconds pass without a new event for its key: every
    event restarts the wait. ``max_wait`` caps the delay counted from the key's first event,
    so a steady stream of events still gets through. ``None`` means no cap.

    Wakes go to their own thread so a slow or retrying CLI never blocks the timer.
    """

    def __init__(
        self,
        debounce: float,
        dispatch: Callable[[Wake], object],
        *,
        max_wait: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.debounce = debounce
        self.max_wait = max_wait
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

    def add(self, kind: str, target: str, record: EventRecord) -> None:
        # Keyed on kind too, so a bot and a project with the same name never merge.
        key: Key = (kind, target, record.repo, record.number)
        with self._cond:
            now = self._clock()
            batch = self._pending.get(key)
            if batch is None:
                batch = _Batch(first=now, deadline=now)
                self._pending[key] = batch
            batch.deadline = now + self.debounce
            if self.max_wait is not None:
                batch.deadline = min(batch.deadline, batch.first + self.max_wait)
            if len(batch.events) < MAX_EVENTS_PER_WAKE:
                batch.events.append(record)
            else:
                batch.dropped += 1
            self._cond.notify()

    def enqueue(self, wake: Wake) -> None:
        """Send a ready message without debouncing (custom sources)."""
        log(
            logger,
            logging.INFO,
            "wake queued",
            kind=wake.kind,
            target=wake.target,
            source=wake.source,
        )
        self._queue.put(wake)

    def pending_keys(self) -> list[Key]:
        with self._cond:
            return list(self._pending)

    def flush_due(self, force: bool = False) -> int:
        with self._cond:
            now = self._clock()
            due = [k for k, b in self._pending.items() if force or b.deadline <= now]
            batches = [(k, self._pending.pop(k)) for k in due]
        for (kind, target, repo, number), batch in batches:
            wake = build_wake(kind, target, repo, number, batch.events)
            if batch.dropped:
                wake.body += f"\n({batch.dropped} further events in this window were omitted.)\n"
                wake.event_count += batch.dropped
            log(
                logger,
                logging.INFO,
                "wake queued",
                kind=kind,
                target=target,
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
