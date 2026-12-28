import pytest
from conftest import issue_comment_payload, pr_payload, repo, sender, workflow_run_payload

from orca_direct_webhook.events import extract, parse_event_filter, passes_filter, truncate


@pytest.mark.parametrize(
    "event,payload,expected",
    [
        ("pull_request", pr_payload("opened"), True),
        ("pull_request", pr_payload("reopened"), True),
        ("pull_request", pr_payload("closed", merged=True), True),
        ("pull_request", pr_payload("ready_for_review"), True),
        ("pull_request", pr_payload("synchronize"), False),
        ("pull_request", pr_payload("labeled"), False),
        ("pull_request_review", {"action": "submitted"}, True),
        ("pull_request_review", {"action": "edited"}, False),
        ("pull_request_review_comment", {"action": "created"}, True),
        ("issue_comment", {"action": "created"}, True),
        ("issue_comment", {"action": "deleted"}, False),
        ("issues", {"action": "opened"}, True),
        ("issues", {"action": "labeled"}, True),
        ("issues", {"action": "closed"}, True),
        ("issues", {"action": "edited"}, False),
        ("push", {}, False),
        ("star", {"action": "created"}, False),
        ("workflow_run", workflow_run_payload("failure"), True),
        ("workflow_run", workflow_run_payload("success"), False),
        ("workflow_run", workflow_run_payload("skipped"), False),
        ("workflow_run", workflow_run_payload("success", prs=[{"number": 3}]), True),
        ("workflow_run", {**workflow_run_payload(), "action": "requested"}, False),
        ("check_suite", {"action": "completed", "check_suite": {"conclusion": "failure"}}, True),
        ("check_suite", {"action": "completed", "check_suite": {"conclusion": "success"}}, False),
    ],
)
def test_default_filter(default_events, event, payload, expected):
    assert passes_filter(event, payload, default_events) is expected


def named_run(name, conclusion="success", prs=None):
    payload = workflow_run_payload(conclusion, prs=prs)
    payload["workflow_run"]["name"] = name
    return payload


def test_notify_workflows_default_unchanged(default_events):
    assert not passes_filter("workflow_run", named_run("Nightly"), default_events)
    assert not passes_filter("workflow_run", named_run("Nightly"), default_events, frozenset())


@pytest.mark.parametrize("conclusion", ["success", "neutral", "skipped", "failure", "cancelled"])
def test_notify_workflows_listed_run_always_delivered(default_events, conclusion):
    run = named_run("Nightly", conclusion)
    assert passes_filter("workflow_run", run, default_events, frozenset({"nightly"}))


@pytest.mark.parametrize("name", ["Nightly", "NIGHTLY", " nightly "])
def test_notify_workflows_case_insensitive(default_events, name):
    assert passes_filter("workflow_run", named_run(name), default_events, frozenset({"nightly"}))


def test_notify_workflows_unlisted_and_other_actions_dropped(default_events):
    listed = frozenset({"nightly"})
    assert not passes_filter("workflow_run", named_run("CI"), default_events, listed)
    assert not passes_filter("workflow_run", named_run("Nightly-2"), default_events, listed)
    requested = {**named_run("Nightly"), "action": "requested"}
    assert not passes_filter("workflow_run", requested, default_events, listed)
    # EVENTS still decides which events are handled at all.
    only_prs = parse_event_filter("pull_request")
    assert not passes_filter("workflow_run", named_run("Nightly"), only_prs, listed)


def test_notify_workflows_leaves_check_suite_alone(default_events):
    suite = {"action": "completed", "check_suite": {"name": "Nightly", "conclusion": "success"}}
    assert not passes_filter("check_suite", suite, default_events, frozenset({"nightly"}))


def test_custom_filter_all_actions():
    events = parse_event_filter("push,issues:*")
    assert passes_filter("push", {}, events)
    assert passes_filter("issues", {"action": "edited"}, events)
    assert not passes_filter("pull_request", {"action": "opened"}, events)


def test_extract_merged_pr():
    rec = extract("pull_request", pr_payload("closed", merged=True))
    assert (rec.repo, rec.number, rec.kind) == ("example-org/demo", 7, "PR")
    assert rec.summary == "PR merged"
    assert rec.details["merged"] == "yes"
    assert rec.untrusted == []


def test_extract_opened_pr_keeps_body_as_untrusted():
    rec = extract("pull_request", pr_payload("opened", body="x" * 5000))
    ((label, text),) = rec.untrusted
    assert label == "PR description"
    assert len(text) < 1600 and "truncated" in text


def test_extract_issue_comment_on_pr():
    rec = extract("issue_comment", issue_comment_payload(body="please fix"))
    assert rec.kind == "PR" and rec.number == 7 and rec.sender == "bob"
    assert rec.untrusted == [("comment", "please fix")]


def test_extract_review():
    payload = {
        "action": "submitted",
        "review": {"state": "CHANGES_REQUESTED", "body": "nope", "html_url": "u"},
        "pull_request": {"number": 9, "title": "T", "html_url": "p"},
        "repository": repo(),
        "sender": sender(),
    }
    rec = extract("pull_request_review", payload)
    assert rec.summary == "review requested changes"
    assert rec.number == 9


def test_extract_workflow_run_with_and_without_pr():
    rec = extract("workflow_run", workflow_run_payload("failure"))
    assert rec.number is None and rec.details["conclusion"] == "failure"
    assert rec.summary == "workflow CI failure"
    rec = extract("workflow_run", workflow_run_payload("success", prs=[{"number": 4}]))
    assert rec.number == 4 and rec.kind == "PR"


def test_extract_labeled_issue():
    payload = {
        "action": "labeled",
        "label": {"name": "bug"},
        "issue": {"number": 2, "title": "t", "html_url": "u"},
        "repository": repo(),
        "sender": sender(),
    }
    rec = extract("issues", payload)
    assert rec.kind == "issue" and rec.summary == "labeled bug"


def test_truncate():
    assert truncate("  short \r\n") == "short"
    assert truncate(None) == ""
