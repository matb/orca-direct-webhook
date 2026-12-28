"""Event filter and extraction. Only the fields a wake shows are kept, never the payload."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

DEFAULT_EVENTS = ",".join(
    [
        "pull_request:opened",
        "pull_request:reopened",
        "pull_request:closed",
        "pull_request:ready_for_review",
        "pull_request_review:submitted",
        "pull_request_review_comment:created",
        "issue_comment:created",
        "issues:opened",
        "issues:labeled",
        "issues:closed",
        "check_suite:completed",
        "workflow_run:completed",
    ]
)

# Conclusions that do not need attention when a run is not tied to a PR.
QUIET_CONCLUSIONS = frozenset({"success", "neutral", "skipped"})

MAX_UNTRUSTED_CHARS = 1500


def parse_event_filter(spec: str) -> dict[str, frozenset[str] | None]:
    """Parse ``event[:action],...``; None means every action."""
    result: dict[str, set[str] | None] = {}
    for token in spec.split(","):
        token = token.strip()
        if not token:
            continue
        event, _, action = token.partition(":")
        event, action = event.strip(), action.strip()
        if not event or not event.replace("_", "").isalnum():
            raise ValueError(f"bad event token {token!r}")
        if not action or action == "*":
            result[event] = None
        elif result.get(event, set()) is not None:
            result.setdefault(event, set()).add(action)  # type: ignore[union-attr]
    if not result:
        raise ValueError("no events configured")
    return {k: (frozenset(v) if v is not None else None) for k, v in result.items()}


@dataclass
class EventRecord:
    event: str
    action: str
    repo: str
    number: int | None
    kind: str | None  # "PR", "issue" or None
    title: str | None
    url: str | None
    sender: str
    summary: str
    received_at: str
    details: dict[str, str] = field(default_factory=dict)
    untrusted: list[tuple[str, str]] = field(default_factory=list)


def truncate(text: str | None, limit: int = MAX_UNTRUSTED_CHARS) -> str:
    text = (text or "").replace("\r\n", "\n").strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + f"\n[... truncated, {len(text) - limit} more characters]"


def _get(d: Any, *path: str) -> Any:
    for key in path:
        if not isinstance(d, dict):
            return None
        d = d.get(key)
    return d


def _first_pr_number(prs: Any) -> int | None:
    if isinstance(prs, list):
        for pr in prs:
            n = _get(pr, "number")
            if isinstance(n, int):
                return n
    return None


def passes_filter(
    event: str,
    payload: dict[str, Any],
    events: Mapping[str, frozenset[str] | None],
    notify_workflows: frozenset[str] = frozenset(),
) -> bool:
    """Apply EVENTS, then drop quiet runs not tied to a PR.

    A completed workflow_run whose name (lower case) is in ``notify_workflows`` is kept whatever
    its conclusion.
    """
    if event not in events:
        return False
    actions = events[event]
    action = payload.get("action") or ""
    if actions is not None and action not in actions:
        return False
    if event in ("workflow_run", "check_suite"):
        obj = payload.get(event) or {}
        if (
            event == "workflow_run"
            and action == "completed"
            and str(obj.get("name") or "").strip().lower() in notify_workflows
        ):
            return True
        conclusion = (obj.get("conclusion") or "").lower()
        tied_to_pr = _first_pr_number(obj.get("pull_requests")) is not None
        if conclusion in QUIET_CONCLUSIONS and not tied_to_pr:
            return False
    return True


def extract(event: str, payload: dict[str, Any], now: datetime | None = None) -> EventRecord:
    now = now or datetime.now(UTC)
    action = str(payload.get("action") or "")
    repo = str(_get(payload, "repository", "full_name") or "unknown/unknown")
    sender = str(_get(payload, "sender", "login") or "unknown")
    rec = EventRecord(
        event=event,
        action=action,
        repo=repo,
        number=None,
        kind=None,
        title=None,
        url=None,
        sender=sender,
        summary=f"{event} {action}".strip(),
        received_at=now.isoformat(timespec="seconds"),
    )

    if event in ("pull_request", "pull_request_review", "pull_request_review_comment"):
        pr = payload.get("pull_request") or {}
        rec.number = pr.get("number") or payload.get("number")
        rec.kind = "PR"
        rec.title = pr.get("title")
        rec.url = pr.get("html_url")
        if event == "pull_request":
            if action == "closed":
                merged = bool(pr.get("merged"))
                rec.details["merged"] = "yes" if merged else "no"
                rec.summary = "PR merged" if merged else "PR closed without merge"
            elif action == "ready_for_review":
                rec.summary = "PR ready for review"
            else:
                rec.summary = f"PR {action}"
            if action == "opened" and pr.get("body"):
                rec.untrusted.append(("PR description", truncate(pr.get("body"))))
        elif event == "pull_request_review":
            review = payload.get("review") or {}
            state = str(review.get("state") or "").lower()
            rec.details["review_state"] = state
            rec.url = review.get("html_url") or rec.url
            rec.summary = {
                "approved": "review approved",
                "changes_requested": "review requested changes",
                "commented": "review comment",
            }.get(state, f"review {state}".strip())
            if review.get("body"):
                rec.untrusted.append(("review body", truncate(review.get("body"))))
        else:
            comment = payload.get("comment") or {}
            rec.url = comment.get("html_url") or rec.url
            if comment.get("path"):
                rec.details["path"] = str(comment.get("path"))
            rec.summary = "review comment"
            if comment.get("body"):
                rec.untrusted.append(("review comment", truncate(comment.get("body"))))

    elif event in ("issues", "issue_comment"):
        issue = payload.get("issue") or {}
        rec.number = issue.get("number")
        rec.kind = "PR" if issue.get("pull_request") else "issue"
        rec.title = issue.get("title")
        rec.url = issue.get("html_url")
        if event == "issue_comment":
            comment = payload.get("comment") or {}
            rec.url = comment.get("html_url") or rec.url
            rec.summary = "comment"
            if comment.get("body"):
                rec.untrusted.append(("comment", truncate(comment.get("body"))))
        else:
            if action == "labeled":
                label = str(_get(payload, "label", "name") or "")
                rec.details["label"] = label
                rec.summary = f"labeled {label}".strip()
            elif action == "closed":
                reason = str(issue.get("state_reason") or "")
                if reason:
                    rec.details["state_reason"] = reason
                rec.summary = "issue closed"
            else:
                rec.summary = f"issue {action}"
            if action == "opened" and issue.get("body"):
                rec.untrusted.append(("issue description", truncate(issue.get("body"))))

    elif event in ("workflow_run", "check_suite"):
        obj = payload.get(event) or {}
        conclusion = str(obj.get("conclusion") or "unknown")
        rec.details["conclusion"] = conclusion
        if obj.get("head_branch"):
            rec.details["branch"] = str(obj.get("head_branch"))
        if obj.get("head_sha"):
            rec.details["sha"] = str(obj.get("head_sha"))[:12]
        rec.number = _first_pr_number(obj.get("pull_requests"))
        rec.kind = "PR" if rec.number is not None else None
        if event == "workflow_run":
            name = str(obj.get("name") or "workflow")
            rec.details["workflow"] = name
            rec.url = obj.get("html_url")
            rec.summary = f"workflow {name} {conclusion}"
        else:
            app = str(_get(obj, "app", "name") or "checks")
            rec.details["app"] = app
            rec.summary = f"checks ({app}) {conclusion}"
        if rec.url is None and rec.number is not None:
            rec.url = f"https://github.com/{repo}/pull/{rec.number}"

    if not isinstance(rec.number, int):
        rec.number = None
    if rec.title is not None:
        rec.title = truncate(str(rec.title), 300)
    if rec.url is not None:
        rec.url = str(rec.url)
    return rec
