import threading

from conftest import issue_comment_payload, pr_payload, workflow_run_payload

from orca_direct_webhook.coalesce import MAX_EVENTS_PER_WAKE, Coalescer, DeliveryDedup
from orca_direct_webhook.events import extract


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_events_for_same_key_coalesce_into_one_wake():
    clock = FakeClock()
    wakes = []
    c = Coalescer(20, wakes.append, clock=clock)
    c.add("bot", "Bot", extract("pull_request", pr_payload("opened")))
    clock.t += 5
    c.add("bot", "Bot", extract("issue_comment", issue_comment_payload()))
    c.add("bot", "Other", extract("pull_request", pr_payload("opened")))
    c.add("bot", "Bot", extract("pull_request", pr_payload("opened", number=8)))
    c.add("bot", "Bot", extract("workflow_run", workflow_run_payload()))
    assert c.flush_due() == 0
    clock.t += 15  # 20 s after the first event
    assert c.flush_due() == 1
    clock.t += 5
    assert c.flush_due() == 3
    c.stop()
    by_key = {(w.target, w.number): w for w in wakes}
    assert by_key[("Bot", 7)].event_count == 2
    assert "2 events" in by_key[("Bot", 7)].subject
    assert by_key[("Other", 7)].event_count == 1
    assert by_key[("Bot", 8)].event_count == 1
    assert by_key[("Bot", None)].event_count == 1


def test_window_does_not_slide():
    clock = FakeClock()
    c = Coalescer(10, lambda w: None, clock=clock)
    c.add("bot", "Bot", extract("pull_request", pr_payload()))
    clock.t += 9
    c.add("bot", "Bot", extract("pull_request", pr_payload()))
    clock.t += 1
    assert c.flush_due() == 1
    assert c.pending_keys() == []


def test_cap_events_per_wake():
    clock = FakeClock()
    wakes = []
    c = Coalescer(1, wakes.append, clock=clock)
    for _ in range(MAX_EVENTS_PER_WAKE + 5):
        c.add("bot", "Bot", extract("issue_comment", issue_comment_payload()))
    c.flush_due(force=True)
    c.stop()
    (wake,) = wakes
    assert wake.event_count == MAX_EVENTS_PER_WAKE + 5
    assert "5 further events" in wake.body


def test_background_threads_dispatch_and_survive_errors():
    done = threading.Event()
    calls = []

    def dispatch(wake):
        calls.append(wake)
        if len(calls) == 1:
            raise RuntimeError("boom")
        done.set()

    c = Coalescer(0.05, dispatch)
    c.start()
    c.add("bot", "Bot", extract("pull_request", pr_payload(number=1)))
    c.add("bot", "Bot", extract("pull_request", pr_payload(number=2)))
    assert done.wait(5)
    c.stop()
    assert len(calls) == 2


def test_stop_flushes_pending():
    calls = []
    c = Coalescer(3600, calls.append)
    c.start()
    c.add("bot", "Bot", extract("pull_request", pr_payload()))
    c.stop()
    assert len(calls) == 1


def test_dedup_lru():
    d = DeliveryDedup(size=2)
    assert not d.seen("a")
    assert d.seen("a")
    assert not d.seen("b")
    assert not d.seen("c")  # evicts a
    assert not d.seen("a")


def test_bot_and_project_with_same_name_do_not_merge():
    clock = FakeClock()
    wakes = []
    c = Coalescer(1, wakes.append, clock=clock)
    c.add("bot", "web-app", extract("pull_request", pr_payload()))
    c.add("project", "web-app", extract("pull_request", pr_payload()))
    c.flush_due(force=True)
    c.stop()
    assert sorted((w.kind, w.target, w.event_count) for w in wakes) == [
        ("bot", "web-app", 1),
        ("project", "web-app", 1),
    ]
