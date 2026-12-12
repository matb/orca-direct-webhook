from __future__ import annotations

import os
import stat
import sys

import pytest

from orca_direct_webhook.events import DEFAULT_EVENTS, parse_event_filter

SECRET = "s3cret-for-tests"


@pytest.fixture
def default_events():
    return parse_event_filter(DEFAULT_EVENTS)


def repo():
    return {"full_name": "example-org/demo"}


def sender(login="alice"):
    return {"login": login}


def pr_payload(action="opened", number=7, merged=False, body="PR body", login="alice"):
    return {
        "action": action,
        "number": number,
        "pull_request": {
            "number": number,
            "title": "Add thing",
            "html_url": f"https://github.com/example-org/demo/pull/{number}",
            "merged": merged,
            "body": body,
        },
        "repository": repo(),
        "sender": sender(login),
    }


def issue_comment_payload(number=7, body="hello", is_pr=True):
    issue = {
        "number": number,
        "title": "Some issue",
        "html_url": f"https://github.com/example-org/demo/issues/{number}",
    }
    if is_pr:
        issue["pull_request"] = {"url": "x"}
    return {
        "action": "created",
        "issue": issue,
        "comment": {"body": body, "html_url": issue["html_url"] + "#c1"},
        "repository": repo(),
        "sender": sender("bob"),
    }


def workflow_run_payload(conclusion="failure", prs=None):
    return {
        "action": "completed",
        "workflow_run": {
            "name": "CI",
            "conclusion": conclusion,
            "html_url": "https://github.com/example-org/demo/actions/runs/1",
            "head_branch": "main",
            "head_sha": "abcdef1234567890",
            "pull_requests": prs or [],
        },
        "repository": repo(),
        "sender": sender(),
    }


def make_fake_cli(tmp_path, script_body: str) -> str:
    """Write a fake Orca CLI that runs script_body with this Python, on any OS."""
    script = tmp_path / "fake_orca.py"
    script.write_text(script_body)
    if os.name == "nt":
        # Test-only wrapper: Windows cannot run a .py file directly.
        path = tmp_path / "fake-orca.bat"
        path.write_text(f'@"{sys.executable}" "{script}" %*\r\n')
    else:
        path = tmp_path / "fake-orca"
        path.write_text(f"#!{sys.executable}\n{script_body}")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)
